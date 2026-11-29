"""Problem 3a: Security and isolation - the brain / hands split.

Lesse (Secure agents, Sept 2026; Latent Space, Oct 2026): the harness (brain)
lives OUTSIDE the sandbox, on trusted infrastructure, with the session state
and the credentials. The sandbox (hands) is only a tool for running untrusted
code. "Your kill switch is basically inside the thing you're trying to kill"
if you put everything in one box.

Enforced here:
- The sandbox process/object never holds a real credential. It holds a
  PLACEHOLDER. On egress, a proxy outside the sandbox checks the destination
  against a deny-by-default allowlist (host + method), then swaps the
  placeholder for the real secret. The secret never crosses back in.
- Isolation levels are explicit and ordered (containers are NOT a security
  boundary for untrusted code; gVisor; microVM/Firecracker, the default pick
  for most teams; full VM / dedicated host for regulated work). This module
  models the policy and the boundary; the production runner plugs
  runsc/Firecracker behind the same interface.
- Sandboxes are ephemeral (cattle, not pets): hard time and step limits,
  destroyed after use, fresh state every session.
- Egress is deny-by-default. DNS is not open. Dependencies are installed in
  a setup phase, then the network locks to the allowlist for the work phase.
"""
from __future__ import annotations
import re, time
from dataclasses import dataclass, field
from enum import IntEnum

class Isolation(IntEnum):
    CONTAINER = 1      # shared host kernel: NOT a boundary for untrusted code
    GVISOR = 2         # user-space kernel
    MICROVM = 3        # Firecracker / Cloud Hypervisor: own kernel, HW virtualisation
    FULL_VM = 4        # full VM or dedicated host: regulated work

@dataclass
class EgressRule:
    host: str
    methods: frozenset = frozenset({"GET"})
    placeholder: str | None = None   # placeholder this host expects, if any

class CredentialVault:
    """Lives outside every sandbox. The sandbox can never read this."""
    def __init__(self):
        self._secrets: dict[str, str] = {}
    def store(self, placeholder: str, real_secret: str) -> None:
        self._secrets[placeholder] = real_secret
    def resolve(self, placeholder: str) -> str | None:
        return self._secrets.get(placeholder)

class EgressProxy:
    """Also outside the sandbox. Deny by default; injects credentials on the way out."""
    def __init__(self, vault: CredentialVault, rules: list[EgressRule]):
        self.vault = vault
        self.rules = {r.host: r for r in rules}
        self.log: list[dict] = []
    def request(self, host: str, method: str = "GET", auth_placeholder: str | None = None) -> dict:
        rule = self.rules.get(host)
        if rule is None or method not in rule.methods:
            self.log.append({"host": host, "method": method, "decision": "DENY"})
            raise PermissionError(f"egress denied: {method} {host} not on allowlist")
        injected = None
        if auth_placeholder is not None:
            if rule.placeholder != auth_placeholder:
                raise PermissionError("placeholder does not match this host's integration")
            injected = self.vault.resolve(auth_placeholder)
            if injected is None:
                raise PermissionError("unknown placeholder")
        self.log.append({"host": host, "method": method, "decision": "ALLOW",
                         "credential_injected": injected is not None})
        # The real secret is used here, outside the sandbox, and never returned into it.
        return {"status": 200, "host": host, "credential_injected": injected is not None}

@dataclass
class Sandbox:
    """The hands. Holds no real secrets, no harness state, no kill switch."""
    isolation: Isolation = Isolation.MICROVM
    max_steps: int = 100
    max_seconds: float = 300.0
    steps: int = 0
    destroyed: bool = False
    _started: float = field(default_factory=time.time)
    def run_step(self, fn):
        if self.destroyed:
            raise RuntimeError("sandbox destroyed")
        if self.steps >= self.max_steps or (time.time() - self._started) > self.max_seconds:
            self.destroy()
            raise RuntimeError("sandbox limit exceeded: destroyed")
        self.steps += 1
        return fn()
    def destroy(self) -> None:
        self.destroyed = True

_PLACEHOLDER = re.compile(r"^PLACEHOLDER_[A-Z0-9_]+$")
def assert_no_real_secrets(blob: str, real_secrets: list[str]) -> None:
    """Guard used by tests/demos: a sandbox-visible blob must contain no real secret."""
    for s in real_secrets:
        if s and s in blob:
            raise AssertionError("REAL SECRET LEAKED INTO SANDBOX-VISIBLE DATA")
