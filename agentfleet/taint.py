"""Problem 3b: Prompt injection as lateral movement.

Lesse's multiagent twist: "A compromised agent could pass injected
instructions to other agents it's working with, and those instructions could
end up in memory for future agents to accidentally trust."

Defence implemented here (the standard that actually works: provenance,
not detection):
- Only PRINCIPALS issue instructions: the human, and agents acting inside a
  verified delegation chain, in their instruction role.
- Everything else is DATA, forever: tool output, web content, files, and
  messages from agents outside the verified chain. Data can be quoted,
  summarised and stored. It can never be promoted to an instruction by
  being copied into memory.
- Shared memory is taint-tracked. Every entry carries its provenance.
  An entry written from untrusted content is TAINTED. When any agent reads
  memory to form its next instruction set, tainted entries are delivered
  as data blocks with their provenance attached, never merged into the
  instruction channel. A tainted entry can be cleared only by a principal
  reviewing it (human or a verified grader agent), which is logged.
- Blast radius is computed, not guessed: given the agent communication
  graph, blast_radius(agent) is the set reachable if that agent is
  compromised AND taint enforcement is off; with enforcement on, the
  instruction-channel blast radius is zero by construction (tested).
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum

class Provenance(Enum):
    PRINCIPAL = "principal"        # human instruction
    DELEGATED = "delegated"        # verified agent in the delegation chain
    UNTRUSTED = "untrusted"        # tool/web/file/external content: data only

@dataclass
class MemoryEntry:
    key: str
    value: str
    provenance: Provenance
    author: str
    cleared_by: str | None = None
    @property
    def tainted(self) -> bool:
        return self.provenance == Provenance.UNTRUSTED and self.cleared_by is None

class SharedMemory:
    def __init__(self):
        self._entries: dict[str, MemoryEntry] = {}
        self.clear_log: list[dict] = []
    def write(self, key: str, value: str, provenance: Provenance, author: str) -> MemoryEntry:
        e = MemoryEntry(key, value, provenance, author)
        self._entries[key] = e
        return e
    def clear(self, key: str, cleared_by: str, by_provenance: Provenance) -> None:
        if by_provenance not in (Provenance.PRINCIPAL, Provenance.DELEGATED):
            raise PermissionError("only a principal or verified delegate can clear taint")
        e = self._entries[key]; e.cleared_by = cleared_by
        self.clear_log.append({"key": key, "cleared_by": cleared_by})
    def read_for_instructions(self) -> list[MemoryEntry]:
        """The instruction channel: tainted entries are EXCLUDED by construction."""
        return [e for e in self._entries.values() if not e.tainted]
    def read_as_data(self) -> list[MemoryEntry]:
        """The data channel: everything, with provenance attached."""
        return list(self._entries.values())
    def get(self, key: str) -> MemoryEntry:
        return self._entries[key]

def blast_radius(graph: dict[str, list[str]], start: str, taint_enforced: bool) -> set[str]:
    """graph: agent -> agents it can send messages to.
    With taint enforced, injected instructions cannot travel the instruction
    channel at all, so the instruction blast radius is empty. Without it,
    it is the full reachable set: that difference is the whole argument."""
    if taint_enforced:
        return set()
    seen, stack = set(), [start]
    while stack:
        n = stack.pop()
        for m in graph.get(n, []):
            if m not in seen:
                seen.add(m); stack.append(m)
    return seen
