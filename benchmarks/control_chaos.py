"""v6 control-plane chaos: kill the Raft leader mid-goal.

In v5 this test could not exist: the cluster had no leader role in
its control path, and cluster_chaos.py said so instead of faking
it. v6 has one. A 3-node v5 cluster runs under a 3-replica Raft
control plane (separate processes, localhost). Placements commit
through Raft. Mid-goal, the Raft leader process is SIGKILLed.
Measured, per run:

- election time: kill to a new leader answering /status as leader
- committed placements lost: placement entries committed before
  the kill and missing or different in the new leader's committed
  state (target 0, reported as measured either way)
- goal completion after the kill: the goal wave's first-pass
  result, and the final result after one re-run of the wave once
  the new leader is in place (both printed; a re-run that was
  needed is not hidden)
- trace chain validity at the end

Two full runs, both printed, not a median. Scope: localhost, one
machine, processes not hosts. A shared host failure would take
the whole replica set with it; that is not what this measures.
"""
from __future__ import annotations
import os, shutil, sys, tempfile, threading, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from agentfleet.coordinator import Cluster
from agentfleet.raft import RaftCluster

SECRET = b"agentfleet-cluster-dev-secret-0123456789"

def _placement_map(client) -> dict:
    state = client.read()
    return {k: v for k, v in state["kv"].items() if k.startswith("placement:")}

def one_run(run_no: int) -> dict:
    root = tempfile.mkdtemp(prefix=f"agentfleet-control{run_no}-")
    raft = RaftCluster(os.path.join(root, "raft"), n=3)
    cluster = Cluster(os.path.join(root, "cluster"), n_nodes=3, secret=SECRET,
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        raft.start()
        leader_before = raft.wait_leader(timeout=20)
        assert leader_before is not None, "no raft leader elected"
        cluster.start()
        coord = cluster.coordinator
        coord.attach_control_plane(raft.client)
        actors = [f"actor-{i}" for i in range(6)]
        for i, aid in enumerate(actors):
            coord.place_actor(aid, {"progress": i, "history": list(range(i))})
        for aid in actors:
            coord.run_task(aid, "sum_to", {"n": 10})
        committed_before = _placement_map(raft.client)
        assert len(committed_before) == len(actors), committed_before

        goal_specs = [{"actor_id": aid, "task": "sleep",
                       "payload": {"seconds": 0.4}} for aid in actors]
        outcome: dict = {}
        def drive():
            try:
                outcome["goal"] = coord.run_goal("control-chaos-goal", goal_specs)
            except Exception as e:
                outcome["error"] = f"{type(e).__name__}: {e}"
        driver = threading.Thread(target=drive)
        driver.start()
        time.sleep(0.5)                     # the wave is in flight
        t_kill = time.time()
        raft.kill(leader_before, sig=9)
        # tick the coordinator while the election runs; a control
        # write that lands mid-election fails closed and the tick
        # that raised it is retried by this loop, which is the
        # honest behaviour of the system under a leader kill
        new_leader = None
        while time.time() - t_kill < 30:
            try:
                coord.tick()
            except Exception:
                pass
            current = raft.leader_id()
            if current is not None and current != leader_before:
                new_leader = current
                break
            time.sleep(0.1)
        t_elected = time.time()
        driver.join(timeout=60)
        first_pass = bool(outcome.get("goal", {}).get("all_accepted"))
        final = first_pass
        rerun = False
        if not final:
            rerun = True
            out2 = coord.run_goal("control-chaos-goal-rerun", goal_specs)
            final = bool(out2.get("all_accepted"))
        t_done = time.time()
        committed_after = _placement_map(raft.client)
        lost = sum(1 for k, v in committed_before.items()
                   if committed_after.get(k) != v)
        status = coord.status()
        return {"run": run_no, "leader_killed": leader_before,
                "new_leader": new_leader,
                "election_ms": round((t_elected - t_kill) * 1000, 1)
                if new_leader else None,
                "committed_placements_before": len(committed_before),
                "committed_placements_after": len(committed_after),
                "committed_placements_lost": lost,
                "goal_first_pass_accepted": first_pass,
                "goal_rerun_needed": rerun,
                "goal_final_accepted": final,
                "goal_error": outcome.get("error"),
                "recovery_wall_ms": round((t_done - t_kill) * 1000, 1),
                "chain_valid": status["chain_valid"],
                "control_writes": status["control_writes"],
                "control_failures": status["control_failures"]}
    finally:
        cluster.stop()
        raft.stop()
        shutil.rmtree(root, ignore_errors=True)

def main() -> int:
    print("AgentFleet v6 control chaos: SIGKILL the Raft leader mid-goal, "
          "3 raft replicas + 3 nodes, localhost, one machine")
    for run_no in (1, 2):
        r = one_run(run_no)
        print(f"run {r['run']}: leader {r['leader_killed']} killed, "
              f"new leader {r['new_leader']}")
        print(f"  election time: {r['election_ms']} ms")
        print(f"  committed placements: {r['committed_placements_before']} "
              f"before, {r['committed_placements_after']} after, "
              f"lost {r['committed_placements_lost']}")
        print(f"  goal first pass accepted: {r['goal_first_pass_accepted']} "
              f"(error: {r['goal_error']}), rerun needed: "
              f"{r['goal_rerun_needed']}, final accepted: "
              f"{r['goal_final_accepted']}")
        print(f"  wall time to full recovery: {r['recovery_wall_ms']} ms")
        print(f"  trace chain valid: {r['chain_valid']}, control writes "
              f"committed: {r['control_writes']}, control writes failed "
              f"during the kill window: {r['control_failures']}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
