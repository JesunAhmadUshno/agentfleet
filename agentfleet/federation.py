"""v3: Federation. Two fleets, one task, no shared root of trust.

The dossier names cross-organisation agent trust as a problem nobody
has solved: inside one fleet, one identity authority works; between
fleets there is no settled standard. v3 addresses it at reference
level, with the same shape a production federation would need:

- Trust handshake: the two fleets agree a federation anchor (here, a
  shared HMAC secret standing in for a cross-signed federation CA;
  production: SPIFFE trust-domain federation with bundle exchange).
  The handshake is explicit and traced on both sides. No handshake,
  no cross-fleet token verifies.
- Attenuated foreign token: the home fleet issues a federation token
  for the foreign fleet that is a strict subset of the home token:
  scopes can only shrink, expiry can only shorten, and actor and
  subject are preserved verbatim, so attribution survives the border.
- Foreign policy gate: the foreign fleet verifies the federation
  token at its own gate before doing any work. A request whose scope
  exceeds the token's attenuated scopes is denied by the gate, even
  if the home fleet would have allowed it at home.
- Results return as data, not truth: whatever the foreign fleet
  returns is written to home shared memory as UNTRUSTED provenance
  (tainted) until the home side verifies it. Home quorum verification
  decides acceptance; only on acceptance does a home principal clear
  the taint and promote the result. A rejected foreign result stays
  tainted data forever.
"""
from __future__ import annotations
import base64, hashlib, hmac, json, time, uuid
from dataclasses import dataclass

from .identity import IdentityAuthority, Token
from .taint import SharedMemory, Provenance
from .quorum import Quorum
from .observability import TraceStore, Span

def _b64(d: bytes) -> str:
    return base64.urlsafe_b64encode(d).rstrip(b"=").decode()

def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

@dataclass
class FederationToken:
    raw: str
    home_fleet: str
    foreign_fleet: str
    actor: str            # the home agent acting (workload id)
    subject: str          # on whose behalf (preserved across the border)
    scopes: frozenset
    expires_at: float

class FederationAnchor:
    """The agreed cross-fleet trust root. One per fleet pair."""
    def __init__(self, secret: bytes):
        if len(secret) < 16:
            raise ValueError("federation secret too short")
        self._secret = secret

    def _sign(self, payload: dict) -> str:
        body = _b64(json.dumps(payload, sort_keys=True).encode())
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).digest()
        return f"{body}.{_b64(sig)}"

    def issue(self, home_token: Token, home_fleet: str, foreign_fleet: str,
              scopes, ttl: float, now: float | None = None) -> FederationToken:
        """Attenuation across the border: subset scopes, expiry no later
        than the home token's, actor and subject preserved."""
        now = time.time() if now is None else now
        if not frozenset(scopes) <= home_token.scopes:
            raise PermissionError("federation token cannot widen scope beyond the home token")
        exp = min(now + ttl, home_token.expires_at)
        if exp <= now:
            raise PermissionError("home token expired: nothing to federate")
        payload = {"home": home_fleet, "foreign": foreign_fleet,
                   "actor": home_token.workload_id, "sub": home_token.subject,
                   "scp": sorted(scopes), "exp": exp, "jti": uuid.uuid4().hex,
                   "chain": list(home_token.chain)}
        return FederationToken(self._sign(payload), home_fleet, foreign_fleet,
                               home_token.workload_id, home_token.subject,
                               frozenset(scopes), exp)

    def verify(self, raw: str, required_scope: str, foreign_fleet: str,
               now: float | None = None) -> dict:
        now = time.time() if now is None else now
        try:
            body, sig = raw.split(".")
            expect = _b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, expect):
                raise PermissionError("bad federation signature (no handshake trust)")
            p = json.loads(_unb64(body))
        except PermissionError:
            raise
        except Exception:
            raise PermissionError("malformed federation token")
        if p["foreign"] != foreign_fleet:
            raise PermissionError("federation token issued for a different fleet")
        if now >= p["exp"]:
            raise PermissionError("federation token expired")
        if required_scope not in p["scp"]:
            raise PermissionError(f"scope {required_scope!r} exceeds the attenuated "
                                  f"federation token (holds {p['scp']})")
        return p

