"""v4: Disk persistence. The fleet survives its own process.

v1 to v3 kept snapshots and traces in memory: honest for a reference
model, useless for a service. v4 puts both on disk with the same
integrity rules the in-memory versions enforced:

- DiskSnapshotStore: content-addressed snapshot files. The file name
  is the same hash the in-memory store computes (sha256 over actor id
  plus the canonical state bytes), so a hash means the same thing in
  both stores. Writes are atomic: the bytes land in a temp file in
  the same directory and are moved into place with os.replace, so a
  crash mid-write leaves either the old snapshot or the new one,
  never a torn file. Loads recompute the hash from the actor id and
  the file bytes; a corrupted or truncated file fails the check and
  is rejected with IntegrityError, never silently loaded.
- SQLiteTraceStore: the hash-chained trace in a stdlib sqlite3
  database. The chain algorithm is byte-identical to the in-memory
  TraceStore (same body keys, same hash input), so records from
  either store replay through agentfleet.replay unchanged.
  Append-only is enforced by the database itself: BEFORE UPDATE and
  BEFORE DELETE triggers RAISE(ABORT), so even a caller with the file
  cannot rewrite history through SQL. On open, the store reads the
  last hash and continues the chain from it, so the chain is
  maintained across restarts, and verify_chain() re-walks the whole
  history on demand.
- persist_fleet / restore_fleet: a manifest (one JSON file, written
  atomically) records each actor's template, status, and snapshot
  hash, plus the reputation store's snapshot. Restoring rebuilds a
  Scheduler whose actors carry the exact persisted states (each one
  loaded through the integrity check) and a ReputationStore with the
  exact persisted records. The trace is not in the manifest: it lives
  in the SQLite store beside it and is reopened, not copied.

Production mapping, unchanged in kind: the snapshot store becomes
object storage with WORM retention, and the trace store becomes an
OTel collector writing to WORM storage. SQLite with abort triggers
is the strongest append-only guarantee the stdlib offers on one
machine; it is not WORM, and it is not labelled as such.
"""
from __future__ import annotations
import hashlib, json, os, sqlite3, tempfile, threading
import time as _time

from .observability import Span
from .replay import verify_records

class IntegrityError(Exception):
    """A snapshot or trace record failed its integrity check."""

def _state_bytes(state: dict) -> bytes:
    return json.dumps(state, sort_keys=True, default=str).encode()

def _snapshot_hash(actor_id: str, raw: bytes) -> str:
    return hashlib.sha256(actor_id.encode() + raw).hexdigest()

class DiskSnapshotStore:
    """Content-addressed snapshots on disk, atomic writes, verified loads."""
    def __init__(self, directory: str):
        self.dir = directory
        os.makedirs(self.dir, exist_ok=True)
        self.hits = 0
        self.misses = 0

    def _path(self, h: str) -> str:
        return os.path.join(self.dir, f"{h}.snap")

    def put(self, actor_id: str, state: dict) -> str:
        raw = _state_bytes(state)
        h = _snapshot_hash(actor_id, raw)
        path = self._path(h)
        if not os.path.exists(path):
            fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-", suffix=".snap")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
        return h

    def get(self, actor_id: str, h: str) -> dict:
        path = self._path(h)
        if not os.path.exists(path):
            self.misses += 1
            raise IntegrityError(f"snapshot {h[:12]} for actor {actor_id} is missing")
        with open(path, "rb") as f:
            raw = f.read()
        if _snapshot_hash(actor_id, raw) != h:
            self.misses += 1
            raise IntegrityError(f"snapshot {h[:12]} for actor {actor_id} failed its integrity check")
        self.hits += 1
        return json.loads(raw)

    def size_bytes(self) -> int:
        return sum(os.path.getsize(os.path.join(self.dir, n))
                   for n in os.listdir(self.dir) if n.endswith(".snap"))

    def count(self) -> int:
        return sum(1 for n in os.listdir(self.dir) if n.endswith(".snap"))

_TRACE_BODY_KEYS = ("trace", "span", "parent", "agent", "event", "attrs", "ts", "prev")

