"""v2: Verification quorum. One grader can be wrong, captured, or injected.

The orchestrator never accepts an output on a single verifier's word.
N independent verifier agents score the output. Acceptance needs BOTH:

- a quorum: at least ceil(quorum_fraction * N) verifiers score the
  output at or above the pass mark, and
- agreement: the spread between the highest and lowest score stays
  inside the disagreement limit.

If the quorum is met but the verifiers sharply disagree, the result is
not a quiet pass and not a quiet fail: it escalates to halt-for-review,
a human (or a higher-authority grader) decides. If the quorum is not
met, the output is rejected and the caller may retry with another agent.

Verifiers are plain callables: fn(output) -> float in [0, 1]. In
production each verifier is a separate agent with its own identity and
no shared memory with the producer; here they are injected callables so
the quorum arithmetic itself is what gets tested.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field

@dataclass
class QuorumResult:
    scores: list[float]
    approvals: int
    required: int
    accepted: bool
    escalated: bool
    reason: str
    spread: float = 0.0

class Quorum:
    def __init__(self, verifiers, pass_mark: float = 0.6, quorum_fraction: float = 2 / 3,
                 disagreement_limit: float = 0.5):
        if not verifiers:
            raise ValueError("quorum needs at least one verifier")
        self.verifiers = list(verifiers)
        self.pass_mark = pass_mark
        self.quorum_fraction = quorum_fraction
        self.disagreement_limit = disagreement_limit

    @property
    def required(self) -> int:
        return math.ceil(self.quorum_fraction * len(self.verifiers))

    def evaluate(self, output) -> QuorumResult:
        scores = []
        for v in self.verifiers:
            s = float(v(output))
            if not 0.0 <= s <= 1.0:
                raise ValueError(f"verifier score {s} outside [0, 1]")
            scores.append(s)
        approvals = sum(1 for s in scores if s >= self.pass_mark)
        spread = (max(scores) - min(scores)) if scores else 0.0
        if approvals >= self.required and spread > self.disagreement_limit:
            return QuorumResult(scores, approvals, self.required, False, True,
                                f"quorum met ({approvals}/{len(scores)}) but spread {spread:.2f} "
                                f"exceeds disagreement limit {self.disagreement_limit}: halt for review",
                                spread)
        if approvals >= self.required:
            return QuorumResult(scores, approvals, self.required, True, False,
                                f"accepted: {approvals} of {len(scores)} verifiers at or above "
                                f"pass mark {self.pass_mark}, spread {spread:.2f}", spread)
        return QuorumResult(scores, approvals, self.required, False, False,
                            f"rejected: only {approvals} of {len(scores)} verifiers at or above "
                            f"pass mark {self.pass_mark}, quorum needs {self.required}", spread)