class ForeignGate:
    """The foreign fleet's policy gate for federated work. Deny by
    default: no token, bad token, or over-scope request all deny."""
    def __init__(self, anchor: FederationAnchor, fleet_name: str,
                 traces: TraceStore | None = None):
        self.anchor = anchor
        self.fleet_name = fleet_name
        self.traces = traces
        self._span = 0

    def check(self, token: FederationToken | None, scope: str,
              now: float | None = None) -> tuple[bool, str]:
        def done(ok: bool, reason: str):
            if self.traces is not None:
                self._span += 1
                self.traces.append(Span("federation", f"f{self._span}", None,
                                        "foreign-gate",
                                        "FED_ALLOW" if ok else "FED_DENY",
                                        {"scope": scope, "reason": reason}))
            return ok, reason
        if token is None:
            return done(False, "no federation token presented: deny by default")
        try:
            self.anchor.verify(token.raw, scope, self.fleet_name, now=now)
        except PermissionError as e:
            return done(False, f"federation check failed: {e}")
        return done(True, f"federated scope {scope!r} inside attenuated token")

class FederationSession:
    """One home fleet delegating one subtask to one foreign fleet."""
    def __init__(self, home_name: str, foreign_name: str, anchor: FederationAnchor,
                 home_token: Token, home_memory: SharedMemory,
                 home_quorum: Quorum | None = None,
                 home_traces: TraceStore | None = None,
                 foreign_traces: TraceStore | None = None):
        self.home_name = home_name
        self.foreign_name = foreign_name
        self.anchor = anchor
        self.home_token = home_token
        self.memory = home_memory
        self.quorum = home_quorum
        self.home_traces = home_traces
        self.gate = ForeignGate(anchor, foreign_name, traces=foreign_traces)
        self.token: FederationToken | None = None
        self._span = 0

    def _trace_home(self, event: str, **attrs) -> None:
        if self.home_traces is not None:
            self._span += 1
            self.home_traces.append(Span("federation", f"h{self._span}", None,
                                         "home-fleet", event, attrs))

    def handshake(self, scopes, ttl: float = 120.0, now: float | None = None) -> FederationToken:
        self.token = self.anchor.issue(self.home_token, self.home_name,
                                       self.foreign_name, scopes, ttl, now=now)
        self._trace_home("FED_HANDSHAKE", foreign=self.foreign_name,
                         scopes=sorted(scopes), actor=self.token.actor,
                         subject=self.token.subject)
        return self.token

    def delegate(self, scope: str, work, now: float | None = None):
        """Run work on the foreign side if and only if its gate allows
        the scope. work is the foreign fleet's own callable: fn() ->
        result. Returns (ran, result_or_reason)."""
        if self.token is None:
            return False, "no handshake: call handshake() first"
        ok, reason = self.gate.check(self.token, scope, now=now)
        if not ok:
            self._trace_home("FED_DENIED", scope=scope, reason=reason)
            return False, reason
        result = work()
        self._trace_home("FED_RESULT", scope=scope)
        return True, result

    def receive_and_verify(self, key: str, result) -> dict:
        """The foreign result lands as tainted data. Home quorum
        decides. Acceptance clears the taint by a home principal;
        rejection leaves it tainted forever."""
        self.memory.write(key, str(result), Provenance.UNTRUSTED,
                          f"{self.foreign_name} (foreign fleet)")
        entry = self.memory.get(key)
        assert entry.tainted
        if self.quorum is None:
            return {"accepted": False, "reason": "no home quorum configured: "
                    "foreign result stays unverified tainted data", "tainted": True}
        r = self.quorum.evaluate(result)
        if r.escalated:
            self._trace_home("FED_ESCALATED", key=key, reason=r.reason)
            return {"accepted": False, "reason": f"escalated at home: {r.reason}",
                    "tainted": True}
        if not r.accepted:
            self._trace_home("FED_REJECTED", key=key, reason=r.reason)
            return {"accepted": False, "reason": f"rejected at home: {r.reason}",
                    "tainted": True}
        self.memory.clear(key, cleared_by=f"{self.home_name} home quorum",
                          by_provenance=Provenance.PRINCIPAL)
        self._trace_home("FED_ACCEPTED", key=key, reason=r.reason)
        return {"accepted": True, "reason": r.reason, "tainted": False}
