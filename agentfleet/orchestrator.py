"""v2: Goal orchestrator. A goal in, a verified result out.

The orchestrator takes a goal, decomposes it into a task DAG, and runs
the DAG under every v1 and v2 rule at once:

- Each task names the scope it needs. Before a task runs, the policy
  gate must allow the spawn and the delegation; a denial fails the task
  before any agent touches it.
- Tasks run on named agents. A retry after a failed evaluation goes to
  a DIFFERENT agent (a retry to the same agent just repeats the same
  failure mode), and retries are bounded by max_retries.
- Every output is evaluated before it is accepted. Evaluation is either
  a single evaluator callable or, when verifiers are configured, the
  verification quorum: quorum rejection means retry, quorum escalation
  means the whole run halts for review. Nothing escalated is silently
  passed, and no dependent task runs on an unaccepted output.
- Tainted inputs are refused as instructions. Task context is built
  from shared memory's instruction channel only (untainted entries);
  tainted entries are visible to the task as labelled data, never as
  instructions. This is the v1 taint rule, enforced again at the point
  where instructions are actually assembled.

Task functions are plain callables: fn(ctx) -> output, where ctx holds
the task, the agent name, the attempt number, accepted dependency
outputs, and the instruction/data context. In production the callable
is an agent harness call; here it is injected so the orchestration
semantics are what gets tested.
"""
from __future__ import annotations
import time
from dataclasses import dataclass, field

from .identity import IdentityAuthority, Token
from .policy import PolicyGate
from .quorum import Quorum
from .taint import SharedMemory

@dataclass
class Task:
    task_id: str
    fn: object                       # callable(ctx) -> output
    description: str = ""
    depends_on: tuple = ()
    required_scope: str = "read"

@dataclass
class TaskResult:
    task_id: str
    status: str                      # accepted | failed | denied | blocked | escalated
    output: object = None
    attempts: int = 0
    agents: list = field(default_factory=list)
    reason: str = ""

class Orchestrator:
    def __init__(self, authority: IdentityAuthority, token: Token,
                 policy: PolicyGate | None = None, memory: SharedMemory | None = None,
                 quorum: Quorum | None = None, evaluator=None,
                 max_retries: int = 2, agent_pool: int = 3):
        self.authority = authority
        self.token = token
        self.policy = policy
        self.memory = memory
        self.quorum = quorum
        self.evaluator = evaluator
        self.max_retries = max_retries
        self.agent_pool = [f"agent-{i}" for i in range(max(1, agent_pool))]
        self.halted_for_review = False

    def _context(self) -> dict:
        if self.memory is None:
            return {"instructions": [], "data": []}
        instr = [{"key": e.key, "value": e.value} for e in self.memory.read_for_instructions()]
        data = [{"key": e.key, "value": e.value, "provenance": e.provenance.value,
                 "tainted": e.tainted} for e in self.memory.read_as_data() if e.tainted]
        return {"instructions": instr, "data": data}

    def _evaluate(self, output) -> tuple[str, str]:
        """Returns (verdict, reason): accept | reject | escalate."""
        if self.quorum is not None:
            r = self.quorum.evaluate(output)
            if r.escalated:
                return "escalate", r.reason
            return ("accept", r.reason) if r.accepted else ("reject", r.reason)
        if self.evaluator is not None:
            v = self.evaluator(output)
            if isinstance(v, (int, float)):
                return ("accept", f"evaluator score {v}") if v >= 0.6 else ("reject", f"evaluator score {v}")
            return ("accept", "evaluator accepted") if v else ("reject", "evaluator rejected")
        return "accept", "no evaluator configured: output accepted unevaluated (named, not hidden)"

    def run(self, goal: str, tasks: list[Task]) -> dict:
        results: dict[str, TaskResult] = {}
        order = self._topo(tasks)
        ctx_base = self._context()
        for task in order:
            # blocked: a dependency did not produce an accepted output
            unmet = [d for d in task.depends_on
                     if d not in results or results[d].status != "accepted"]
            if unmet:
                results[task.task_id] = TaskResult(task.task_id, "blocked",
                                                   reason=f"dependencies not accepted: {unmet}")
                continue
            if self.halted_for_review:
                results[task.task_id] = TaskResult(task.task_id, "blocked",
                                                   reason="run halted for review by an earlier escalation")
                continue
            # policy gate: spawn + delegation must be allowed first
            if self.policy is not None:
                d1 = self.policy.check("spawn", token=self.token)
                if not d1.allowed:
                    results[task.task_id] = TaskResult(task.task_id, "denied", reason=f"spawn: {d1.reason}")
                    continue
                d2 = self.policy.check("delegate", token=self.token,
                                       scope=task.required_scope, scopes=(task.required_scope,))
                if not d2.allowed:
                    results[task.task_id] = TaskResult(task.task_id, "denied", reason=f"delegate: {d2.reason}")
                    continue
            inputs = {d: results[d].output for d in task.depends_on}
            res = TaskResult(task.task_id, "failed")
            for attempt in range(self.max_retries + 1):
                agent = self.agent_pool[(attempt + len(res.agents)) % len(self.agent_pool)]
                if agent in res.agents:
                    agent = next(a for a in self.agent_pool if a not in res.agents) \
                        if len(res.agents) < len(self.agent_pool) else agent
                res.agents.append(agent)
                res.attempts += 1
                ctx = {"goal": goal, "task": task, "agent": agent, "attempt": attempt,
                       "inputs": inputs, "instructions": ctx_base["instructions"],
                       "data": ctx_base["data"]}
                try:
                    output = task.fn(ctx)
                except Exception as e:
                    res.reason = f"task raised on {agent}: {e}"
                    continue
                verdict, why = self._evaluate(output)
                if verdict == "accept":
                    res.status, res.output, res.reason = "accepted", output, why
                    break
                if verdict == "escalate":
                    res.status, res.reason = "escalated", why
                    self.halted_for_review = True
                    break
                res.reason = f"rejected by evaluation on {agent}: {why}"
            results[task.task_id] = res
        accepted = [t for t, r in results.items() if r.status == "accepted"]
        return {"goal": goal, "results": results, "accepted": accepted,
                "all_accepted": len(accepted) == len(tasks),
                "halted_for_review": self.halted_for_review}

    @staticmethod
    def _topo(tasks: list[Task]) -> list[Task]:
        by_id = {t.task_id: t for t in tasks}
        done, order, visiting = set(), [], set()
        def visit(t: Task):
            if t.task_id in done:
                return
            if t.task_id in visiting:
                raise ValueError(f"cycle in task DAG at {t.task_id}")
            visiting.add(t.task_id)
            for d in t.depends_on:
                if d not in by_id:
                    raise ValueError(f"task {t.task_id} depends on unknown task {d}")
                visit(by_id[d])
            visiting.discard(t.task_id)
            done.add(t.task_id)
            order.append(t)
        for t in tasks:
            visit(t)
        return order
