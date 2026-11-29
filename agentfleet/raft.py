"""v6: Raft-style replicated control plane.

v5's coordinator was a single point of control by design, and the
SPEC mapping said so. v6 replicates the control plane: placements,
halts, and key rotations are control entries, and a control entry
takes effect only when a Raft-style consensus group has committed
it. The group is three replica processes; each replica is this
module's RaftNode behind a small HTTP front, exactly the way a v5
worker node is a NodeService behind its API.

The Raft core here is transport-agnostic and clock-injected, so the
test suite drives it deterministically in-process (virtual time,
message pump, partitions), while the replica processes run the same
core with real time and HTTP message passing. The core implements
the parts of Raft the control plane needs:

- Leader election with terms. A follower whose election timeout
  elapses becomes a candidate, increments its term, votes for
  itself, and needs a majority of votes to lead. A candidate whose
  log is behind does not get votes from up-to-date replicas.
- Log replication. The leader appends entries locally and
  broadcasts AppendEntries; a follower accepts entries only when
  the leader's previous index and term match its own log, truncates
  on conflict, and records the leader's commit index.
- Majority commit. The leader advances its commit index only to an
  index a majority of replicas hold. Committed entries are applied
  to the replica state machine (a key-value map of control state)
  in log order, on every replica.

The durability split is stated exactly, because it is the whole
point: an entry that reached majority commit survives the leader's
death; an entry that never reached a majority may be lost, and no
replica ever reports it as committed. Both halves are tested, and
the second half is tested by partitioning a leader away from its
majority and watching its write stay uncommitted.

Clients write to any replica. A follower answers a write with the
leader's address (a redirect the client follows); only the leader
appends. Reads of committed state are served by any replica from
its applied state.

Honest scope: three replica processes on one machine over
localhost. This is a replicated control plane in shape and in
safety properties; it is not a multi-host consensus deployment,
and a shared disk or a shared host failure takes all three
replicas with it. Production form is the same protocol across
hosts (etcd, Consul, or a Raft library under a hardened service),
with the control entries and the client contract unchanged.
"""
from __future__ import annotations
import argparse, json, os, random, socket, subprocess, sys, threading, time
import urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FOLLOWER, CANDIDATE, LEADER = "follower", "candidate", "leader"

