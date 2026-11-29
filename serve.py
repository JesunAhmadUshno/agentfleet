"""AgentFleet service entry point (v4).

    python3 serve.py [--host 127.0.0.1] [--port 8765]
                     [--store-dir ./agentfleet-store]
                     [--secret <dev secret>]

Boots the HTTP service from the disk store (snapshots, manifest, and
the SQLite trace in --store-dir), issues one operator token for the
local operator, and prints it. The token is the API credential for
this boot; it is printed once, on the operator's own terminal, and
nowhere else. The default secret is a labelled development secret:
pass --secret (or set AGENTFLEET_SECRET) for anything real.

On shutdown (Ctrl-C) the fleet state is persisted to the store
directory and the trace database is closed cleanly.
"""
from __future__ import annotations
import argparse, os, signal, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agentfleet.service import FleetService, ServiceServer
from agentfleet.store import restore_fleet

DEV_SECRET = b"agentfleet-dev-secret-change-me-0123456789"

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AgentFleet HTTP service")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--store-dir", default="./agentfleet-store")
    ap.add_argument("--secret", default=os.environ.get("AGENTFLEET_SECRET"))
    ap.add_argument("--subject", default="operator")
    args = ap.parse_args(argv)

    secret = args.secret.encode() if isinstance(args.secret, str) else (args.secret or DEV_SECRET)
    service = FleetService(secret, store_dir=args.store_dir)
    manifest = os.path.join(args.store_dir, "manifest.json")
    if os.path.exists(manifest):
        scheduler, reputation = restore_fleet(args.store_dir,
                                              max_workers=service.scheduler.max_workers)
        service.scheduler = scheduler
        service.reputation = reputation
        print(f"restored {len(scheduler.actors)} actors from {args.store_dir}")
    token = service.issue_operator_token(
        args.subject, ["spawn", "read", "write", "run", "halt"])
    server = ServiceServer(service, host=args.host, port=args.port)
    print(f"AgentFleet service on {server.url} (store: {args.store_dir})", flush=True)
    print(f"operator token (subject {args.subject}): {token.raw}", flush=True)
    # systemd stops services with SIGTERM: shut down cleanly (persist
    # and close) instead of dying on the signal. shutdown() cannot run
    # in the serve_forever thread, so the handler hands it to a thread.
    signal.signal(signal.SIGTERM,
                  lambda signum, frame: threading.Thread(
                      target=server.shutdown, daemon=True).start())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("shutting down: persisting fleet state")
    finally:
        server.shutdown()
        service.persist()
        service.close()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
