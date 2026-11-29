"""v5: Worker node. One fleet, many nodes, each node its own process.

v4 made the fleet a deployable service on one process. v5 splits the
work across processes: a worker node is a separate OS process that
runs the v4 process runner, keeps its actors' checkpoints in its own
disk snapshot store, and exposes a small HTTP API to the coordinator:

    GET  /health                       no auth
    POST /heartbeat  { }               scope: heartbeat
    POST /actors     {actor_id, state} scope: execute
    GET  /actors/<id>                  scope: heartbeat
    POST /tasks      {actor_id, task, payload}  scope: execute
    POST /drain      { }               scope: drain

Node identity is an agent identity: the coordinator issues every
caller a short-lived token from the cluster authority, attenuated to
the node-facing scopes (execute, heartbeat, drain). The node verifies
every non-health request against the cluster authority (signature,
expiry, scope) before doing any work. A request that fails the token
check is refused: 401 with no token, 403 with the denial reason
named. A node never mints tokens and never widens a scope; it only
verifies.

Every task runs through the v4 ProcessRunner, so task code executes
in a grandchild process under the v4 limits, and the result returns
labelled tainted, exactly as in v4. After every task the node
checkpoints the actor's updated state into its own content-addressed
disk store and returns the new state and checkpoint hash to the
coordinator, which keeps the authoritative checkpoint copy. That
split is what lets the coordinator re-place a dead node's actors
with zero checkpointed state loss: the node is a cache and an
executor, never the only holder of state.

Honest scope: node and coordinator share the cluster secret on one
machine, so token verification is local. Production form is SPIFFE
SVIDs with mTLS between nodes (SPEC.md mapping); the API shape and
the attenuation rules are the parts this file claims.
"""
from __future__ import annotations
import argparse, json, os, signal, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .identity import IdentityAuthority
from .runner import ProcessRunner
from .store import DiskSnapshotStore

NODE_SCOPES = {"heartbeat": "heartbeat", "actors_write": "execute",
               "actors_read": "heartbeat", "tasks": "execute", "drain": "drain"}

class NodeService:
    """The in-process logic of one worker node. The HTTP layer below
    is a thin authenticated front over this class, so tests can drive
    the logic directly and the process entry point stays small."""
    def __init__(self, secret: bytes, node_id: str, store_dir: str,
                 runner: ProcessRunner | None = None):
        self.authority = IdentityAuthority(secret)
        self.node_id = node_id
        self.store_dir = store_dir
        os.makedirs(store_dir, exist_ok=True)
        self.snapshots = DiskSnapshotStore(os.path.join(store_dir, "snapshots"))
        self.runner = runner or ProcessRunner()
        self.actors: dict[str, dict] = {}
        self.tasks_completed = 0
        self.tasks_failed = 0
        self.draining = False
        self.started_at = time.time()
        # RLock, not Lock: run_task auto-places an unknown actor by
        # calling place_actor while already holding the lock, and a
        # plain Lock deadlocks on that path (found by the v5 branch
        # tests; the coordinator always placed first, so no earlier
        # test exercised auto-place).
        self._lock = threading.RLock()

    # ---- auth ----
    def verify(self, raw: str | None, scope: str) -> dict:
        if not raw:
            raise PermissionError("no token presented: unauthenticated")
        return self.authority.verify(raw, scope)

    # ---- actors ----
    def place_actor(self, actor_id: str, state: dict | None = None) -> dict:
        with self._lock:
            state = dict(state or {})
            h = self.snapshots.put(actor_id, state)
            self.actors[actor_id] = {"state": state, "checkpoint": h, "steps": 0}
            return {"actor_id": actor_id, "checkpoint": h, "node": self.node_id}

    def actor_info(self, actor_id: str) -> dict | None:
        with self._lock:
            a = self.actors.get(actor_id)
            if a is None:
                return None
            return {"actor_id": actor_id, "state": a["state"],
                    "checkpoint": a["checkpoint"], "steps": a["steps"],
                    "node": self.node_id}

    def remove_actor(self, actor_id: str) -> None:
        with self._lock:
            self.actors.pop(actor_id, None)

    # ---- tasks ----
    def run_task(self, actor_id: str, task: str, payload: dict | None = None) -> dict:
        if self.draining:
            return {"status": "denied", "error": "node is draining: no new tasks accepted",
                    "actor_id": actor_id, "node": self.node_id}
        with self._lock:
            if actor_id not in self.actors:
                self.place_actor(actor_id, {})
        result = self.runner.run(task, payload or {})
        with self._lock:
            a = self.actors[actor_id]
            if result.status == "ok":
                a["steps"] += 1
                a["state"] = {**a["state"], "last_task": task,
                              "last_output": result.output, "steps": a["steps"]}
                a["checkpoint"] = self.snapshots.put(actor_id, a["state"])
                self.tasks_completed += 1
            else:
                self.tasks_failed += 1
            return {"status": result.status, "output": result.output,
                    "error": result.error, "wall_ms": result.wall_ms,
                    "tainted": result.tainted, "actor_id": actor_id,
                    "node": self.node_id, "state": a["state"],
                    "checkpoint": a["checkpoint"]}

    # ---- heartbeat and drain ----
    def heartbeat(self) -> dict:
        with self._lock:
            return {"node_id": self.node_id, "ts": time.time(),
                    "actors": len(self.actors),
                    "actor_ids": sorted(self.actors),
                    "tasks_completed": self.tasks_completed,
                    "tasks_failed": self.tasks_failed,
                    "draining": self.draining,
                    "uptime_s": round(time.time() - self.started_at, 3)}

    def drain(self) -> dict:
        with self._lock:
            self.draining = True
            return {"node_id": self.node_id, "draining": True,
                    "actors": len(self.actors),
                    "tasks_completed": self.tasks_completed}