class RaftNode:
    """One consensus replica. `send(peer_id, msg)` is supplied by the
    harness (in-process pump or HTTP). `now` is injected on every
    call so tests control time exactly."""
    def __init__(self, node_id: str, peers: list[str], send,
                 seed: int = 0, election_min: float = 0.30,
                 election_max: float = 0.60, heartbeat_interval: float = 0.10):
        self.node_id = node_id
        self.peers = list(peers)                # every other replica id
        self.send = send
        self._rng = random.Random(seed)
        self.election_min = election_min
        self.election_max = election_max
        self.heartbeat_interval = heartbeat_interval
        self.role = FOLLOWER
        self.term = 0
        self.voted_for: str | None = None
        self.leader_id: str | None = None
        self.log: list[dict] = []               # {"term": int, "entry": dict}
        self.commit_index = -1
        self.last_applied = -1
        self.kv: dict[str, object] = {}
        self.applied_entries: list[dict] = []
        self.votes: set[str] = set()
        self.next_index: dict[str, int] = {}
        self.match_index: dict[str, int] = {}
        self.dead = False
        self._reset_deadline(0.0)
        self.last_heartbeat_sent = 0.0

    # ---- helpers ----
    @property
    def cluster_size(self) -> int:
        return len(self.peers) + 1

    @property
    def majority(self) -> int:
        return self.cluster_size // 2 + 1

    def _reset_deadline(self, now: float) -> None:
        self.election_deadline = now + self._rng.uniform(self.election_min,
                                                         self.election_max)

    def _last_log_index(self) -> int:
        return len(self.log) - 1

    def _last_log_term(self) -> int:
        return self.log[-1]["term"] if self.log else 0

    def _step_down(self, term: int, now: float) -> None:
        if term > self.term:
            self.term = term
            self.voted_for = None
        self.role = FOLLOWER
        self._reset_deadline(now)

    # ---- ticking ----
    def tick(self, now: float) -> None:
        if self.dead:
            return
        if self.role == LEADER:
            if now - self.last_heartbeat_sent >= self.heartbeat_interval:
                self.last_heartbeat_sent = now
                for p in self.peers:
                    self._send_append(p)
        elif now >= self.election_deadline:
            self._start_election(now)

    def _start_election(self, now: float) -> None:
        self.term += 1
        self.role = CANDIDATE
        self.voted_for = self.node_id
        self.votes = {self.node_id}
        self.leader_id = None
        self._reset_deadline(now)
        msg = {"type": "request_vote", "from": self.node_id, "term": self.term,
               "last_index": self._last_log_index(),
               "last_term": self._last_log_term()}
        for p in self.peers:
            self.send(p, dict(msg))
        if len(self.votes) >= self.majority:    # single-node cluster
            self._become_leader(now)

    def _become_leader(self, now: float) -> None:
        self.role = LEADER
        self.leader_id = self.node_id
        self.next_index = {p: len(self.log) for p in self.peers}
        self.match_index = {p: -1 for p in self.peers}
        self.last_heartbeat_sent = now
        for p in self.peers:
            self._send_append(p)

    # ---- voting ----
    def on_request_vote(self, msg: dict, now: float) -> None:
        if msg["term"] < self.term:
            self.send(msg["from"], {"type": "vote_reply", "from": self.node_id,
                                    "term": self.term, "granted": False})
            return
        if msg["term"] > self.term:
            self._step_down(msg["term"], now)
        up_to_date = (msg["last_term"] > self._last_log_term() or
                      (msg["last_term"] == self._last_log_term() and
                       msg["last_index"] >= self._last_log_index()))
        granted = up_to_date and self.voted_for in (None, msg["from"])
        if granted:
            self.voted_for = msg["from"]
            self._reset_deadline(now)
        self.send(msg["from"], {"type": "vote_reply", "from": self.node_id,
                                "term": self.term, "granted": granted})

    def on_vote_reply(self, msg: dict, now: float) -> None:
        if msg["term"] > self.term:
            self._step_down(msg["term"], now)
            return
        if self.role != CANDIDATE or msg["term"] != self.term:
            return
        if msg["granted"]:
            self.votes.add(msg["from"])
            if len(self.votes) >= self.majority:
                self._become_leader(now)

    # ---- replication ----
    def append_entry(self, entry: dict) -> int:
        """Leader only. Returns the log index the entry will occupy
        if it commits. The entry is NOT committed until a majority
        holds it; callers learn the outcome from commit_index."""
        if self.role != LEADER:
            raise RuntimeError(f"{self.node_id} is not the leader")
        self.log.append({"term": self.term, "entry": entry})
        for p in self.peers:
            self._send_append(p)
        self._try_commit()
        return len(self.log) - 1

    def _send_append(self, peer: str) -> None:
        nxt = self.next_index.get(peer, len(self.log))
        prev_index = nxt - 1
        prev_term = self.log[prev_index]["term"] if prev_index >= 0 else 0
        entries = [{"term": e["term"], "entry": e["entry"]}
                   for e in self.log[nxt:]]
        self.send(peer, {"type": "append", "from": self.node_id,
                         "term": self.term, "prev_index": prev_index,
                         "prev_term": prev_term, "entries": entries,
                         "leader_commit": self.commit_index})

    def on_append(self, msg: dict, now: float) -> None:
        reply = {"type": "append_reply", "from": self.node_id,
                 "term": self.term, "success": False, "match": -1}
        if msg["term"] < self.term:
            self.send(msg["from"], reply)
            return
        if msg["term"] > self.term or self.role != FOLLOWER:
            self._step_down(msg["term"], now)
        self.leader_id = msg["from"]
        self._reset_deadline(now)
        prev = msg["prev_index"]
        if prev >= 0 and (prev >= len(self.log) or
                          self.log[prev]["term"] != msg["prev_term"]):
            self.send(msg["from"], reply)
            return
        idx = prev
        for e in msg["entries"]:
            idx += 1
            if idx < len(self.log):
                if self.log[idx]["term"] != e["term"]:
                    self.log = self.log[:idx]
                    self.log.append(e)
            else:
                self.log.append(e)
        if msg["leader_commit"] > self.commit_index:
            self.commit_index = min(msg["leader_commit"], len(self.log) - 1)
            self._apply()
        reply.update({"success": True, "match": prev + len(msg["entries"]),
                      "term": self.term})
        self.send(msg["from"], reply)

    def on_append_reply(self, msg: dict, now: float) -> None:
        if msg["term"] > self.term:
            self._step_down(msg["term"], now)
            return
        if self.role != LEADER or msg["term"] != self.term:
            return
        peer = msg["from"]
        if msg["success"]:
            self.match_index[peer] = msg["match"]
            self.next_index[peer] = msg["match"] + 1
            self._try_commit()
        else:
            self.next_index[peer] = max(0, self.next_index.get(peer, 0) - 1)
            self._send_append(peer)

    def _try_commit(self) -> None:
        if self.role != LEADER:
            return
        for idx in range(len(self.log) - 1, self.commit_index, -1):
            if self.log[idx]["term"] != self.term:
                continue
            held = 1 + sum(1 for p in self.peers
                           if self.match_index.get(p, -1) >= idx)
            if held >= self.majority:
                self.commit_index = idx
                self._apply()
                for p in self.peers:
                    self._send_append(p)
                return

    def _apply(self) -> None:
        while self.last_applied < self.commit_index:
            self.last_applied += 1
            entry = self.log[self.last_applied]["entry"]
            self.applied_entries.append(entry)
            if "key" in entry:
                self.kv[entry["key"]] = entry.get("value")

    # ---- dispatch and status ----
    def handle(self, msg: dict, now: float) -> None:
        if self.dead:
            return
        handler = {"request_vote": self.on_request_vote,
                   "vote_reply": self.on_vote_reply,
                   "append": self.on_append,
                   "append_reply": self.on_append_reply}.get(msg["type"])
        if handler:
            handler(msg, now)

    def status(self) -> dict:
        return {"node": self.node_id, "role": self.role, "term": self.term,
                "leader": self.leader_id, "log_len": len(self.log),
                "commit_index": self.commit_index,
                "applied": len(self.applied_entries),
                "kv_keys": sorted(self.kv)}

    def committed_state(self) -> dict:
        return {"kv": dict(self.kv), "entries": list(self.applied_entries),
                "commit_index": self.commit_index, "term": self.term,
                "leader": self.leader_id, "role": self.role}

