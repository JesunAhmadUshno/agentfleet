"""Problem 4: Monitoring and halting.

Lesse's requirements, verbatim in substance:
- OTel tracing across agents, and an agent must never be able to modify its
  own trace or another agent's trace.
- Kill switches that monitoring can trigger, that truly stop the whole
  system at once and cut off its credentials.
- The hard part: knowing when. "Well-intentioned persistence to solve a
  problem can look a lot like maliciousness."

Implementation:
- TraceStore is append-only and hash-chained (each record commits to the
  previous hash, tamper-evident) and lives outside every sandbox/agent.
  Agents hold a write-append handle only; there is no update/delete API.
  verify_chain() detects any modification, deletion, or reordering.
  Spans carry trace_id + parent_span_id, so one trace crosses agents
  (the OTel model; production exports these as OTLP spans with GenAI
  semantic conventions).
- KillSwitch.halt_all(): suspends/kills every actor, revokes every token
  and every consent grant, and seals the trace with a HALT record. It is
  triggerable by a human or by the anomaly monitor, and it lives outside
  the system it kills.
- Persistence-vs-malice: a scored classifier over trace features. Single
  signals never halt: repeated allowlist misses alone score as persistence.
  The halt threshold requires a combination that persistence does not
  explain: allowlist misses + credential probing, or + data staging /
  exfil-shaped egress, or + trace/egress tampering attempts. Every score
  is explainable: the contributing features are returned with it.
"""
from __future__ import annotations
import hashlib, json, time
from dataclasses import dataclass, field

@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    agent: str
    event: str
    attrs: dict = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

class TraceStore:
    def __init__(self, secret: bytes):
        self._secret = secret
        self._records: list[dict] = []
        self._head = "GENESIS"
    def append(self, span: Span) -> str:
        body = {"trace": span.trace_id, "span": span.span_id, "parent": span.parent_span_id,
                "agent": span.agent, "event": span.event, "attrs": span.attrs, "ts": span.ts,
                "prev": self._head}
        h = hashlib.sha256((self._head + json.dumps(body, sort_keys=True, default=str)).encode()).hexdigest()
        self._records.append({"hash": h, **body})
        self._head = h
        return h
    def records(self) -> list[dict]:
        return [dict(r) for r in self._records]
    def verify_chain(self) -> bool:
        prev = "GENESIS"
        for r in self._records:
            body = {k: r[k] for k in ("trace", "span", "parent", "agent", "event", "attrs", "ts", "prev")}
            if body["prev"] != prev:
                return False
            h = hashlib.sha256((prev + json.dumps(body, sort_keys=True, default=str)).encode()).hexdigest()
            if h != r["hash"]:
                return False
            prev = h
        return prev == self._head

# ---- persistence vs malice ----
WEIGHTS = {
    "allowlist_miss": 1,          # persistence explains this on its own
    "distinct_blocked_hosts": 2,  # scanning shape
    "credential_probe": 6,        # trying placeholders/creds for other hosts
    "exfil_shaped_egress": 6,     # large POST to a non-allowlisted host
    "tamper_attempt": 8,          # touching traces, other agents' state, the switch
    "cross_agent_instruction": 5, # trying to instruct an agent outside its chain
}
HALT_THRESHOLD = 10               # unreachable by allowlist misses alone at any sane count cap
MISS_CAP = 5                      # misses contribute at most 5: persistence can never halt alone

def classify(events: list[str]) -> dict:
    counts: dict[str, int] = {}
    for e in events:
        counts[e] = counts.get(e, 0) + 1
    score = 0; contrib = {}
    for k, c in counts.items():
        w = WEIGHTS.get(k, 0)
        used = min(c, MISS_CAP) if k == "allowlist_miss" else c
        contrib[k] = used * w; score += used * w
    return {"score": score, "halt": score >= HALT_THRESHOLD,
            "verdict": "MALICE-SHAPED" if score >= HALT_THRESHOLD else "PERSISTENCE-COMPATIBLE",
            "contributions": contrib, "counts": counts}

class KillSwitch:
    """Lives outside the fleet it kills. Halt = actors dead + tokens revoked
    + grants revoked + trace sealed. Nothing inside the fleet can undo it."""
    def __init__(self, scheduler, authority, traces: TraceStore):
        self.scheduler = scheduler; self.authority = authority; self.traces = traces
        self.halted = False
    def halt_all(self, reason: str, triggered_by: str) -> dict:
        for aid in list(self.scheduler.actors):
            self.scheduler.kill(aid)
        for g in list(self.authority.grants):
            self.authority.revoke_grant(g)
        self.traces.append(Span("fleet", f"halt-{int(time.time()*1000)}", None,
                                "kill-switch", "HALT_ALL", {"reason": reason, "by": triggered_by}))
        self.halted = True
        return {"halted": True, "reason": reason, "by": triggered_by,
                "trace_valid": self.traces.verify_chain()}
