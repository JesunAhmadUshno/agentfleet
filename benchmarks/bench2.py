"""AgentFleet v2 benchmarks. Run: python3 benchmarks/bench2.py
Median of 5 runs, this machine, same rule as bench.py: measured, not
asserted, and the scope is stated with the numbers.

Scope: all v2 mechanisms run in-process over plain dict state. Recovery
latency is the supervisor restart path (snapshot load into a worker
slot), not a microVM restore. Quorum overhead is the cost of calling
N verifiers instead of one, with trivial scoring functions, so it is a
floor for the coordination cost, not a model-inference cost.
"""
import sys, time, statistics
sys.path.insert(0, ".")
from agentfleet.scheduler import Scheduler
from agentfleet.observability import TraceStore
from agentfleet.supervisor import Supervisor, SupervisorConfig
from agentfleet.quorum import Quorum
from agentfleet.identity import IdentityAuthority
from agentfleet.policy import PolicyGate
from agentfleet.orchestrator import Orchestrator, Task

SECRET = b"b" * 32

def recovery_latency():
    vals = []
    for _ in range(5):
        s = Scheduler(max_workers=8)
        sup = Supervisor(s, TraceStore(SECRET), config=SupervisorConfig(heartbeat_timeout=10_000))
        for i in range(50):
            s.create_actor(f"a{i}", state={"history": [j for j in range(50)]})
            s.resume(f"a{i}")
            sup.checkpoint(f"a{i}")
        t0 = time.perf_counter()
        for i in range(50):
            sup.crash(f"a{i}")
        sup.tick()
        vals.append((time.perf_counter() - t0) * 1000 / 50)
    return statistics.median(vals)

def autoscale_reaction():
    vals, finals = [], []
    for _ in range(5):
        s = Scheduler(max_workers=1)
        sup = Supervisor(s, TraceStore(SECRET),
                         config=SupervisorConfig(min_workers=1, max_workers=16, actors_per_worker=2))
        for i in range(32):
            s.create_actor(f"q{i}")
            sup.submit(f"q{i}")
        t0 = time.perf_counter()
        sup.tick()
        vals.append((time.perf_counter() - t0) * 1000)
        finals.append(s.max_workers)
    return statistics.median(vals), int(statistics.median(finals))

def quorum_overhead():
    one, many = [], []
    ver = lambda o: 0.9
    for _ in range(5):
        q1, q5 = Quorum([ver]), Quorum([ver] * 5)
        t0 = time.perf_counter()
        for _ in range(1000):
            q1.evaluate("out")
        one.append((time.perf_counter() - t0) * 1000 / 1000)
        t0 = time.perf_counter()
        for _ in range(1000):
            q5.evaluate("out")
        many.append((time.perf_counter() - t0) * 1000 / 1000)
    return statistics.median(one), statistics.median(many)

def orchestrator_throughput():
    vals = []
    for _ in range(5):
        a = IdentityAuthority(SECRET)
        g = a.grant_consent("jesun", ["spawn", "read"], ttl=3600, max_actions=100000)
        t = a.issue("orchestrator", "jesun", ["spawn", "read"], grant=g)
        orch = Orchestrator(a, t, policy=PolicyGate(a), evaluator=lambda o: True)
        tasks = [Task(f"t{i}", (lambda i: lambda ctx: i)(i)) for i in range(120)]
        t0 = time.perf_counter()
        out = orch.run("bench-goal", tasks)
        vals.append(120 / (time.perf_counter() - t0))
        assert out["all_accepted"]
    return statistics.median(vals)

if __name__ == "__main__":
    rec = recovery_latency()
    print(f"supervisor recovery latency: {rec:.3f} ms per actor (50 actors crashed and restarted per run, median of 5)")
    ms, workers = autoscale_reaction()
    print(f"autoscale reaction: {ms:.3f} ms per tick, pool 1 -> {workers} workers under a 32-actor queue (median of 5)")
    o1, o5 = quorum_overhead()
    print(f"quorum overhead: 1 verifier {o1:.4f} ms/eval, 5 verifiers {o5:.4f} ms/eval (median of 5)")
    tp = orchestrator_throughput()
    print(f"orchestrator throughput: {tp:.0f} tasks/s (120 independent tasks, policy-gated, evaluated, median of 5)")
