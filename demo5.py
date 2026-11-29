"""AgentFleet v5 demo: the distributed round.

Boots a real 3-node cluster (three node processes on localhost, one
coordinator), runs a goal across the nodes, kills one node process
mid-run with SIGKILL, watches the coordinator detect the loss and
re-place its actors onto the surviving nodes from disk checkpoints,
finishes the goal, and shuts the whole cluster down clean.

    python3 demo5.py
"""
from __future__ import annotations
import os, shutil, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agentfleet.coordinator import Cluster

SECRET = b"demo5-cluster-secret-0123456789abcdef"

def main() -> int:
    root = tempfile.mkdtemp(prefix="agentfleet-demo5-")
    cluster = Cluster(root, n_nodes=3, secret=SECRET,
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        info = cluster.start()
        coord = cluster.coordinator
        print(f"cluster up: coordinator API at {info['url']}")
        for nid, url in info["nodes"].items():
            print(f"  {nid} at {url} (pid {cluster.node_pid(nid)})")

        actors = [f"actor-{i}" for i in range(6)]
        for i, aid in enumerate(actors):
            out = coord.place_actor(aid, {"progress": i})
            print(f"placed {aid} on {out['node']} "
                  f"(checkpoint {out['checkpoint'][:12]})")
        for aid in actors:
            out = coord.run_task(aid, "sum_to", {"n": 20})
            print(f"task on {aid} via {out['node']}: sum_to(20) = "
                  f"{out['output']['sum']}")

        victim = coord.placements["actor-0"]
        hosted = sorted(a for a, n in coord.placements.items() if n == victim)
        specs = [{"actor_id": aid, "task": "sleep",
                  "payload": {"seconds": 0.4}} for aid in actors]
        outcome: dict = {}
        def drive():
            try:
                outcome["goal"] = coord.run_goal("demo5-goal", specs)
            except Exception as e:
                outcome["goal"] = {"all_accepted": False,
                                   "error": f"{type(e).__name__}: {e}"}
        driver = threading.Thread(target=drive)
        driver.start()
        time.sleep(0.5)
        coord.tick()  # fresh heartbeats before the kill
        print(f"killing {victim} (hosts {hosted}) with SIGKILL mid-goal")
        t0 = time.time()
        cluster.kill_node(victim, sig=9)
        while time.time() - t0 < 15:
            actions = coord.tick()
            if actions["lost"]:
                print(f"coordinator detected the loss in "
                      f"{round((time.time() - t0) * 1000, 1)} ms, "
                      f"re-placed {actions['replaced']} actors, "
                      f"checkpointed state loss {actions['state_loss']}")
                break
            time.sleep(0.1)
        driver.join(timeout=60)
        goal = outcome["goal"]
        print(f"goal after the kill: all accepted = {goal['all_accepted']}, "
              f"in-flight retries = {coord.inflight_retries}")
        st = coord.status()
        print(f"cluster status: tasks completed {st['tasks_completed']}, "
              f"replacements {st['replacements']}, halts {st['halts']}, "
              f"trace chain valid {st['chain_valid']}")
        for n in st["nodes"]:
            print(f"  {n['node_id']}: alive={n['alive']} "
                  f"actors={n['actors']} tasks={n['tasks_completed']}")
    finally:
        cluster.stop()
        shutil.rmtree(root, ignore_errors=True)
        print("cluster shut down clean: all node processes stopped, "
              "trace store closed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