# ---- deterministic in-process harness (tests, prover-style checks) ----
class RaftSim:
    """Drives RaftNodes on virtual time with a synchronous message
    pump. Partitions are explicit: blocked (a, b) pairs drop traffic
    in both directions. Leadership is recorded per term so tests can
    assert the one-leader-per-term safety property over the whole
    run, not just at the end."""
    def __init__(self, n: int = 3, seed: int = 7):
        self.now = 0.0
        self.outbox: list[tuple[str, dict]] = []
        self.blocked: set[frozenset] = set()
        self.leaders_by_term: dict[int, set[str]] = {}
        self.nodes: dict[str, RaftNode] = {}
        ids = [f"r{i + 1}" for i in range(n)]
        for i, nid in enumerate(ids):
            peers = [p for p in ids if p != nid]
            node = RaftNode(nid, peers,
                            lambda peer, msg, _from=nid: self._enqueue(_from, peer, msg),
                            seed=seed + i * 131)
            self.nodes[nid] = node

    def _enqueue(self, src: str, dst: str, msg: dict) -> None:
        msg = dict(msg)
        msg["_to"] = dst
        self.outbox.append((dst, msg))

    def partition(self, a: str, b: str) -> None:
        self.blocked.add(frozenset((a, b)))

    def heal(self) -> None:
        self.blocked.clear()

    def kill(self, node_id: str) -> None:
        self.nodes[node_id].dead = True

    def pump(self) -> None:
        while self.outbox:
            batch, self.outbox = self.outbox, []
            for dst, msg in batch:
                src = msg.get("from")
                if frozenset((src, dst)) in self.blocked:
                    continue
                node = self.nodes[dst]
                if node.dead:
                    continue
                node.handle(msg, self.now)
                if node.role == LEADER:
                    self.leaders_by_term.setdefault(node.term, set()).add(node.node_id)

    def step(self, dt: float = 0.05) -> None:
        self.now += dt
        for node in self.nodes.values():
            node.tick(self.now)
            if node.role == LEADER:
                self.leaders_by_term.setdefault(node.term, set()).add(node.node_id)
        self.pump()

    def run_for(self, seconds: float, dt: float = 0.05) -> None:
        end = self.now + seconds
        while self.now < end:
            self.step(dt)

    def leader(self) -> RaftNode | None:
        for node in self.nodes.values():
            if not node.dead and node.role == LEADER:
                return node
        return None

# ---- process replicas: the same core over HTTP ----
def _http_post(url: str, path: str, body: dict, timeout: float = 2.0) -> dict:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url + path, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())

def _http_get(url: str, path: str, timeout: float = 2.0) -> dict:
    with urllib.request.urlopen(url + path, timeout=timeout) as resp:
        return json.loads(resp.read().decode())

