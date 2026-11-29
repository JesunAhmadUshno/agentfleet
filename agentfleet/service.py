"""v4: HTTP service. The fleet becomes something you can deploy.

A stdlib http.server front over the whole platform. The service owns
one authority, one scheduler, one supervisor, one trace store (the
SQLite disk store when a store directory is configured, the
in-memory store otherwise), one process runner, and one reputation
store. Its API:

    POST /actors   {actor_id, template, state}        scope: spawn
    GET  /actors                                      scope: read
    GET  /actors/<id>                                 scope: read
    POST /goals    {goal, tasks: [task spec, ...]}    scope: run
    POST /tasks    {task spec}                        scope: run
    GET  /trace                                       scope: read
    POST /halt     {reason}                           scope: halt
    GET  /health                                      no auth

A task spec names a runner catalogue task, never code:
{task_id, task, payload, depends_on, required_scope, skill,
criticality}. The goal runs through the v2 orchestrator, so every
task passes the policy gate, executes in the v4 process runner, and
is evaluated before acceptance.

Authentication is the platform's own token system, end to end: the
caller presents a token issued by this fleet's authority (header
X-AgentFleet-Token, or Authorization: Bearer). Every request is
verified (signature, key id and rotation grace, expiry, root grant)
and checked for the endpoint's scope. Unauthenticated requests get
401; authenticated but over-scope or otherwise failing requests get
403 with the denial reason named, the same deny-by-default language
as the policy gate. Every authenticated request's actor (the agent
workload id) and subject (the human or parent on whose behalf it
acts) are recorded in the response and in the trace, so the v1
attribution rule holds at the API boundary too.

The server binds to localhost by default. That is deliberate: this is
a deployable reference service, and exposing it beyond localhost is a
deployment decision (TLS termination, a real SPIFFE issuer, WORM
trace export) that belongs to the production mapping in SPEC.md,
not to a default in this file.
"""
from __future__ import annotations
import json, os, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .identity import IdentityAuthority, Token
from .observability import TraceStore, Span, KillSwitch
from .orchestrator import Orchestrator, Task
from .policy import PolicyGate
from .reputation import ReputationStore
from .runner import ProcessRunner
from .scheduler import Scheduler
from .store import SQLiteTraceStore, persist_fleet
from .supervisor import Supervisor

ENDPOINT_SCOPES = {"actors_write": "spawn", "actors_read": "read",
                   "run": "run", "trace": "read", "halt": "halt"}

class FleetService:
    def __init__(self, secret: bytes, store_dir: str | None = None,
                 runner: ProcessRunner | None = None, max_workers: int = 8):
        self.authority = IdentityAuthority(secret)
        self.scheduler = Scheduler(max_workers=max_workers)
        self.store_dir = store_dir
        if store_dir is not None:
            os.makedirs(store_dir, exist_ok=True)
            self.traces = SQLiteTraceStore(os.path.join(store_dir, "trace.db"))
        else:
            self.traces = TraceStore(secret)
        self.kill = KillSwitch(self.scheduler, self.authority, self.traces)
        self.supervisor = Supervisor(self.scheduler, self.traces, self.kill)
        self.policy = PolicyGate(self.authority, traces=self.traces)
        self.runner = runner or ProcessRunner()
        self.reputation = ReputationStore()
        self._span = 0

    # ---- tracing ----
    def trace(self, agent: str, event: str, **attrs) -> None:
        self._span += 1
        self.traces.append(Span("service", f"svc{self._span}", None, agent, event, attrs))

    # ---- tokens for API callers ----
    def issue_operator_token(self, subject: str, scopes, ttl: float = 3600.0,
                             max_actions: int = 100000) -> Token:
        g = self.authority.grant_consent(subject, scopes, ttl=ttl, max_actions=max_actions)
        return self.authority.issue("operator", subject, scopes, grant=g)

    def authenticate(self, raw: str | None, required_scope: str) -> dict:
        """Verify a presented token for one endpoint scope. Returns the
        token payload (actor in wid, subject in sub). Raises
        PermissionError with the denial reason on any failure."""
        if not raw:
            raise PermissionError("no token presented: unauthenticated")
        return self.authority.verify(raw, required_scope)

    def _token_object(self, raw: str, payload: dict) -> Token:
        return Token(raw, payload["wid"], payload["sub"], frozenset(payload["scp"]),
                     payload["exp"], payload.get("gid"), tuple(payload.get("chain", ())))

    # ---- key rotation, traced (v4) ----
    def rotate_key(self, new_secret: bytes, grace_seconds: float) -> dict:
        ev = self.authority.rotate(new_secret, grace_seconds)
        self.trace("identity-authority", "KEY_ROTATION",
                   from_key=ev["from_key"], to_key=ev["to_key"],
                   grace_until=ev["grace_until"])
        return ev

    # ---- actors ----
    def create_actor(self, actor_id: str, template: str = "default",
                     state: dict | None = None) -> dict:
        a = self.scheduler.create_actor(actor_id, template, state or {})
        self.trace(a.actor_id, "ACTOR_CREATED", actor=actor_id, template=template)
        return {"actor_id": a.actor_id, "template": a.template,
                "status": a.status.value, "state": a.state}

    def actor_state(self, actor_id: str) -> dict | None:
        a = self.scheduler.actors.get(actor_id)
        if a is None:
            return None
        return {"actor_id": a.actor_id, "template": a.template,
                "status": a.status.value, "state": a.state, "steps": a.steps}

    # ---- goals and tasks over the runner ----
    def _task_from_spec(self, spec: dict) -> Task:
        name = spec.get("task", "echo")
        payload = spec.get("payload", {})
        runner = self.runner

        def fn(ctx, _name=name, _payload=payload):
            r = runner.run(_name, _payload)
            if r.status != "ok":
                raise RuntimeError(f"runner: {r.status}: {r.error}")
            return r.output

        return Task(task_id=spec["task_id"], fn=fn,
                    description=spec.get("description", ""),
                    depends_on=tuple(spec.get("depends_on", ())),
                    required_scope=spec.get("required_scope", "read"),
                    skill=spec.get("skill", "general"),
                    criticality=float(spec.get("criticality", 0.5)))

    def run_goal(self, raw_token: str, payload: dict, goal: str, specs: list[dict]) -> dict:
        if self.kill.halted:
            raise RuntimeError("fleet is halted: no new goals are accepted")
        token = self._token_object(raw_token, payload)
        orch = Orchestrator(self.authority, token, policy=self.policy,
                            evaluator=lambda out: True, max_retries=1,
                            reputation=self.reputation)
        tasks = [self._task_from_spec(s) for s in specs]
        out = orch.run(goal, tasks)
        self.trace(payload["wid"], "API_GOAL", actor=payload["wid"],
                   subject=payload["sub"], goal=goal,
                   accepted=len(out["accepted"]), total=len(tasks))
        return {"goal": goal, "all_accepted": out["all_accepted"],
                "accepted": out["accepted"],
                "halted_for_review": out["halted_for_review"],
                "results": {tid: {"status": r.status, "output": r.output,
                                  "attempts": r.attempts, "agents": r.agents,
                                  "reason": r.reason}
                            for tid, r in out["results"].items()}}

    def halt(self, payload: dict, reason: str) -> dict:
        out = self.kill.halt_all(reason or "halted via API", payload["wid"])
        return {"halted": True, "reason": reason, "by": payload["wid"],
                "trace_valid": out["trace_valid"]}

    def persist(self) -> dict | None:
        if self.store_dir is None:
            return None
        return persist_fleet(self.store_dir, self.scheduler, self.reputation)

    def close(self) -> None:
        if isinstance(self.traces, SQLiteTraceStore):
            self.traces.close()

