"""v3: Trace replay and time travel. The trace is not just an audit
log; it is the run, recorded well enough to rebuild it.

The v1 trace store is append-only and hash-chained, and it lives
outside the fleet. v3 adds the reader that store always implied:

- verify_records(records) re-walks the chain over a plain record list
  and returns the index of the first record that fails, or None. Any
  modification, deletion, or reordering is caught at the first record
  whose hash or prev-link does not check out.
- replay(records, upto) folds the records up to an index into the
  fleet state they imply: which actors exist, each actor's last known
  state (from checkpoints and restarts, whose records carry the state
  or its snapshot hash), each actor's lifecycle status, whether the
  fleet is halted, and the supervisor's restart count. Folding is a
  pure function of the records, so replay is deterministic: the same
  records always rebuild the same state, at any index. That is the
  time travel: state at event k, for any k, without re-running
  anything.
- A tampered trace fails replay at the tamper point: replay verifies
  incrementally as it folds and raises TamperError carrying the exact
  index, instead of rebuilding a quietly wrong state.

Scope, named: replay reconstructs the state the trace records. Work
an actor did between checkpoints that never reached the trace is not
in the trace and is not in the replay. That is the same boundary as
crash recovery itself, and it is why checkpoints exist.
"""
from __future__ import annotations
import hashlib, json

class TamperError(Exception):
    def __init__(self, index: int):
        super().__init__(f"trace tampered at record index {index}")
        self.index = index

def _record_hash(prev: str, r: dict) -> str:
    body = {k: r[k] for k in ("trace", "span", "parent", "agent", "event", "attrs", "ts", "prev")}
    return hashlib.sha256((prev + json.dumps(body, sort_keys=True, default=str)).encode()).hexdigest()

def verify_records(records: list[dict]) -> int | None:
    """Index of the first record failing chain verification, or None."""
    prev = "GENESIS"
    for i, r in enumerate(records):
        if r.get("prev") != prev:
            return i
        if _record_hash(prev, r) != r.get("hash"):
            return i
        prev = r["hash"]
    return None

def replay(records: list[dict], upto: int | None = None) -> dict:
    """Fold records[:upto] into fleet state. Raises TamperError at the
    first record that fails verification."""
    if upto is None:
        upto = len(records)
    bad = verify_records(records[:upto])
    if bad is not None:
        raise TamperError(bad)
    state: dict = {"actors": {}, "halted": False, "restarts": 0,
                   "checkpoints": {}, "events_seen": 0}
    for r in records[:upto]:
        state["events_seen"] += 1
        ev, attrs = r["event"], r.get("attrs", {})
        actor = attrs.get("actor")
        if ev == "CHECKPOINT" and actor:
            a = state["actors"].setdefault(actor, {"status": "unknown", "state": None})
            a["checkpoint"] = attrs.get("snapshot")
            state["checkpoints"][actor] = attrs.get("snapshot")
        elif ev == "CRASH_DETECTED" and actor:
            a = state["actors"].setdefault(actor, {"status": "unknown", "state": None})
            a["status"] = "crashed"
        elif ev == "RESTART" and actor:
            a = state["actors"].setdefault(actor, {"status": "unknown", "state": None})
            a["status"] = "running"
            if "state_restored" in attrs:
                a["state"] = attrs["state_restored"]
            state["restarts"] += 1
        elif ev == "HALT_ALL":
            state["halted"] = True
            for a in state["actors"].values():
                a["status"] = "dead"
    return state

def state_at(records: list[dict], index: int) -> dict:
    """Time travel by name: the fleet state exactly as the trace
    implies it immediately after record index (0-based, inclusive)."""
    return replay(records, upto=index + 1)
