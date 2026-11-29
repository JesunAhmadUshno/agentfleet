"""v5: Coordinator. The supervisor, extended across node processes.

The v2 supervisor watched actors inside one process. The v5
coordinator watches node processes the same way, with the same
rules: heartbeats, loss detection, restart from the last checkpoint,
and every action written to the hash-chained trace (here the shared
SQLite trace store in the coordinator's store directory).

Responsibilities:

- Node registry: every node registers with its URL and receives work
  only over authenticated calls. The coordinator's dispatch token is
  attenuated to the node-facing scopes (execute, heartbeat, drain).
- Placement: an actor is placed on the alive node with the fewest
  hosted actors (load first). Task dispatch order inside a goal is
  reputation ordered (proven actors first), so the actors the fleet
  trusts most are never queued behind unproven ones on a busy node.
- Authoritative checkpoints: the coordinator keeps its own
  content-addressed copy of every actor's checkpointed state in its
  disk store. A node returns the updated state after every task and
  the coordinator checkpoints it before acknowledging the task. A
  node is therefore an executor and a cache, never the only holder
  of state.
- Node loss: heartbeats run on an interval; a node that misses the
  loss timeout (and fails a fresh heartbeat attempt) is marked dead,
  and every actor it hosted is re-placed onto a surviving node from
  the coordinator's checkpoint copy. Checkpointed state loss on
  re-placement is measured per actor (restored state compared to the
  checkpoint of record) and reported, not asserted. The one thing a
  node kill can lose is the task that was in flight inside the dead
  node's runner at the moment of the kill; that task is retried on
  the surviving node and the retry is counted.

The coordinator also serves the cluster API:

    GET  /health     no auth
    GET  /cluster    scope: read   (nodes, actors per node, tasks, halts)
    POST /goals      scope: run    ({goal, tasks: [{actor_id, task, payload}]})
    POST /halt       scope: halt

Honest scope: this is a multi-process cluster on one machine over
localhost. It is not a multi-host deployment: there is no network
partition behaviour to measure on one loopback interface, node and
coordinator share one cluster secret (production: SPIFFE SVIDs and
mTLS), and the coordinator is a single point of control by design
at this level (production: a replicated control plane). The SPEC
mapping says so, and so does this file.

v6 note: the replicated control plane now exists in this repo
(agentfleet/raft.py). When a ControlPlaneClient is attached,
placements, halts, and key rotations commit through the replica
set before the coordinator proceeds; with none attached, the v5
behaviour above is unchanged. The coordinator process itself is
still one process: what is replicated is the control state, not
the coordinator's execution, and the docs say so.

v7 note: when the coordinator is built with tls_material (its own
SPIRE-issued SVID), every node call runs over mTLS: the
coordinator presents its SVID, the node's SVID must chain to the
trust bundle at the handshake, and after connect the coordinator
checks the presented SPIFFE ID is exactly the node it meant to
call before sending the request (agentfleet/mtls.py). A node
whose certificate names a different workload is never sent work.
Without tls_material, calls stay on the v5 plain-HTTP
shared-secret mode, the weaker mode, labelled as such.
"""
from __future__ import annotations
import http.client
import json, os, socket, subprocess, sys, threading, time
import urllib.request, urllib.error, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import mtls as _mtls
from .identity import IdentityAuthority, Token
from .node import NodeService, NodeServer
from .observability import Span
from .reputation import ReputationStore
from .store import DiskSnapshotStore, SQLiteTraceStore

DISPATCH_SCOPES = ("execute", "heartbeat", "drain")
OPERATOR_SCOPES = ("spawn", "read", "write", "run", "halt",
                   "execute", "heartbeat", "drain")

class NodeUnreachable(Exception):
    """A node call failed at the transport level (refused, timeout)."""

def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port