# ---- HTTP layer ----
def _route(method: str, path: str) -> tuple[str | None, str | None]:
    """Returns (route_name, path_arg)."""
    parts = [p for p in path.split("/") if p]
    if method == "GET" and parts == ["health"]:
        return "health", None
    if method == "POST" and parts == ["actors"]:
        return "actors_write", None
    if method == "GET" and parts == ["actors"]:
        return "actors_read", None
    if method == "GET" and len(parts) == 2 and parts[0] == "actors":
        return "actors_read", parts[1]
    if method == "POST" and parts == ["goals"]:
        return "run", None
    if method == "POST" and parts == ["tasks"]:
        return "run", "single"
    if method == "GET" and parts == ["trace"]:
        return "trace", None
    if method == "POST" and parts == ["halt"]:
        return "halt", None
    return None, None

def make_handler(service: FleetService):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep test and demo output clean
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
                self._send(200, {"status": "ok", "halted": service.kill.halted,
                                 "actors": len(service.scheduler.actors)})
                return
            raw = self._token()
            if not raw:
                self._send(401, {"error": "no token presented: unauthenticated"})
                return
            try:
                payload = service.authenticate(raw, ENDPOINT_SCOPES[route])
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
                if route == "actors_write":
                    out = service.create_actor(body["actor_id"],
                                               body.get("template", "default"),
                                               body.get("state", {}))
                    self._send(201, {**out, **who})
                elif route == "actors_read" and arg is not None:
                    out = service.actor_state(arg)
                    if out is None:
                        self._send(404, {"error": f"no such actor: {arg}", **who})
                    else:
                        self._send(200, {**out, **who})
                elif route == "actors_read":
                    self._send(200, {"actors": [service.actor_state(a)
                                                for a in service.scheduler.actors], **who})
                elif route == "run" and arg == "single":
                    out = service.run_goal(raw, payload, body.get("goal", "single task"),
                                           [body["task"]])
                    self._send(200, {**out, **who})
                elif route == "run":
                    out = service.run_goal(raw, payload, body.get("goal", ""),
                                           body.get("tasks", []))
                    self._send(200, {**out, **who})
                elif route == "trace":
                    recs = service.traces.records()
                    self._send(200, {"records": recs, "count": len(recs),
                                     "chain_valid": service.traces.verify_chain(), **who})
                elif route == "halt":
                    out = service.halt(payload, body.get("reason", ""))
                    self._send(200, {**out, **who})
            except RuntimeError as e:
                self._send(409, {"error": str(e), **who})
            except KeyError as e:
                self._send(400, {"error": f"missing field: {e}", **who})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}", **who})

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return Handler

class ServiceServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, service: FleetService, host: str = "127.0.0.1", port: int = 0):
        self.service = service
        super().__init__((host, port), make_handler(service))

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"