class SQLiteTraceStore:
    """Hash-chained append-only trace in SQLite. Same chain math as
    the in-memory TraceStore; UPDATE and DELETE are blocked by
    triggers inside the database file itself."""
    def __init__(self, path: str):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        # The HTTP service appends from handler threads: one connection,
        # cross-thread use allowed, every operation serialised by a lock
        # so the hash chain can never interleave.
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS records (
                idx INTEGER PRIMARY KEY AUTOINCREMENT,
                hash TEXT NOT NULL,
                trace TEXT, span TEXT, parent TEXT, agent TEXT,
                event TEXT, attrs TEXT, ts REAL, prev TEXT
            );
            CREATE TRIGGER IF NOT EXISTS no_update
            BEFORE UPDATE ON records
            BEGIN SELECT RAISE(ABORT, 'trace records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS no_delete
            BEFORE DELETE ON records
            BEGIN SELECT RAISE(ABORT, 'trace records are append-only'); END;
            """)
        self._db.commit()
        row = self._db.execute(
            "SELECT hash FROM records ORDER BY idx DESC LIMIT 1").fetchone()
        self._head = row[0] if row else "GENESIS"

    def append(self, span: Span) -> str:
        with self._lock:
            body = {"trace": span.trace_id, "span": span.span_id,
                    "parent": span.parent_span_id, "agent": span.agent,
                    "event": span.event, "attrs": span.attrs, "ts": span.ts,
                    "prev": self._head}
            h = hashlib.sha256(
                (self._head + json.dumps(body, sort_keys=True, default=str)).encode()
            ).hexdigest()
            self._db.execute(
                "INSERT INTO records (hash, trace, span, parent, agent, event, attrs, ts, prev)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (h, body["trace"], body["span"], body["parent"], body["agent"],
                 body["event"], json.dumps(body["attrs"], sort_keys=True, default=str),
                 body["ts"], body["prev"]))
            self._db.commit()
            self._head = h
            return h

    def records(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT hash, trace, span, parent, agent, event, attrs, ts, prev"
                " FROM records ORDER BY idx").fetchall()
        return [{"hash": h, "trace": tr, "span": sp, "parent": pa,
                 "agent": ag, "event": ev, "attrs": json.loads(at),
                 "ts": ts, "prev": pv}
                for h, tr, sp, pa, ag, ev, at, ts, pv in rows]

    def verify_chain(self) -> bool:
        return verify_records(self.records()) is None

    def __len__(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM records").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()

# ---- whole-fleet persistence: actors + reputation, beside the trace ----
def persist_fleet(store_dir: str, scheduler, reputation=None) -> dict:
    """Write every actor's current state to the disk snapshot store
    and a manifest naming templates, statuses, and snapshot hashes,
    plus the reputation snapshot. Returns the manifest."""
    snaps = DiskSnapshotStore(os.path.join(store_dir, "snapshots"))
    actors = {}
    for aid, a in scheduler.actors.items():
        actors[aid] = {"template": a.template, "status": a.status.value,
                       "snapshot": snaps.put(aid, a.state), "steps": a.steps}
    manifest = {"version": 4, "saved_at": _time.time(), "actors": actors,
                "reputation": reputation.snapshot() if reputation is not None else {}}
    os.makedirs(store_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=store_dir, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(manifest, f, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, os.path.join(store_dir, "manifest.json"))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return manifest

def restore_fleet(store_dir: str, max_workers: int = 8):
    """Rebuild (scheduler, reputation_store) from the manifest and the
    disk snapshot store. Every actor state passes the snapshot
    integrity check on the way in; a corrupted snapshot raises."""
    from .scheduler import Scheduler, ActorState
    from .reputation import ReputationStore, AgentReputation
    with open(os.path.join(store_dir, "manifest.json")) as f:
        manifest = json.load(f)
    snaps = DiskSnapshotStore(os.path.join(store_dir, "snapshots"))
    scheduler = Scheduler(max_workers=max_workers)
    for aid, info in manifest["actors"].items():
        state = snaps.get(aid, info["snapshot"])
        a = scheduler.create_actor(aid, template=info["template"], state=state)
        a.steps = info.get("steps", 0)
        if info["status"] == ActorState.DEAD.value:
            scheduler.kill(aid)
    rep = ReputationStore()
    for agent, data in manifest.get("reputation", {}).items():
        rep._records[agent] = AgentReputation.from_dict(data)
    return scheduler, rep