# ---- HTTP layer ----
def _route(method: str, path: str) -> tuple[str | None, str | None]:
    parts = [p for p in path.split("/") if p]
    if method == "GET" and parts == ["health"]:
        return "health", None
    if method == "POST" and parts == ["heartbeat"]:
        return "heartbeat", None
    if method == "POST" and parts == ["actors"]:
        return "actors_write", None
    if method == "GET" and len(parts) == 2 and parts[0] == "actors":
        return "actors_read", parts[1]
    if method == "POST" and parts == ["tasks"]:
        return "tasks", None
    if method == "POST" and parts == ["drain"]:
        return "drain", None
    return None, None

def make_node_handler(service: NodeService):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, code: int, obj: dict) -> None:
            body = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _token(self) -> str | None:
            raw = self.headers.get("X-AgentFleet-Token")
            if raw:
                return raw
            auth = self.headers.get("Authorization", "")
            return auth[len("Bearer "):] if auth.startswith("Bearer ") else None

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n == 0:
                return {}
            return json.loads(self.rfile.read(n).decode())

        def _handle(self, method: str) -> None:
            route, arg = _route(method, self.path)
            if route is None:
                self._send(404, {"error": f"no such route: {method} {self.path}"})
                return
            if route == "health":
                hb = service.heartbeat()
                self._send(200, {"status": "ok", **hb})
                return
            raw = self._token()
            if not raw:
                self._send(401, {"error": "no token presented: unauthenticated"})
                return
            try:
                payload = service.verify(raw, NODE_SCOPES[route])
            except PermissionError as e:
                self._send(403, {"error": f"denied: {e}"})
                return
            who = {"actor": payload["wid"], "subject": payload["sub"]}
            try:
                body = self._body() if method == "POST" else {}
            except Exception:
                self._send(400, {"error": "request body is not valid JSON", **who})
                return
            try:
                if route == "heartbeat":
                    self._send(200, {**service.heartbeat(), **who})
                elif route == "actors_write":
                    out = service.place_actor(body["actor_id"], body.get("state", {}))
                    self._send(201, {**out, **who})
                elif route == "actors_read":
                    out = service.actor_info(arg)
                    if out is None:
                        self._send(404, {"error": f"no such actor: {arg}", **who})
                    else:
                        self._send(200, {**out, **who})
                elif route == "tasks":
                    out = service.run_task(body["actor_id"], body.get("task", "echo"),
                                           body.get("payload", {}))
                    code = 409 if out["status"] == "denied" else 200
                    self._send(code, {**out, **who})
                elif route == "drain":
                    self._send(200, {**service.drain(), **who})
            except KeyError as e:
                self._send(400, {"error": f"missing field: {e}", **who})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}", **who})

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return Handler

class NodeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, service: NodeService, host: str = "127.0.0.1", port: int = 0):
        self.service = service
        super().__init__((host, port), make_node_handler(service))

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

def boot_node(node_id: str, store_dir: str, secret: bytes,
              host: str = "127.0.0.1", port: int = 0):
    """Build the node service and server and write the ready file
    (atomically, so a reader never sees a partial file). Split out of
    main() so the boot path is unit-testable in-process; the process
    entry point below only adds argument parsing and the serve loop."""
    service = NodeService(secret, node_id, store_dir)
    server = NodeServer(service, host=host, port=port)
    ready = {"node_id": node_id, "url": server.url, "pid": os.getpid()}
    ready_path = os.path.join(store_dir, "ready.json")
    tmp_path = ready_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(ready, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, ready_path)
    return service, server

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AgentFleet worker node")
    ap.add_argument("--node-id", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--store-dir", required=True)
    ap.add_argument("--secret", default=os.environ.get("AGENTFLEET_SECRET"))
    args = ap.parse_args(argv)
    if not args.secret:
        print("node: no secret (pass --secret or set AGENTFLEET_SECRET)", file=sys.stderr)
        return 2
    service, server = boot_node(args.node_id, args.store_dir,
                                args.secret.encode(), host=args.host,
                                port=args.port)
    print(f"AgentFleet node {args.node_id} on {server.url} "
          f"(store: {args.store_dir})", flush=True)
    signal.signal(signal.SIGTERM,
                  lambda signum, frame: threading.Thread(
                      target=server.shutdown, daemon=True).start())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
