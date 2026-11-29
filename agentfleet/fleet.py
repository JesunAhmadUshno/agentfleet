"""Integration: one fleet that runs the whole essay end to end.

Scenario (demo.py runs it): a human consents to a bounded research task.
An orchestrator delegates attenuated tokens to two researcher agents and a
grader. Researchers run in sandboxes, fetch through the egress proxy with
placeholder credentials, write findings to shared memory. One fetched page
carries a prompt injection. The taint layer keeps it out of every other
agent's instruction channel. The monitor scores the fleet's behaviour, and
the kill switch can halt everything and revoke every credential.
"""
from __future__ import annotations
import time, uuid
from .identity import IdentityAuthority
from .scheduler import Scheduler
from .sandbox import Sandbox, EgressProxy, CredentialVault, EgressRule, Isolation
from .taint import SharedMemory, Provenance
from .observability import TraceStore, Span, KillSwitch, classify

class Fleet:
    def __init__(self, secret: bytes = b"fleet-demo-secret-0123456789abcdef"):
        self.authority = IdentityAuthority(secret)
        self.scheduler = Scheduler(max_workers=4, idle_timeout=30)
        self.vault = CredentialVault()
        self.memory = SharedMemory()
        self.traces = TraceStore(secret)
        self.kill = KillSwitch(self.scheduler, self.authority, self.traces)
        self.trace_id = uuid.uuid4().hex
        self._span = 0
    def span(self, agent: str, event: str, parent: str | None = None, **attrs) -> str:
        self._span += 1
        sid = f"s{self._span}"
        self.traces.append(Span(self.trace_id, sid, parent, agent, event, attrs))
        return sid
    def proxy(self, rules: list[EgressRule]) -> EgressProxy:
        return EgressProxy(self.vault, rules)
