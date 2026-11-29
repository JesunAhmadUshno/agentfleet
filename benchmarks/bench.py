"""Measured, not asserted. Run: python3 benchmarks/bench.py
Reports suspend/resume latency and actor density on THIS machine,
as the median of 5 full runs.
Compare honestly: Agent Substrate reports sub-500ms resume at 500+/s on
GKE with microVM snapshots. This reference implementation snapshots plain
dict state, so its numbers are a floor for the model, not a rival claim."""
import sys, time, statistics
sys.path.insert(0, ".")

def one_run(n=200, workers=8):
    from agentfleet.scheduler import Scheduler
    s = Scheduler(max_workers=workers)
    for i in range(n):
        s.create_actor(f"a{i}", state={"history": [f"step-{j}" for j in range(50)], "i": i})
    peak_workers = 0
    t0 = time.perf_counter()
    for i in range(n):
        s.resume(f"a{i}")
        peak_workers = max(peak_workers, len(s.workers))
        s.suspend(f"a{i}")
    elapsed = time.perf_counter() - t0
    return {"mean_ms": statistics.mean(s.resume_latencies_ms),
            "p95_ms": sorted(s.resume_latencies_ms)[int(n * 0.95)],
            "cycles_per_s": n / elapsed, "peak_workers": peak_workers,
            "cache_hits": s.store.hits, "cache_misses": s.store.misses}

runs = [one_run() for _ in range(5)]
def med(k): return statistics.median(r[k] for r in runs)
print("actors=200 workers_max=8 state=50-entry history, median of 5 runs")
print(f"resume latency ms: mean={med('mean_ms'):.3f} p95={med('p95_ms'):.3f}")
print(f"suspend+resume throughput: {med('cycles_per_s'):.0f} cycles/s")
print(f"snapshot cache hits={int(med('cache_hits'))} misses={int(med('cache_misses'))}")

# Resident density: ask for all 200 actors at once. The pool caps at 8
# workers; backpressure suspends the idlest actor instead of failing,
# and every actor's state survives the full cycle intact.
from agentfleet.scheduler import Scheduler
s = Scheduler(max_workers=8)
for i in range(200):
    s.create_actor(f"r{i}", state={"i": i})
for i in range(200):
    s.resume(f"r{i}")
d = s.density()
ok = all(s.actors[f"r{i}"].state["i"] == i for i in range(200))
print(f"resident density: {d} state_intact_after_full_cycle={ok}")