class Coordinator:
    def __init__(self, secret: bytes, store_dir: str,
                 heartbeat_interval: float = 0.5, loss_timeout: float = 1.5,
                 tls_material=None):
        self.authority = IdentityAuthority(secret)
        # v7: our own SVID, presented on every node call; node calls
        # to https URLs run over mTLS with per-node peer ID checks.
        self.tls_material = tls_material
        self._tls_context = (_mtls.client_context(tls_material)
                             if tls_material is not None else None)
        self.store_dir = store_dir
        os.makedirs(store_dir, exist_ok=True)
        self.traces = SQLiteTraceStore(os.path.join(store_dir, "trace.db"))
        self.snapshots = DiskSnapshotStore(os.path.join(store_dir, "snapshots"))
        self.reputation = ReputationStore()
        self.heartbeat_interval = heartbeat_interval
        self.loss_timeout = loss_timeout
        self.nodes: dict[str, dict] = {}
        self.placements: dict[str, str] = {}       # actor_id -> node_id
        self.checkpoints: dict[str, str] = {}      # actor_id -> hash of record
        self.actor_state: dict[str, dict] = {}     # actor_id -> state of record
        self.tasks_completed = 0
        self.tasks_failed = 0
        self.inflight_retries = 0
        self.replacements = 0
        self.replacement_state_loss = 0
        self.halts = 0
        self.halted = False
        self.control_plane = None               # v6: Raft client, optional
        self.control_writes = 0
        self.control_failures = 0
        self._span = 0
        self._lock = threading.Lock()
        self._dispatch = self.authority.issue(
            "coordinator", "cluster-operator", DISPATCH_SCOPES, ttl=86400.0)

    # ---- tracing ----
    def _trace(self, event: str, **attrs) -> None:
        self._span += 1
        self.traces.append(Span("coordinator", f"co{self._span}", None,
                                "coordinator", event, attrs))

    # ---- v6 replicated control plane ----
    def attach_control_plane(self, client) -> None:
        """Attach a Raft ControlPlaneClient. From here on,
        placements commit through the replica set before the
        coordinator proceeds, and halts and key rotations are
        recorded as committed control entries. With no plane
        attached the v5 behaviour is unchanged."""
        self.control_plane = client
        self._trace("CONTROL_PLANE_ATTACHED")

    def _control_write(self, kind: str, key: str, value) -> dict:
        if self.control_plane is None:
            return {"committed": True, "skipped": True}
        out = self.control_plane.write(
            {"kind": kind, "key": key, "value": value})
        if out.get("committed"):
            self.control_writes += 1
            self._trace("CONTROL_COMMITTED", kind=kind, key=key,
                        index=out.get("index"))
        else:
            self.control_failures += 1
            self._trace("CONTROL_WRITE_FAILED", kind=kind, key=key,
                        error=str(out.get("error", "not committed"))[:120])
        return out

    def record_rotation(self, info: dict) -> dict:
        """Record a signing-key rotation as a control entry."""
        out = self._control_write("rotation", "signing-key", info)
        if self.control_plane is not None and not out.get("committed"):
            raise RuntimeError(f"rotation was not committed: {out}")
        return out

    # ---- operator tokens (cluster API callers) ----
    def issue_operator_token(self, subject: str, scopes=OPERATOR_SCOPES,
                             ttl: float = 3600.0, max_actions: int = 100000) -> Token:
        g = self.authority.grant_consent(subject, list(scopes), ttl=ttl,
                                         max_actions=max_actions)
        return self.authority.issue("operator", subject, list(scopes), grant=g)

    def authenticate(self, raw: str | None, required_scope: str) -> dict:
        if not raw:
            raise PermissionError("no token presented: unauthenticated")
        return self.authority.verify(raw, required_scope)

    # ---- node registry and calls ----
    def register_node(self, node_id: str, url: str) -> dict:
        with self._lock:
            self.nodes[node_id] = {"node_id": node_id, "url": url, "alive": True,
                                   "last_seen": time.time(), "actors": set(),
                                   "tasks_completed": 0, "tasks_failed": 0}
        self._trace("NODE_REGISTERED", node=node_id, url=url)
        return self.nodes[node_id]

    def _call_mtls(self, node: dict, method: str, path: str,
                   body: dict | None = None, timeout: float = 5.0) -> dict:
        """One node call over mTLS (v7). The handshake requires the
        node's SVID to chain to the trust bundle; after connect,
        the presented SPIFFE ID must be exactly this node's ID
        before the request is sent. Anything else closes the
        connection and raises NodeUnreachable with the presented
        IDs named."""
        parts = urllib.parse.urlsplit(node["url"])
        data = json.dumps(body).encode() if body is not None else None
        conn = http.client.HTTPSConnection(parts.hostname, parts.port,
                                           context=self._tls_context,
                                           timeout=timeout)
        try:
            conn.connect()
            presented = _mtls.peer_spiffe_ids(conn.sock)
            expected = _mtls.node_spiffe_id(node["node_id"])
            if expected not in presented:
                conn.close()
                raise NodeUnreachable(
                    f"node {node['node_id']} presented SPIFFE IDs "
                    f"{presented or 'none'} over mTLS, expected {expected}")
            headers = {"X-AgentFleet-Token": self._dispatch.raw}
            if data is not None:
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode()
            try:
                payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                payload = {"error": raw}
            if resp.status >= 400:
                raise NodeUnreachable(
                    f"node {node['node_id']} answered {resp.status}: "
                    f"{payload.get('error', resp.reason)}")
            return payload
        except NodeUnreachable:
            raise
        except Exception as e:
            raise NodeUnreachable(f"node {node['node_id']} unreachable "
                                  f"over mTLS: {e}")
        finally:
            conn.close()

    def _call(self, node: dict, method: str, path: str,
              body: dict | None = None, timeout: float = 5.0) -> dict:
        if self._tls_context is not None and node["url"].startswith("https://"):
            return self._call_mtls(node, method, path, body, timeout)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(node["url"] + path, data=data, method=method)
        req.add_header("X-AgentFleet-Token", self._dispatch.raw)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode())
            except Exception:
                detail = {"error": str(e)}
            raise NodeUnreachable(f"node {node['node_id']} answered {e.code}: "
                                  f"{detail.get('error', e.reason)}")
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            raise NodeUnreachable(f"node {node['node_id']} unreachable: {e}")

    def heartbeat_node(self, node_id: str) -> bool:
        node = self.nodes[node_id]
        try:
            hb = self._call(node, "POST", "/heartbeat", {}, timeout=2.0)
        except NodeUnreachable:
            return False
        with self._lock:
            node["last_seen"] = time.time()
            node["tasks_completed"] = hb.get("tasks_completed", node["tasks_completed"])
            node["tasks_failed"] = hb.get("tasks_failed", node["tasks_failed"])
            node["alive"] = True
        return True

    # ---- placement ----
    def _pick_node(self, exclude: str | None = None) -> dict | None:
        alive = [n for n in self.nodes.values()
                 if n["alive"] and n["node_id"] != exclude]
        if not alive:
            return None
        return sorted(alive, key=lambda n: (len(n["actors"]), n["node_id"]))[0]

    def place_actor(self, actor_id: str, state: dict | None = None) -> dict:
        state = dict(state if state is not None
                     else self.actor_state.get(actor_id, {}))
        h = self.snapshots.put(actor_id, state)
        with self._lock:
            self.checkpoints[actor_id] = h
            self.actor_state[actor_id] = state
        # v7: placement retries across nodes. The v7 scale
        # benchmark kills 3 nodes at once; a node can be dead but
        # not yet marked dead (its loss timeout has not run), and
        # the first version of this method aimed a placement at
        # exactly such a node and let the transport error escape,
        # stranding the re-placement. Now a failed call marks the
        # target dead and placement tries the next node, bounded
        # by the node count. The newly dead node's own actors are
        # re-placed by the caller's drain pass (tick / run_task).
        out = None
        node = None
        last_err: NodeUnreachable | None = None
        for _attempt in range(max(1, len(self.nodes))):
            node = self._pick_node(exclude=self.placements.get(actor_id))
            if node is None:
                if last_err is not None:
                    # every candidate failed at the transport: the
                    # named failure is the evidence (a node answering
                    # 500 must stay visible as a 500, v6 contract)
                    raise last_err
                raise RuntimeError("no alive node available for placement")
            if self.control_plane is not None:
                # v6: the placement commits through the replicated
                # control plane BEFORE the actor lands on the node. A
                # placement the replica set will not commit does not
                # proceed: fail closed, never silently unrecorded.
                out_cp = self._control_write("placement",
                                             f"placement:{actor_id}",
                                             node["node_id"])
                if not out_cp.get("committed"):
                    raise RuntimeError(
                        f"placement of {actor_id} was not committed by the "
                        f"control plane: {out_cp}")
            try:
                out = self._call(node, "POST", "/actors",
                                 {"actor_id": actor_id, "state": state})
                break
            except NodeUnreachable as e:
                last_err = e
                self._mark_dead(node["node_id"],
                                "placement call failed: node unreachable")
                out = None
        if out is None or node is None:
            if last_err is not None:
                raise last_err
            raise RuntimeError("no alive node available for placement")
        with self._lock:
            old = self.placements.get(actor_id)
            if old and old in self.nodes:
                self.nodes[old]["actors"].discard(actor_id)
            self.placements[actor_id] = node["node_id"]
            node["actors"].add(actor_id)
        self._trace("PLACEMENT", actor=actor_id, node=node["node_id"],
                    checkpoint=h[:12])
        return {"actor_id": actor_id, "node": node["node_id"], "checkpoint": h,
                "node_checkpoint": out.get("checkpoint")}

    # ---- task execution across nodes ----
    def run_task(self, actor_id: str, task: str, payload: dict | None = None,
                 agent: str | None = None) -> dict:
        if self.halted:
            raise RuntimeError("cluster is halted: no new tasks are accepted")
        agent = agent or actor_id
        if actor_id not in self.placements:
            self.place_actor(actor_id)
        node_id = self.placements[actor_id]
        node = self.nodes[node_id]
        try:
            out = self._call(node, "POST", "/tasks",
                             {"actor_id": actor_id, "task": task,
                              "payload": payload or {}})
        except NodeUnreachable:
            # the node died under us: detect, re-place, retry once.
            # The retry is the in-flight loss of the kill, counted.
            # v7: the drain pass re-places every dead node's actors,
            # not only this node's, because a multi-kill can have
            # marked several nodes dead by now.
            self.inflight_retries += 1
            self._mark_dead(node_id, "task call failed: node unreachable")
            self._drain_dead_nodes()
            if actor_id not in self.placements:
                raise
            node = self.nodes[self.placements[actor_id]]
            out = self._call(node, "POST", "/tasks",
                             {"actor_id": actor_id, "task": task,
                              "payload": payload or {}})
        with self._lock:
            if out["status"] == "ok":
                state = out.get("state", {})
                self.checkpoints[actor_id] = self.snapshots.put(actor_id, state)
                self.actor_state[actor_id] = state
                self.tasks_completed += 1
                node["tasks_completed"] += 1
                self.reputation.record(agent, "accepted", "general")
            else:
                self.tasks_failed += 1
                node["tasks_failed"] += 1
                self.reputation.record(agent, "raised", "general")
        self._trace("TASK", actor=actor_id, node=node["node_id"], task=task,
                    status=out["status"])
        return out

    def run_goal(self, goal: str, specs: list[dict]) -> dict:
        """Run a goal's tasks across the cluster. Dispatch order is
        reputation ordered (proven actors first); tasks are otherwise
        independent at this level (dependency DAGs stay in the v2
        orchestrator, which runs inside one fleet)."""
        ordered = sorted(
            specs, key=lambda s: -self.reputation.score(s.get("agent")
                                                        or s["actor_id"]))
        results = {}
        for spec in ordered:
            results[spec["actor_id"]] = self.run_task(
                spec["actor_id"], spec.get("task", "echo"),
                spec.get("payload", {}), agent=spec.get("agent"))
        accepted = [a for a, r in results.items() if r["status"] == "ok"]
        self._trace("GOAL", goal=goal, accepted=len(accepted), total=len(specs))
        return {"goal": goal, "all_accepted": len(accepted) == len(specs),
                "accepted": accepted, "results": results}

    # ---- node loss and re-placement ----
    def _mark_dead(self, node_id: str, reason: str) -> None:
        with self._lock:
            node = self.nodes[node_id]
            if not node["alive"]:
                return
            node["alive"] = False
        self._trace("NODE_LOST", node=node_id, reason=reason)

    def _replace_node_actors(self, dead_node_id: str) -> dict:
        """Re-place every actor the dead node hosted, from the
        coordinator's checkpoint of record. Returns the count and the
        measured checkpointed state loss (actors whose restored state
        differs from the checkpoint of record; zero by construction,
        measured anyway)."""
        with self._lock:
            actors = sorted(self.nodes[dead_node_id]["actors"])
        replaced, loss = 0, 0
        for actor_id in actors:
            state = self.actor_state.get(actor_id, {})
            # v7: the verification call gets the same multi-kill
            # treatment as placement: if the surviving node dies
            # between placement and verification, place again
            # elsewhere (bounded), instead of letting the transport
            # error strand the whole re-placement pass.
            held_state = None
            placed_node = None
            for _attempt in range(max(1, len(self.nodes))):
                try:
                    out = self.place_actor(actor_id, state)
                    held = self._call(self.nodes[out["node"]], "GET",
                                      f"/actors/{actor_id}")
                    held_state = held.get("state")
                    placed_node = out["node"]
                    break
                except NodeUnreachable:
                    continue
            # the non-trivial check: the state the surviving node
            # reports holding, across the process boundary, against
            # the checkpoint of record. A mismatch (or an actor that
            # could not be placed anywhere) is real checkpointed
            # state loss, counted, never asserted away.
            state_lost = held_state != state
            if state_lost:
                loss += 1
                self.replacement_state_loss += 1
            with self._lock:
                self.nodes[dead_node_id]["actors"].discard(actor_id)
            if placed_node is not None:
                replaced += 1
                self.replacements += 1
            self._trace("REPLACEMENT", actor=actor_id, from_node=dead_node_id,
                        to_node=placed_node, state_loss=state_lost)
        return {"replaced": replaced, "state_loss": loss}

    def _drain_dead_nodes(self) -> dict:
        """Re-place the actors of every dead node that still hosts
        any (v7). Placement and re-placement can mark further nodes
        dead as a side effect during a multi-kill; this pass, run
        at the end of tick and of the run_task loss path, makes
        sure no dead node is left holding actors unplaced."""
        totals = {"replaced": 0, "state_loss": 0}
        for node_id in list(self.nodes):
            node = self.nodes[node_id]
            if not node["alive"] and node["actors"]:
                out = self._replace_node_actors(node_id)
                totals["replaced"] += out["replaced"]
                totals["state_loss"] += out["state_loss"]
        return totals

    def tick(self, now: float | None = None) -> dict:
        """One coordinator control pass: heartbeat every node, mark
        losses, re-place their actors. Detection time for a loss is
        bounded by heartbeat_interval plus loss_timeout."""
        now = time.time() if now is None else now
        actions: dict = {"lost": [], "replaced": 0, "state_loss": 0}
        for node_id in list(self.nodes):
            node = self.nodes[node_id]
            if not node["alive"]:
                continue
            if self.heartbeat_node(node_id):
                continue
            if now - node["last_seen"] > self.loss_timeout:
                self._mark_dead(node_id, "heartbeat missed past loss timeout")
                actions["lost"].append(node_id)
        # v7: one drain pass at the end re-places the actors of
        # every node marked dead in this pass, including any that
        # placement itself marked dead along the way (multi-kill).
        # The "lost" list keeps its v5 meaning (deaths this tick's
        # heartbeat pass detected); a death detected by a task or
        # placement call is visible in the node's alive flag, which
        # is what the v7 scale benchmark polls for detection.
        out = self._drain_dead_nodes()
        actions["replaced"] += out["replaced"]
        actions["state_loss"] += out["state_loss"]
        return actions

    # ---- halt and status ----
    def halt(self, reason: str, by: str) -> dict:
        for node in list(self.nodes.values()):
            if node["alive"]:
                try:
                    self._call(node, "POST", "/drain", {})
                except NodeUnreachable:
                    pass
        self.halted = True
        self.halts += 1
        self._trace("HALT_ALL", reason=reason, by=by)
        control = None
        if self.control_plane is not None:
            # a halt is never blocked by the control plane: the
            # fleet stops first, the record follows, and a failed
            # record is reported in the result, not hidden.
            try:
                control = self._control_write(
                    "halt", "halt", {"reason": reason, "by": by})
            except Exception as e:
                control = {"committed": False, "error": str(e)}
        return {"halted": True, "reason": reason, "by": by, "control": control,
                "trace_valid": self.traces.verify_chain()}

    def status(self) -> dict:
        with self._lock:
            nodes = [{"node_id": n["node_id"], "url": n["url"], "alive": n["alive"],
                      "actors": len(n["actors"]),
                      "actor_ids": sorted(n["actors"]),
                      "tasks_completed": n["tasks_completed"],
                      "tasks_failed": n["tasks_failed"]}
                     for n in sorted(self.nodes.values(),
                                     key=lambda n: n["node_id"])]
            return {"nodes": nodes,
                    "actors_per_node": {n["node_id"]: len(n["actors"])
                                        for n in self.nodes.values()},
                    "actors": len(self.placements),
                    "tasks_completed": self.tasks_completed,
                    "tasks_failed": self.tasks_failed,
                    "inflight_retries": self.inflight_retries,
                    "replacements": self.replacements,
                    "replacement_state_loss": self.replacement_state_loss,
                    "halts": self.halts, "halted": self.halted,
                    "control_writes": self.control_writes,
                    "control_failures": self.control_failures,
                    "control_plane": self.control_plane is not None,
                    "chain_valid": self.traces.verify_chain()}

    def close(self) -> None:
        self.traces.close()