class RaftReplica:
    """One replica process's service: a RaftNode, a tick thread on
    real time, and an HTTP front. Peer sends are HTTP posts to the
    peer's /raft/msg; a dead peer's post simply fails and is dropped,
    which is exactly the failure model the core assumes."""
    def __init__(self, node_id: str, peer_urls: dict[str, str]):
        self.node_id = node_id
        self.peer_urls = dict(peer_urls)        # includes self
        self._lock = threading.Lock()
        peers = [p for p in peer_urls if p != node_id]
        self.node = RaftNode(node_id, peers, self._send,
                             seed=abs(hash(node_id)) % 10000,
                             election_min=0.45, election_max=0.9,
                             heartbeat_interval=0.15)
        self._stop = threading.Event()

    def _send(self, peer: str, msg: dict) -> None:
        url = self.peer_urls.get(peer)
        if not url:
            return
        def go():
            try:
                _http_post(url, "/raft/msg", msg, timeout=1.0)
            except Exception:
                pass                            # a lost message is a normal event
        threading.Thread(target=go, daemon=True).start()

    def _tick_loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                self.node.tick(time.monotonic())
            time.sleep(0.03)

    def handle_msg(self, msg: dict) -> dict:
        with self._lock:
            self.node.handle(msg, time.monotonic())
        return {"ok": True}

    def write(self, entry: dict, timeout: float = 10.0) -> dict:
        with self._lock:
            if self.node.role != LEADER:
                return {"committed": False, "leader": self.node.leader_id,
                        "leader_url": self.peer_urls.get(self.node.leader_id or "")}
            idx = self.node.append_entry(entry)
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self.node.commit_index >= idx:
                    return {"committed": True, "index": idx,
                            "term": self.node.term}
                if self.node.role != LEADER:
                    return {"committed": False, "leader": self.node.leader_id,
                            "leader_url": self.peer_urls.get(self.node.leader_id or "")}
            time.sleep(0.02)
        return {"committed": False, "index": idx, "timeout": True}

    def read(self) -> dict:
        with self._lock:
            return self.node.committed_state()

    def status(self) -> dict:
        with self._lock:
            st = self.node.status()
        st["url"] = self.peer_urls.get(self.node_id)
        return st

def make_raft_handler(replica: RaftReplica):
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

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n).decode()) if n else {}

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"status": "ok", "node": replica.node_id})
            elif self.path == "/status":
                self._send(200, replica.status())
            elif self.path == "/read":
                self._send(200, replica.read())
            else:
                self._send(404, {"error": f"no such route: GET {self.path}"})

        def do_POST(self):
            try:
                body = self._body()
            except Exception:
                self._send(400, {"error": "request body is not valid JSON"})
                return
            if self.path == "/raft/msg":
                self._send(200, replica.handle_msg(body))
            elif self.path == "/write":
                out = replica.write(body.get("entry", {}))
                self._send(200 if out.get("committed") else 409, out)
            else:
                self._send(404, {"error": f"no such route: POST {self.path}"})

    return Handler

class RaftServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, replica: RaftReplica, host: str = "127.0.0.1", port: int = 0):
        self.replica = replica
        super().__init__((host, port), make_raft_handler(replica))

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

class ControlPlaneClient:
    """The coordinator's handle on the replica set. Writes go to any
    replica and follow the leader redirect; a write returns only
    when the entry is committed (or reports not committed, plainly).
    Reads come from any replica's committed state."""
    def __init__(self, replica_urls: dict[str, str]):
        self.urls = dict(replica_urls)

    def leader_url(self) -> str | None:
        for url in self.urls.values():
            try:
                st = _http_get(url, "/status", timeout=1.5)
            except Exception:
                continue
            if st.get("role") == LEADER:
                return url
            if st.get("leader"):
                for nid, u in self.urls.items():
                    try:
                        if _http_get(u, "/status", timeout=1.5).get("role") == LEADER:
                            return u
                    except Exception:
                        continue
        return None

    def write(self, entry: dict, timeout: float = 10.0) -> dict:
        last = {"committed": False, "error": "no replica answered"}
        for url in list(self.urls.values()):
            try:
                out = _http_post(url, "/write", {"entry": entry}, timeout=timeout)
                if out.get("committed"):
                    return out
                last = out
                if out.get("leader_url"):
                    out2 = _http_post(out["leader_url"], "/write",
                                      {"entry": entry}, timeout=timeout)
                    if out2.get("committed"):
                        return out2
                    last = out2
            except urllib.error.HTTPError as e:
                try:
                    last = json.loads(e.read().decode())
                except Exception:
                    last = {"committed": False, "error": str(e)}
                if last.get("leader_url"):
                    try:
                        out2 = _http_post(last["leader_url"], "/write",
                                          {"entry": entry}, timeout=timeout)
                        if out2.get("committed"):
                            return out2
                        last = out2
                    except Exception as e2:
                        last = {"committed": False, "error": str(e2)}
            except Exception as e:
                last = {"committed": False, "error": str(e)}
        return last

    def read(self) -> dict:
        for url in self.urls.values():
            try:
                return _http_get(url, "/read", timeout=2.0)
            except Exception:
                continue
        raise RuntimeError("no replica answered a read")

    def statuses(self) -> dict:
        out = {}
        for nid, url in self.urls.items():
            try:
                out[nid] = _http_get(url, "/status", timeout=1.5)
            except Exception as e:
                out[nid] = {"error": str(e)}
        return out

