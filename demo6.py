"""AgentFleet v6 demo: the replicated control plane, live.

Boots a 3-replica Raft control plane and a 3-node cluster, places
actors through committed control entries, runs a goal, SIGKILLs
the Raft leader mid-goal, elects a new leader, completes the goal,
and seals and verifies a trace segment. One offline run, real
processes throughout. Run: python3 demo6.py
"""
from __future__ import annotations
import os, shutil, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agentfleet.coordinator import Cluster
from agentfleet.raft import RaftCluster
from agentfleet.store import TraceSealer

SECRET = b"agentfleet-cluster-dev-secret-0123456789"

def main() -> int:
    root = tempfile.mkdtemp(prefix="agentfleet-demo6-")
    raft = RaftCluster(os.path.join(root, "raft"), n=3)
    cluster = Cluster(os.path.join(root, "cluster"), n_nodes=3, secret=SECRET,
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        raft.start()
        leader = raft.wait_leader(timeout=20)
        print(f"[control] 3 raft replicas up, leader is {leader}")
        cluster.start()
        coord = cluster.coordinator
        coord.attach_control_plane(raft.client)
        actors = [f"actor-{i}" for i in range(6)]
        for i, aid in enumerate(actors):
            out = coord.place_actor(aid, {"progress": i})
            print(f"[control] placement of {aid} on {out['node']} "
                  f"committed through raft")
        state = raft.client.read()
        placed = sum(1 for k in state["kv"] if k.startswith("placement:"))
        print(f"[control] committed placements readable from the replica "
              f"set: {placed} of {len(actors)}")

        specs = [{"actor_id": aid, "task": "sleep", "payload": {"seconds": 0.4}}
                 for aid in actors]
        outcome: dict = {}
        def drive():
            try:
                outcome["goal"] = coord.run_goal("demo6-goal", specs)
            except Exception as e:
                outcome["error"] = f"{type(e).__name__}: {e}"
        driver = threading.Thread(target=drive)
        driver.start()
        time.sleep(0.5)
        print(f"[chaos] SIGKILL raft leader {leader} mid-goal")
        t_kill = time.time()
        raft.kill(leader, sig=9)
        new_leader = None
        while time.time() - t_kill < 30:
            try:
                coord.tick()
            except Exception:
                pass
            current = raft.leader_id()
            if current is not None and current != leader:
                new_leader = current
                break
            time.sleep(0.1)
        print(f"[control] new leader {new_leader} elected in "
              f"{round((time.time() - t_kill) * 1000, 1)} ms")
        driver.join(timeout=60)
        accepted = bool(outcome.get("goal", {}).get("all_accepted"))
        if not accepted:
            out2 = coord.run_goal("demo6-goal-rerun", specs)
            accepted = bool(out2.get("all_accepted"))
            print("[goal] first pass interrupted by the kill; re-run "
                  "under the new leader")
        state2 = raft.client.read()
        placed2 = sum(1 for k in state2["kv"] if k.startswith("placement:"))
        print(f"[goal] fully accepted under the new leader: {accepted}; "
              f"committed placements after the kill: {placed2} of "
              f"{len(actors)} (lost {len(actors) - placed2})")

        sealer = TraceSealer(coord.traces, os.path.join(root, "seals"),
                             segment_size=10)
        seals = sealer.seal_complete_segments()
        verdict = sealer.verify()
        print(f"[trace] sealed {len(seals)} segment(s) of 10 records, "
              f"tamper-evident sealing (not WORM); verification: "
              f"{verdict['ok']} ({verdict['reason']})")
        print(f"[trace] chain valid: {coord.traces.verify_chain()}")
        return 0 if accepted and verdict["ok"] else 1
    finally:
        cluster.stop()
        raft.stop()
        shutil.rmtree(root, ignore_errors=True)

if __name__ == "__main__":
    raise SystemExit(main())