# ---- cluster API (HTTP front over the coordinator) ----
def _cluster_route(method: str, path: str) -> str | None:
    parts = [p for p in path.split("/") if p]
    if method == "GET" and parts == ["health"]:
        return "health"
    if method == "GET" and parts == ["cluster"]:
        return "cluster"
    if method == "POST" and parts == ["goals"]:
        return "goals"
    if method == "POST" and parts == ["halt"]:
        return "halt"
    return None

_CLUSTER_SCOPES = {"cluster": "read", "goals": "run", "halt": "halt"}

def make_cluster_handler(coordinator: Coordinator):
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
            route = _cluster_route(method, self.path)
            if route is None:
                self._send(404, {"error": f"no such route: {method} {self.path}"})
                return
            if route == "health":
                st = coordinator.status()
                self._send(200, {"status": "ok", "halted": st["halted"],
                                 "nodes_alive": sum(1 for n in st["nodes"]
                                                    if n["alive"]),
                                 "nodes": len(st["nodes"]),
                                 "tasks_completed": st["tasks_completed"]})
                return
            raw = self._token()
            if not raw:
                self._send(401, {"error": "no token presented: unauthenticated"})
                return
            try:
                payload = coordinator.authenticate(raw, _CLUSTER_SCOPES[route])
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
                if route == "cluster":
                    self._send(200, {**coordinator.status(), **who})
                elif route == "goals":
                    out = coordinator.run_goal(body.get("goal", ""),
                                               body.get("tasks", []))
                    self._send(200, {"goal": out["goal"],
                                     "all_accepted": out["all_accepted"],
                                     "accepted": out["accepted"],
                                     "results": {a: {"status": r["status"],
                                                     "output": r.get("output"),
                                                     "node": r.get("node")}
                                                 for a, r in out["results"].items()},
                                     **who})
                elif route == "halt":
                    out = coordinator.halt(body.get("reason", ""), payload["wid"])
                    self._send(200, {**out, **who})
            except RuntimeError as e:
                self._send(409, {"error": str(e), **who})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}", **who})

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return Handler

class ClusterServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, coordinator: Coordinator, host: str = "127.0.0.1",
                 port: int = 0):
        self.coordinator = coordinator
        super().__init__((host, port), make_cluster_handler(coordinator))

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

# ---- cluster harness: node processes plus the coordinator server ----
class Cluster:
    """Boots a real cluster on this machine: N node processes (each
    its own store directory), one coordinator (its own store with the
    shared trace), and the cluster API server. Used by cluster.py,
    demo5.py, the chaos benchmark, and the tests, so every caller
    exercises the same boot path."""
    def __init__(self, root: str, n_nodes: int = 3,
                 secret: bytes = b"agentfleet-cluster-dev-secret-0123456789",
                 heartbeat_interval: float = 0.5, loss_timeout: float = 1.5,
                 spire: dict | None = None):
        self.root = root
        self.n_nodes = n_nodes
        self.secret = secret
        self.heartbeat_interval = heartbeat_interval
        self.loss_timeout = loss_timeout
        # v7: spire = {"agent_socket": ..., "agent_bin": ...,
        # "out_dir": ...} turns on mTLS: the SVID set is fetched
        # from the running SPIRE agent at start, the coordinator
        # presents the coordinator SVID, and each node process is
        # launched with its own SVID and the coordinator's SPIFFE
        # ID as its only accepted peer. None: v5 shared-secret mode.
        self.spire = spire
        self.svid_records: list[dict] = []
        self._node_materials: dict[str, _mtls.SvidMaterial] = {}
        self._coordinator_material: _mtls.SvidMaterial | None = None
        self.procs: dict[str, subprocess.Popen] = {}
        self.coordinator: Coordinator | None = None
        self.server: ClusterServer | None = None
        self.operator_token: Token | None = None

    def _prepare_mtls(self) -> None:
        from .spiffe import fetch_svid_set, pick_svid
        expect = [_mtls.coordinator_spiffe_id()] + [
            _mtls.node_spiffe_id(f"node-{i}")
            for i in range(1, self.n_nodes + 1)]
        out_dir = self.spire.get("out_dir") or os.path.join(self.root, "svids")
        self.svid_records = fetch_svid_set(
            self.spire["agent_socket"], self.spire["agent_bin"],
            out_dir=out_dir, expect_ids=expect, timeout_s=45.0)
        self._coordinator_material = _mtls.SvidMaterial.from_record(
            pick_svid(self.svid_records, _mtls.coordinator_spiffe_id()))
        for i in range(1, self.n_nodes + 1):
            node_id = f"node-{i}"
            self._node_materials[node_id] = _mtls.SvidMaterial.from_record(
                pick_svid(self.svid_records, _mtls.node_spiffe_id(node_id)))

    def _node_env(self) -> dict:
        env = dict(os.environ)
        env["AGENTFLEET_SECRET"] = self.secret.decode()
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env["PYTHONPATH"] = repo + os.pathsep + env.get("PYTHONPATH", "")
        return env

    def start(self, subject: str = "operator") -> dict:
        os.makedirs(self.root, exist_ok=True)
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if self.spire is not None:
            self._prepare_mtls()
            self.coordinator = Coordinator(
                self.secret, os.path.join(self.root, "coordinator"),
                heartbeat_interval=self.heartbeat_interval,
                loss_timeout=self.loss_timeout,
                tls_material=self._coordinator_material)
        for i in range(1, self.n_nodes + 1):
            node_id = f"node-{i}"
            store = os.path.join(self.root, node_id)
            os.makedirs(store, exist_ok=True)
            port = _free_port()
            cmd = [sys.executable, "-m", "agentfleet.node",
                   "--node-id", node_id, "--host", "127.0.0.1",
                   "--port", str(port), "--store-dir", store]
            if node_id in self._node_materials:
                m = self._node_materials[node_id]
                cmd += ["--svid-cert", m.cert_path, "--svid-key", m.key_path,
                        "--svid-bundle", m.bundle_path,
                        "--peer-ids", _mtls.coordinator_spiffe_id()]
            proc = subprocess.Popen(
                cmd,
                cwd=repo, env=self._node_env(),
                stdout=open(os.path.join(store, "node.log"), "w"),
                stderr=subprocess.STDOUT)
            self.procs[node_id] = proc
            ready_path = os.path.join(store, "ready.json")
            deadline = time.time() + 30
            ready = None
            while ready is None:
                if proc.poll() is not None:
                    raise RuntimeError(f"node {node_id} exited during boot "
                                       f"with code {proc.returncode}")
                if time.time() > deadline:
                    raise RuntimeError(f"node {node_id} did not become ready")
                if os.path.exists(ready_path):
                    try:
                        with open(ready_path) as f:
                            ready = json.load(f)
                    except (json.JSONDecodeError, OSError):
                        ready = None  # caught mid-write: wait for the next pass
                if ready is None:
                    time.sleep(0.05)
            if self.coordinator is None:
                self.coordinator = Coordinator(
                    self.secret, os.path.join(self.root, "coordinator"),
                    heartbeat_interval=self.heartbeat_interval,
                    loss_timeout=self.loss_timeout,
                    tls_material=self._coordinator_material)
            self.coordinator.register_node(node_id, ready["url"])
        self.server = ClusterServer(self.coordinator)
        t = threading.Thread(target=self.server.serve_forever, daemon=True)
        t.start()
        self.operator_token = self.coordinator.issue_operator_token(subject)
        info = {"url": self.server.url, "operator_token": self.operator_token.raw,
                "transport": "mtls" if self.spire is not None else "shared-secret",
                "nodes": {nid: self.coordinator.nodes[nid]["url"]
                          for nid in self.procs}}
        with open(os.path.join(self.root, "coordinator.json"), "w") as f:
            json.dump(info, f, indent=1)
        return info

    def kill_node(self, node_id: str, sig: int = 9) -> None:
        self.procs[node_id].send_signal(sig)

    def node_pid(self, node_id: str) -> int:
        return self.procs[node_id].pid

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        for nid, proc in self.procs.items():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        self.procs = {}
        if self.coordinator is not None:
            self.coordinator.close()
            self.coordinator = None