# ---- replica-set harness: processes, like the v5 Cluster ----
def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port

class RaftCluster:
    """Boots a 3-replica control plane as separate processes on
    localhost. Used by the control-chaos benchmark, demo6, and the
    tests, so every caller exercises the same boot path."""
    def __init__(self, root: str, n: int = 3):
        self.root = root
        self.n = n
        self.procs: dict[str, subprocess.Popen] = {}
        self.urls: dict[str, str] = {}
        self.client: ControlPlaneClient | None = None

    def start(self) -> dict:
        os.makedirs(self.root, exist_ok=True)
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ids = [f"r{i + 1}" for i in range(self.n)]
        ports = {nid: _free_port() for nid in ids}
        self.urls = {nid: f"http://127.0.0.1:{ports[nid]}" for nid in ids}
        peers_arg = ",".join(f"{nid}={self.urls[nid]}" for nid in ids)
        env = dict(os.environ)
        env["PYTHONPATH"] = repo + os.pathsep + env.get("PYTHONPATH", "")
        for nid in ids:
            store = os.path.join(self.root, nid)
            os.makedirs(store, exist_ok=True)
            proc = subprocess.Popen(
                [sys.executable, "-m", "agentfleet.raft",
                 "--id", nid, "--port", str(ports[nid]), "--peers", peers_arg,
                 "--ready-dir", store],
                cwd=repo, env=env,
                stdout=open(os.path.join(store, "replica.log"), "w"),
                stderr=subprocess.STDOUT)
            self.procs[nid] = proc
            ready = os.path.join(store, "ready.json")
            deadline = time.time() + 30
            ok = False
            while time.time() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"replica {nid} exited during boot "
                                       f"with code {proc.returncode}")
                if os.path.exists(ready):
                    try:
                        with open(ready) as f:
                            json.load(f)
                        ok = True
                        break
                    except (json.JSONDecodeError, OSError):
                        pass
                time.sleep(0.05)
            if not ok:
                raise RuntimeError(f"replica {nid} did not become ready")
        self.client = ControlPlaneClient(self.urls)
        return {"urls": dict(self.urls)}

    def wait_leader(self, timeout: float = 15.0) -> str | None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            for nid, url in self.urls.items():
                try:
                    if _http_get(url, "/status", timeout=1.0).get("role") == LEADER:
                        return nid
                except Exception:
                    continue
            time.sleep(0.1)
        return None

    def leader_id(self) -> str | None:
        for nid, url in self.urls.items():
            try:
                if _http_get(url, "/status", timeout=1.0).get("role") == LEADER:
                    return nid
            except Exception:
                continue
        return None

    def kill(self, node_id: str, sig: int = 9) -> None:
        self.procs[node_id].send_signal(sig)

    def stop(self) -> None:
        for nid, proc in self.procs.items():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        self.procs = {}

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agentfleet.raft")
    ap.add_argument("--id", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--peers", required=True,
                    help="comma-separated id=url pairs, including self")
    ap.add_argument("--ready-dir", default=None)
    args = ap.parse_args(argv)
    peer_urls = {}
    for pair in args.peers.split(","):
        nid, url = pair.split("=", 1)
        peer_urls[nid] = url
    replica = RaftReplica(args.id, peer_urls)
    server = RaftServer(replica, host=args.host, port=args.port)
    t = threading.Thread(target=replica._tick_loop, daemon=True)
    t.start()
    ready_dir = args.ready_dir or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "raft-run", args.id)
    ready_dir = os.path.abspath(ready_dir)
    os.makedirs(ready_dir, exist_ok=True)
    tmp = os.path.join(ready_dir, ".ready.tmp")
    with open(tmp, "w") as f:
        json.dump({"node": args.id, "url": server.url}, f)
    os.replace(tmp, os.path.join(ready_dir, "ready.json"))
    print(f"raft replica {args.id} listening at {server.url}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        replica._stop.set()
        server.server_close()
    return 0

if __name__ == "__main__":
    sys.exit(main())
