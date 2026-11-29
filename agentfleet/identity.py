"""Problem 2: Identity and access.

Design, mapped to production practice:
- Every agent gets a SPIFFE-style workload ID: spiffe://fleet/<role>/<id>
  (production: SPIFFE/SPIRE issuing SVIDs; here: same ID shape, HMAC-signed
  short-lived tokens standing in for X.509/JWT SVIDs).
- Tokens are short-lived (default 300s). No static keys anywhere.
- On-behalf-of (OBO) delegation is a chain, and it can only ATTENUATE:
  a delegate can never receive a scope the delegator did not hold, a later
  expiry than the delegator, or a larger action budget. This is the OAuth 2.0
  Token Exchange (RFC 8693) / macaroon attenuation principle, enforced in code.
- Audit attribution: every token records actor != subject when an agent acts
  for a human, so a receiving system can always tell agent from human.
  Lesse: "identifying that it was the agent and not the actual human who
  took an action" is the first OBO problem. Here it is unforgeable metadata.
- Consent: a human grant is a bounded object (scopes, expiry, max actions,
  max spend). An agent action is authorised only while a live grant covers
  it. Consent for a system that runs for weeks is therefore revocable,
  expiring, and budgeted, not a one-time blanket yes.
- Agent-to-agent trust: a receiving agent verifies (a) signature, (b) expiry,
  (c) that the caller's delegation chain roots in a human grant it trusts,
  and (d) that the requested scope is inside the caller's attenuated chain.
"""
from __future__ import annotations
import base64, hashlib, hmac, json, time, uuid
from dataclasses import dataclass, field

def _b64(d: bytes) -> str:
    return base64.urlsafe_b64encode(d).rstrip(b"=").decode()

def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

@dataclass
class ConsentGrant:
    grant_id: str
    human: str
    scopes: frozenset
    expires_at: float
    max_actions: int
    actions_used: int = 0
    revoked: bool = False
    def live(self, now: float) -> bool:
        return not self.revoked and now < self.expires_at and self.actions_used < self.max_actions
    def consume(self, scope: str, now: float) -> bool:
        if self.live(now) and scope in self.scopes:
            self.actions_used += 1
            return True
        return False

@dataclass
class Token:
    raw: str
    workload_id: str          # who is acting (the agent)
    subject: str              # on whose behalf (human or parent agent)
    scopes: frozenset
    expires_at: float
    grant_id: str | None
    chain: tuple              # root human -> ... -> this agent

