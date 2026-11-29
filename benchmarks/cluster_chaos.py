"""v5 cluster chaos: kill a node process mid-run and measure recovery.

A 3-node cluster (real node processes on localhost) runs a goal of
checkpointed actors. Mid-run, one node process is SIGKILLed. The
coordinator's heartbeat loop must detect the loss, re-place the dead
node's actors onto surviving nodes from the coordinator's checkpoint
store, and the goal must still finish. Measured, per run:

- detection time: kill to the coordinator marking the node dead
- re-placement count: actors moved to surviving nodes
- tasks completed after the kill
- checkpointed state loss: re-placed actors whose restored state
  differs from the checkpoint of record (target 0, reported as
  measured either way)
- in-flight retries: tasks that were inside the dead node when it
  died and had to be retried elsewhere
- wall time to full recovery: kill to the goal fully accepted

Reported as two full runs, both printed, not a median: a chaos run
is a single story, and the second run exists to show the first was
not luck. Scope: localhost, one machine, processes not hosts.

The federation-leader variant from the original design note is NOT
run: this design has no federation leader node (federation in v3 is
a two-fleet handshake with no leader role), so there is no leader to
kill. Stated plainly here instead of faked.
"""
from __future__ import annotations
import os, shutil, sys, tempfile, threading, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from agentfleet.coordinator import Cluster

SECRET = b"cluster-chaos-secret-0123456789abcdef"

def one_run(run_no: int) -> dict:
    root = tempfile.mkdtemp(prefix=f"agentfleet-chaos{run_no}-")
    cluster = Cluster(root, n_nodes=3, secret=SECRET,
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        cluster.start()
        coord = cluster.coordinator
        # six actors with checkpointed progress, spread across nodes
        actors = [f"actor-{i}" for i in range(6)]
        for i, aid in enumerate(actors):
            coord.place_actor(aid, {"progress": i, "history": list(range(i))})
        placements_before = dict(coord.placements)
        victim = placements_before["actor-0"]
        victim_actors = sorted(a for a, n in placements_before.items()
                               if n == victim)
        # warm-up tasks so every actor has a post-placement checkpoint
        for aid in actors:
            coord.run_task(aid, "sum_to", {"n": 10})
        checkpoints = {aid: dict(coord.actor_state[aid]) for aid in actors}
        tasks_before = coord.tasks_completed
        coord.tick()  # refresh every heartbeat so detection timing is honest

        # the goal: a wave of slow tasks across all actors, run from a
        # driver thread so the kill lands mid-run
        goal_specs = [{"actor_id": aid, "task": "sleep",
                       "payload": {"seconds": 0.4}} for aid in actors]
        outcome: dict = {}
        def drive():
            try:
                outcome["goal"] = coord.run_goal("chaos-goal", goal_specs)
            except Exception as e:
                outcome["error"] = f"{type(e).__name__}: {e}"
        driver = threading.Thread(target=drive)
        driver.start()
        time.sleep(0.5)  # let the wave get in flight
        t_kill = time.time()
        cluster.kill_node(victim, sig=9)
        # detection loop: tick until the coordinator marks the loss
        detected_at = None
        while time.time() - t_kill < 15:
            actions = coord.tick()
            if victim in actions["lost"]:
                detected_at = time.time()
                break
            time.sleep(0.1)
        driver.join(timeout=60)
        t_done = time.time()
        # state loss as measured by the coordinator at re-placement
        # time: the state the surviving node reported holding, across
        # the process boundary, against the checkpoint of record.
        # (Comparing end-of-goal state to the pre-kill checkpoint
        # would count the goal tasks that legitimately advanced the
        # state after recovery as loss; that was this script's first
        # metric and it was wrong, recorded in AUDIT.md.)
        status = coord.status()
        loss = status["replacement_state_loss"]
        # belt and braces: the pre-kill checkpointed keys that no task
        # writes (progress, history) must still be intact at the end
        for aid in victim_actors:
            for k in ("progress", "history"):
                assert coord.actor_state[aid][k] == checkpoints[aid][k]
        return {"run": run_no, "victim_node": victim,
                "victim_actors": victim_actors,
                "detection_ms": round((detected_at - t_kill) * 1000, 1)
                if detected_at else None,
                "replaced": status["replacements"],
                "tasks_completed_after_kill": coord.tasks_completed - tasks_before,
                "inflight_retries": coord.inflight_retries,
                "checkpointed_state_loss": loss,
                "recovery_wall_ms": round((t_done - t_kill) * 1000, 1),
                "goal_all_accepted": bool(outcome.get("goal", {})
                                           .get("all_accepted")),
                "goal_error": outcome.get("error"),
                "nodes_alive": sum(1 for n in status["nodes"] if n["alive"])}
    finally:
        cluster.stop()
        shutil.rmtree(root, ignore_errors=True)

def main() -> int:
    print("AgentFleet v5 cluster chaos: SIGKILL one node mid-goal, 3 nodes, "
          "localhost, one machine")
    for run_no in (1, 2):
        r = one_run(run_no)
        print(f"run {r['run']}: victim {r['victim_node']} "
              f"hosting {r['victim_actors']}")
        print(f"  detection time: {r['detection_ms']} ms")
        print(f"  actors re-placed: {r['replaced']}")
        print(f"  tasks completed after the kill: "
              f"{r['tasks_completed_after_kill']}")
        print(f"  in-flight retries: {r['inflight_retries']}")
        print(f"  checkpointed state loss: {r['checkpointed_state_loss']}")
        print(f"  wall time to full recovery: {r['recovery_wall_ms']} ms")
        print(f"  goal fully accepted: {r['goal_all_accepted']} "
              f"(error: {r['goal_error']}), nodes alive at end: "
              f"{r['nodes_alive']} of 3")
    print("federation-leader kill: not run. This design has no federation "
          "leader node (v3 federation is a two-fleet handshake, no leader "
          "role), so there is no leader to kill. Stated, not faked.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
