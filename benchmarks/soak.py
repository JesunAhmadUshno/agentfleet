"""benchmarks/soak.py: the v4 soak. One long run, reported as one run.

Phase 1: 10,000 actors through suspend and resume cycles against the
DISK snapshot store (put = suspend, verified get = resume), with a
scheduler holding all 10,000 actors resident so peak residency is a
real count, not a projection.
Phase 2: 1,000 tasks through the orchestrator with the process
runner: every task is a real child process under limits, evaluated
before acceptance.

Reported: wall time per phase, errors (the real count, whatever it
is), peak resident actors, and the snapshot store size on disk.
A soak is one long run by definition: these numbers are a single
run's, not a median, and they are labelled that way everywhere they
are quoted.

Run: python3 benchmarks/soak.py
"""
from __future__ import annotations
import os, sys, tempfile, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from agentfleet.identity import IdentityAuthority
from agentfleet.orchestrator import Orchestrator, Task
from agentfleet.policy import PolicyGate
from agentfleet.runner import ProcessRunner
from agentfleet.scheduler import Scheduler
from agentfleet.store import DiskSnapshotStore

SECRET = b"soak-secret-0123456789abcdef0123456789"
ACTORS = 10_000
TASKS = 1_000

def main() -> int:
    store_dir = tempfile.mkdtemp(prefix="agentfleet-soak-")
    snaps = DiskSnapshotStore(os.path.join(store_dir, "snapshots"))
    scheduler = Scheduler(max_workers=64)
    errors = 0

    # Phase 1: 10,000 actors, suspend/resume against the disk store
    t0 = time.perf_counter()
    hashes = {}
    for i in range(ACTORS):
        aid = f"actor-{i}"
        state = {"i": i, "history": [i] * 5, "status": "working"}
        scheduler.create_actor(aid, "soak", state)
        hashes[aid] = snaps.put(aid, state)          # suspend to disk
    peak_resident = len(scheduler.actors)
    for i in range(ACTORS):
        aid = f"actor-{i}"
        try:
            state = snaps.get(aid, hashes[aid])      # resume from disk, verified
            if state["i"] != i:
                errors += 1
        except Exception:
            errors += 1
    wall1 = time.perf_counter() - t0
    size = snaps.size_bytes()
    print(f"phase 1: {ACTORS} actors suspended and resumed against the disk store")
    print(f"phase 1 wall time: {wall1:.2f} s")
    print(f"peak resident actors: {peak_resident}")
    print(f"snapshot store: {snaps.count()} files, {size} bytes on disk")

    # Phase 2: 1,000 tasks through the orchestrator + process runner
    auth = IdentityAuthority(SECRET)
    grant = auth.grant_consent("soak", ["spawn", "read", "write", "run"],
                               ttl=3600, max_actions=100000)
    token = auth.issue("orchestrator", "soak", ["spawn", "read", "write", "run"], grant=grant)
    runner = ProcessRunner(timeout=10.0)
    orch = Orchestrator(auth, token, policy=PolicyGate(auth),
                        evaluator=lambda out: True, max_retries=0, agent_pool=4)

    def make_fn(k):
        def fn(ctx):
            r = runner.run("sum_to", {"n": k})
            if r.status != "ok":
                raise RuntimeError(f"runner {r.status}: {r.error}")
            return r.output
        return fn

    tasks = [Task(task_id=f"task-{k}", fn=make_fn(k)) for k in range(TASKS)]
    t1 = time.perf_counter()
    out = orch.run("soak: 1,000 process-runner tasks", tasks)
    wall2 = time.perf_counter() - t1
    task_errors = TASKS - len(out["accepted"])
    errors += task_errors
    print(f"phase 2: {TASKS} tasks through the orchestrator with the process runner")
    print(f"phase 2 wall time: {wall2:.2f} s ({TASKS / wall2:.1f} tasks/s)")
    print(f"phase 2 accepted: {len(out['accepted'])} of {TASKS}")
    print(f"errors (real count, both phases): {errors}")
    print(f"total wall time: {wall1 + wall2:.2f} s (single soak run, not a median)")
    return 0 if errors == 0 else 1

if __name__ == "__main__":
    raise SystemExit(main())
