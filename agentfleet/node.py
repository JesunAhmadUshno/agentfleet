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
machine, so token verification is local. The API shape and the
attenuation rules are the parts this file claims.

v7 note: when SVID material is supplied (boot_node's tls_material,
or the process entry point's --svid-* arguments), the node serves
the same API over mTLS instead: the node's SPIRE-issued SVID is
its server certificate, a client certificate is required at the
handshake, and the peer's SPIFFE ID, read from the presented
certificate, must be in the node's allowlist before any route is
served (agentfleet/mtls.py). Plain HTTP remains the weaker
shared-secret mode and is labelled that way in the docs.
"""
from __future__ import annotations
import argparse, json, os, signal, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import mtls as _mtls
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
            if getattr(self.server, "tls_enabled", False):
                # v7 mTLS: the handshake already required a client
                # certificate chained to the trust bundle. What
                # remains is identity: the SPIFFE ID in that
                # certificate must be one this node accepts work
                # from. A valid certificate with an unexpected ID is
                # refused here, with the presented ID named.
                presented = _mtls.peer_spiffe_ids(self.request)
                allowed = getattr(self.server, "allowed_peer_ids", set())
                if not any(p in allowed for p in presented):
                    self.close_connection = True
                    self._send(403, {"error": "peer SPIFFE ID not allowed: "
                                     f"presented {presented or 'none'}, "
                                     f"allowed {sorted(allowed)}"})
                    return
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

    def handle_error(self, request, client_address):
        # A plain-HTTP or otherwise malformed connection to an mTLS
        # listener dies inside the TLS handshake; the default
        # handler prints a full traceback for what is an expected,
        # refused connection. One line is the honest amount of log.
        exc = sys.exc_info()[1]
        print(f"node: refused connection from {client_address}: "
              f"{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    def __init__(self, service: NodeService, host: str = "127.0.0.1", port: int = 0,
                 tls_material=None, allowed_peer_ids=None):
        self.service = service
        self.tls_enabled = tls_material is not None
        self.allowed_peer_ids = set(allowed_peer_ids or ())
        super().__init__((host, port), make_node_handler(service))
        if tls_material is not None:
            ctx = _mtls.server_context(tls_material)
            self.socket = ctx.wrap_socket(self.socket, server_side=True)

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        scheme = "https" if self.tls_enabled else "http"
        return f"{scheme}://{host}:{port}"

def rebind_server(server: NodeServer, tls_material=None,
                  allowed_peer_ids=None) -> NodeServer:
    """Stop a node's listener and rebind a new one on the same
    address, over the SAME NodeService. This is the v7 certificate
    rotation path: re-fetch the SVID, rebind the listener on the
    new material, and every actor, checkpoint, and counter in the
    service carries over untouched, because none of it ever lived
    in the listener. Labelled exactly that: re-fetch plus listener
    restart, not a hot socket swap."""
    host, port = server.server_address[:2]
    service = server.service
    server.shutdown()
    server.server_close()
    return NodeServer(service, host=host, port=port,
                      tls_material=tls_material,
                      allowed_peer_ids=allowed_peer_ids)

def boot_node(node_id: str, store_dir: str, secret: bytes,
              host: str = "127.0.0.1", port: int = 0,
              tls_material=None, allowed_peer_ids=None):
    """Build the node service and server and write the ready file
    (atomically, so a reader never sees a partial file). Split out of
    main() so the boot path is unit-testable in-process; the process
    entry point below only adds argument parsing and the serve loop.
    With tls_material given, the server speaks mTLS and the ready
    file's URL is https."""
    service = NodeService(secret, node_id, store_dir)
    server = NodeServer(service, host=host, port=port,
                        tls_material=tls_material,
                        allowed_peer_ids=allowed_peer_ids)
    ready = {"node_id": node_id, "url": server.url, "pid": os.getpid(),
             "tls": server.tls_enabled}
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
    ap.add_argument("--svid-cert", default=None,
                    help="v7 mTLS: this node's SVID certificate (PEM)")
    ap.add_argument("--svid-key", default=None,
                    help="v7 mTLS: this node's SVID private key (PEM)")
    ap.add_argument("--svid-bundle", default=None,
                    help="v7 mTLS: the SPIRE trust bundle (PEM)")
    ap.add_argument("--peer-ids", default="",
                    help="v7 mTLS: comma-separated SPIFFE IDs accepted as peers")
    args = ap.parse_args(argv)
    if not args.secret:
        print("node: no secret (pass --secret or set AGENTFLEET_SECRET)", file=sys.stderr)
        return 2
    tls_material = None
    allowed = None
    if args.svid_cert:
        if not (args.svid_key and args.svid_bundle):
            print("node: --svid-cert requires --svid-key and --svid-bundle",
                  file=sys.stderr)
            return 2
        from .spiffe import parse_svid_spiffe_ids
        with open(args.svid_cert, "rb") as f:
            ids = parse_svid_spiffe_ids(f.read())
        if not ids:
            print("node: --svid-cert carries no SPIFFE ID", file=sys.stderr)
            return 2
        tls_material = _mtls.SvidMaterial(spiffe_id=ids[0],
                                          cert_path=args.svid_cert,
                                          key_path=args.svid_key,
                                          bundle_path=args.svid_bundle)
        allowed = {p.strip() for p in args.peer_ids.split(",") if p.strip()}
    service, server = boot_node(args.node_id, args.store_dir,
                                args.secret.encode(), host=args.host,
                                port=args.port, tls_material=tls_material,
                                allowed_peer_ids=allowed)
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