class IdentityAuthority:
    """Issues and verifies short-lived workload tokens. One authority per fleet.

    v4 adds signing-key rotation. Every token carries the id of the
    key that signed it (kid). rotate() retires the current key into a
    bounded grace window: tokens signed under it keep verifying until
    the window closes, then fail. Tokens under the new key verify
    throughout. Rotation events are recorded on the authority
    (rotation_events) so the service layer can write them to the
    hash-chained trace; the authority itself owns no trace store.
    Production mapping: SPIRE server key rotation with SVID TTLs
    bounded by the rotation interval; the shape is the same."""
    def __init__(self, secret: bytes, ttl: float = 300.0):
        if len(secret) < 16:
            raise ValueError("secret too short")
        self._secret = secret
        self.ttl = ttl
        self.grants: dict[str, ConsentGrant] = {}
        self._revoked_jti: set[str] = set()
        self._kid = 1
        self._retired: dict[str, tuple[bytes, float]] = {}
        self.rotation_events: list[dict] = []

    @property
    def current_key_id(self) -> str:
        return f"k{self._kid}"

    # ---- key rotation (v4) ----
    def rotate(self, new_secret: bytes, grace_seconds: float, now: float | None = None) -> dict:
        """Retire the current signing key into a grace window and start
        signing with new_secret. Returns the rotation event (also kept
        in rotation_events for tracing by the caller)."""
        if len(new_secret) < 16:
            raise ValueError("secret too short")
        now = time.time() if now is None else now
        old_kid = self.current_key_id
        self._retired[old_kid] = (self._secret, now + grace_seconds)
        self._secret = new_secret
        self._kid += 1
        ev = {"event": "KEY_ROTATION", "from_key": old_kid,
              "to_key": self.current_key_id, "at": now,
              "grace_until": now + grace_seconds}
        self.rotation_events.append(ev)
        return ev

    # ---- consent ----
    def grant_consent(self, human: str, scopes, ttl: float, max_actions: int, now: float | None = None) -> ConsentGrant:
        now = time.time() if now is None else now
        g = ConsentGrant(uuid.uuid4().hex, human, frozenset(scopes), now + ttl, max_actions)
        self.grants[g.grant_id] = g
        return g

    def revoke_grant(self, grant_id: str) -> None:
        if grant_id in self.grants:
            self.grants[grant_id].revoked = True

    # ---- token issuance ----
    def _sign(self, payload: dict) -> str:
        body = _b64(json.dumps(payload, sort_keys=True).encode())
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).digest()
        return f"{body}.{_b64(sig)}"

    def issue(self, role: str, subject: str, scopes, grant: ConsentGrant | None = None,
              chain: tuple = (), now: float | None = None, ttl: float | None = None) -> Token:
        now = time.time() if now is None else now
        exp = now + (self.ttl if ttl is None else ttl)
        if grant is not None:
            if not grant.live(now):
                raise PermissionError("consent grant is not live")
            if not frozenset(scopes) <= grant.scopes:
                raise PermissionError("requested scope exceeds consent grant")
            exp = min(exp, grant.expires_at)
        wid = f"spiffe://fleet/{role}/{uuid.uuid4().hex[:12]}"
        payload = {"wid": wid, "sub": subject, "scp": sorted(scopes), "exp": exp,
                   "jti": uuid.uuid4().hex, "gid": grant.grant_id if grant else None,
                   "kid": self.current_key_id,
                   "chain": list(chain) + [wid]}
        return Token(self._sign(payload), wid, subject, frozenset(scopes), exp,
                     payload["gid"], tuple(payload["chain"]))

    def delegate(self, parent: Token, role: str, scopes, now: float | None = None,
                 ttl: float | None = None) -> Token:
        """Attenuation-only delegation: scope subset, expiry not later, chain extended."""
        now = time.time() if now is None else now
        if not frozenset(scopes) <= parent.scopes:
            raise PermissionError("delegation cannot widen scope (attenuation only)")
        remaining = parent.expires_at - now
        if remaining <= 0:
            raise PermissionError("parent token expired")
        child_ttl = remaining if ttl is None else min(ttl, remaining)
        grant = self.grants.get(parent.grant_id) if parent.grant_id else None
        t = self.issue(role, subject=parent.workload_id, scopes=scopes, grant=grant,
                       chain=parent.chain, now=now, ttl=child_ttl)
        return t

    # ---- verification (the agent-to-agent trust check) ----
    def verify(self, raw: str, required_scope: str, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        try:
            body, sig = raw.split(".")
            p = json.loads(_unb64(body))
        except Exception:
            raise PermissionError("malformed token")
        # v4: select the signing key by the token's kid. The current key
        # always verifies; a retired key verifies only inside its grace
        # window; anything else is rejected before the signature check.
        kid = p.get("kid")
        if kid is None or kid == self.current_key_id:
            key = self._secret
        elif kid in self._retired:
            key, grace_until = self._retired[kid]
            if now > grace_until:
                raise PermissionError("signing key retired (grace window closed)")
        else:
            raise PermissionError("unknown signing key")
        expect = _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expect):
            raise PermissionError("bad signature")
        if p["jti"] in self._revoked_jti:
            raise PermissionError("token revoked (kill switch)")
        if now >= p["exp"]:
            raise PermissionError("token expired")
        if required_scope not in p["scp"]:
            raise PermissionError(f"scope {required_scope!r} not held")
        if p.get("gid"):
            g = self.grants.get(p["gid"])
            if g is None or not g.live(now):
                raise PermissionError("root consent grant no longer live")
        return p

    def revoke_token(self, raw: str) -> None:
        try:
            p = json.loads(_unb64(raw.split(".")[0]))
            self._revoked_jti.add(p["jti"])
        except Exception:
            pass

    def authorise_action(self, token: Token, scope: str, now: float | None = None) -> dict:
        """Full gate for one real action: verify token AND consume consent budget."""
        now = time.time() if now is None else now
        p = self.verify(token.raw, scope, now=now)
        if token.grant_id:
            if not self.grants[token.grant_id].consume(scope, now):
                raise PermissionError("consent budget exhausted or scope not consented")
        return p
