"""v3: Reputation and learning. The fleet remembers who did good work.

v2's orchestrator rotated agents blindly: attempt number decided who
got the next task, so a chronically failing agent kept receiving work
and a proven agent got no preference. v3 closes the loop:

- Every agent carries a reputation record built from evaluator and
  quorum outcomes: accepted, rejected, escalated, and raised outcomes,
  counted overall and per skill. An escalation counts against the
  agent (its output was too contested to pass), but less than an
  outright rejection is not assumed: the weights are named constants,
  not hidden tuning.
- The score is a Laplace-smoothed success rate:
  (accepted + 1) / (outcomes + 2), with escalations counted as half a
  failure. A new agent starts at 0.5, neither trusted nor distrusted.
- Assignment policy (used by the orchestrator when a store is wired):
  * critical tasks (criticality at or above the threshold) go to
    proven agents first: enough outcomes and a score at or above the
    proven floor. If no proven agent exists, the best-scoring agent
    takes it and the gap is named in the result reason.
  * new agents (no outcomes yet) start on low-criticality work only,
    while any experienced alternative exists.
  * repeated failure routes work away automatically, because the
    score that drives assignment falls with every recorded failure.
- Persistence: the record serialises to a plain dict, and the store
  can sync it into a scheduler actor's state (and load it back), so
  reputation survives suspend, resume, and supervisor restart exactly
  like any other actor state. Reputation is data about an agent; it
  never grants scope, budget, or trust by itself.
"""
from __future__ import annotations
from dataclasses import dataclass, field

OUTCOMES = ("accepted", "rejected", "escalated", "raised")
PROVEN_MIN_OUTCOMES = 3
PROVEN_FLOOR = 0.6
CRITICAL_THRESHOLD = 0.7

@dataclass
class AgentReputation:
    agent: str
    accepted: int = 0
    rejected: int = 0
    escalated: int = 0
    raised: int = 0
    by_skill: dict = field(default_factory=dict)   # skill -> {outcome: count}

    @property
    def outcomes(self) -> int:
        return self.accepted + self.rejected + self.escalated + self.raised

    def score(self) -> float:
        failures = self.rejected + self.raised + 0.5 * self.escalated
        return (self.accepted + 1.0) / (self.accepted + failures + 2.0)

    def skill_score(self, skill: str) -> float:
        counts = self.by_skill.get(skill)
        if not counts:
            return self.score()
        acc = counts.get("accepted", 0)
        fail = (counts.get("rejected", 0) + counts.get("raised", 0)
                + 0.5 * counts.get("escalated", 0))
        return (acc + 1.0) / (acc + fail + 2.0)

    @property
    def proven(self) -> bool:
        return self.outcomes >= PROVEN_MIN_OUTCOMES and self.score() >= PROVEN_FLOOR

    def to_dict(self) -> dict:
        return {"agent": self.agent, "accepted": self.accepted,
                "rejected": self.rejected, "escalated": self.escalated,
                "raised": self.raised,
                "by_skill": {k: dict(v) for k, v in self.by_skill.items()}}

    @classmethod
    def from_dict(cls, d: dict) -> "AgentReputation":
        r = cls(d["agent"], d.get("accepted", 0), d.get("rejected", 0),
                d.get("escalated", 0), d.get("raised", 0))
        r.by_skill = {k: dict(v) for k, v in d.get("by_skill", {}).items()}
        return r

class ReputationStore:
    def __init__(self):
        self._records: dict[str, AgentReputation] = {}

    def record(self, agent: str, outcome: str, skill: str = "general") -> AgentReputation:
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome {outcome!r}")
        r = self._records.setdefault(agent, AgentReputation(agent))
        setattr(r, outcome, getattr(r, outcome) + 1)
        counts = r.by_skill.setdefault(skill, {})
        counts[outcome] = counts.get(outcome, 0) + 1
        return r

    def get(self, agent: str) -> AgentReputation:
        return self._records.setdefault(agent, AgentReputation(agent))

    def score(self, agent: str, skill: str = "general") -> float:
        return self.get(agent).skill_score(skill)

    def choose(self, candidates: list[str], skill: str = "general",
               criticality: float = 0.5, exclude=()) -> tuple[str, str]:
        """Pick the agent for one task. Returns (agent, reason). The
        reason names the rule that decided, so routing is auditable."""
        pool = [a for a in candidates if a not in exclude] or list(candidates)
        ranked = sorted(pool, key=lambda a: (-self.score(a, skill), pool.index(a)))
        if criticality >= CRITICAL_THRESHOLD:
            proven = [a for a in ranked if self.get(a).proven]
            if proven:
                return proven[0], (f"critical task: proven agent {proven[0]} "
                                   f"(score {self.score(proven[0], skill):.2f}, "
                                   f"{self.get(proven[0]).outcomes} outcomes)")
            return ranked[0], (f"critical task: no proven agent available, best score "
                               f"{ranked[0]} ({self.score(ranked[0], skill):.2f}) takes it, gap named")
        experienced = [a for a in ranked if self.get(a).outcomes > 0]
        if experienced:
            return experienced[0], (f"best reputation among experienced agents: "
                                    f"{experienced[0]} ({self.score(experienced[0], skill):.2f})")
        return ranked[0], f"all agents new: {ranked[0]} starts on low-criticality work"

    # ---- persistence in actor state ----
    def sync_to_actor(self, scheduler, actor_id: str, agent: str) -> None:
        scheduler.actors[actor_id].state["reputation"] = self.get(agent).to_dict()

    def load_from_actor(self, scheduler, actor_id: str) -> AgentReputation | None:
        data = scheduler.actors[actor_id].state.get("reputation")
        if data is None:
            return None
        r = AgentReputation.from_dict(data)
        self._records[r.agent] = r
        return r

    def snapshot(self) -> dict:
        return {a: r.to_dict() for a, r in self._records.items()}
