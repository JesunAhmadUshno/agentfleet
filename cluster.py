"""AgentFleet cluster entry point (v5).

    python3 cluster.py [--nodes 3] [--root ./agentfleet-cluster]
                       [--secret <dev secret>]

Boots one coordinator plus N worker node processes on localhost,
each node with its own store directory under --root, the coordinator
with the shared trace store in --root/coordinator. Prints the
cluster API URL and one operator token, and writes both to
<root>/coordinator.json for scripts and the deployment launcher.

The cluster is a multi-process deployment on one machine (localhost
only). It is not a multi-host deployment; see the coordinator module
docstring and SPEC.md for the honest scope.

On shutdown (SIGTERM or Ctrl-C) the whole cluster stops cleanly:
the API server shuts down, every node process is terminated and
reaped, and the coordinator trace store is closed.
"""
from __future__ import annotations
import argparse, os, signal, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agentfleet.coordinator import Cluster

DEV_SECRET = b"agentfleet-cluster-dev-secret-0123456789"

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AgentFleet cluster")
    ap.add_argument("--nodes", type=int, default=3)
    ap.add_argument("--root", default="./agentfleet-cluster")
    ap.add_argument("--secret", default=os.environ.get("AGENTFLEET_SECRET"))
    ap.add_argument("--subject", default="operator")
    args = ap.parse_args(argv)

    secret = args.secret.encode() if isinstance(args.secret, str) \
        else (args.secret or DEV_SECRET)
    cluster = Cluster(args.root, n_nodes=args.nodes, secret=secret)
    info = cluster.start(subject=args.subject)
    print(f"AgentFleet cluster on {info['url']} (root: {args.root})", flush=True)
    for nid, url in info["nodes"].items():
        print(f"  {nid}: {url} (pid {cluster.node_pid(nid)})", flush=True)
    print(f"operator token (subject {args.subject}): {info['operator_token']}",
          flush=True)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda signum, frame: stop.set())
    signal.signal(signal.SIGINT, lambda signum, frame: stop.set())
    try:
        while not stop.is_set():
            time.sleep(0.2)
    finally:
        print("shutting down: stopping nodes and closing the trace store",
              flush=True)
        cluster.stop()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
