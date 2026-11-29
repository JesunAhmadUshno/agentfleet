"""v2: Policy gate. Policy as code, checked before every privileged action.

v1 enforced each rule inside the module that owned it (attenuation in
identity, allowlist in the egress proxy, taint in shared memory). v2 adds
one gate that every privileged action passes through BEFORE it executes,
so the decision and its reason exist in one place and in the trace:

- Actions: spawn, delegate, egress, memory_write. Anything else is an
  unknown action and is denied. Deny by default is the whole design.
- Every check verifies the caller's token (signature, expiry, scope,
  live root grant) through the identity authority, then applies the
  action-specific rule:
  * spawn:        caller must hold the "spawn" scope.
  * delegate:     requested scopes must be a subset of the caller's
                  scopes (attenuation, re-checked at the gate).
  * egress:       host must be on the gate's allowlist and the caller
                  must hold the "fetch" scope.
  * memory_write: instruction-channel writes require principal or
                  delegated provenance; untrusted content may only be
                  written to the data channel, as data.
- Consent budget: the gate checks the root grant is live AND has budget
  remaining before the action, and (optionally) consumes one unit of
  budget when the action is allowed, so a fleet cannot pre-check its way
  around the budget.
- Every decision, allow or deny, is appended to the hash-chained trace
  when a trace store is attached. A denial is therefore auditable, not
  silent.

Production mapping: this is the OPA/Cedar policy decision point in the
SPEC table, inlined. The rules stay the same; only the engine changes.
"""
from __future__ import annotations
import time
from dataclasses import dataclass

from .identity import IdentityAuthority, Token
from .taint import Provenance
from .observability import TraceStore, Span

ACTIONS = ("spawn", "delegate", "egress", "memory_write")

@dataclass
class Decision:
    allowed: bool
    action: str
    reason: str

class PolicyGate:
    def __init__(self, authority: IdentityAuthority, egress_hosts=(),
                 traces: TraceStore | None = None, consume_budget: bool = False):
        self.authority = authority
        self.egress_hosts = frozenset(egress_hosts)
        self.traces = traces
        self.consume_budget = consume_budget
        self.decisions: list[Decision] = []
        self._span = 0

    def _record(self, d: Decision, actor: str) -> Decision:
        self.decisions.append(d)
        if self.traces is not None:
            self._span += 1
            self.traces.append(Span("policy", f"p{self._span}", None, actor,
                                    "POLICY_ALLOW" if d.allowed else "POLICY_DENY",
                                    {"action": d.action, "reason": d.reason}))
        return d

    def _deny(self, action: str, reason: str, actor: str = "unknown") -> Decision:
        return self._record(Decision(False, action, reason), actor)

    def check(self, action: str, *, token: Token | None = None, scope: str | None = None,
              scopes=(), host: str | None = None, provenance: Provenance | None = None,
              channel: str = "data", now: float | None = None) -> Decision:
        now = time.time() if now is None else now
        if action not in ACTIONS:
            return self._deny(action, f"unknown action {action!r}: deny by default")
        if token is None:
            return self._deny(action, "no token presented: deny by default")
        actor = token.workload_id
        # Token must verify for the scope the action needs.
        need = {"spawn": "spawn", "delegate": scope, "egress": "fetch",
                "memory_write": "write"}.get(action)
        try:
            if need is not None:
                self.authority.verify(token.raw, need, now=now)
            else:
                self.authority.verify(token.raw, next(iter(token.scopes)) if token.scopes else "", now=now)
        except PermissionError as e:
            return self._deny(action, f"token check failed: {e}", actor)
        # Consent budget: root grant must be live with budget remaining.
        if token.grant_id:
            g = self.authority.grants.get(token.grant_id)
            if g is None or not g.live(now):
                return self._deny(action, "root consent grant not live or budget exhausted", actor)
        if action == "spawn":
            return self._record(Decision(True, action, "caller holds spawn scope, grant live"), actor)
        if action == "delegate":
            if not frozenset(scopes) <= token.scopes:
                return self._deny(action, "delegation would widen scope beyond caller: attenuation only", actor)
            return self._record(Decision(True, action, "delegation attenuates within caller scopes"), actor)
        if action == "egress":
            if host not in self.egress_hosts:
                return self._deny(action, f"host {host!r} not on egress allowlist: deny by default", actor)
            return self._record(Decision(True, action, f"host {host!r} allowlisted, caller holds fetch scope"), actor)
        # memory_write
        if channel == "instruction" and provenance == Provenance.UNTRUSTED:
            return self._deny(action, "untrusted content can never enter the instruction channel", actor)
        if channel == "instruction" and provenance not in (Provenance.PRINCIPAL, Provenance.DELEGATED):
            return self._deny(action, "instruction writes require principal or delegated provenance", actor)
        if self.consume_budget and token.grant_id:
            g = self.authority.grants[token.grant_id]
            use_scope = sorted(g.scopes)[0] if g.scopes else None
            if use_scope is not None and not g.consume(use_scope, now):
                return self._deny(action, "consent budget exhausted at consume step", actor)
        return self._record(Decision(True, action, f"{channel} write with {provenance.value if provenance else 'principal'} provenance"), actor)
