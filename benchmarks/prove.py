"""Invariant prover: generated scenario exploration over the core
invariants. Run: python3 benchmarks/prove.py [scenarios]

Each scenario is seeded and deterministic (stdlib random only), and
checks all five invariants stated in agentfleet/invariants.py:
delegation never widens scope, tainted content never reaches an
instruction channel, a halted run never resumes on a late approval,
the consent budget never goes negative or over-admits, and the
instruction blast radius with enforcement on is zero.

The prover reports scenarios run and violations found, per invariant.
The target is zero violations; the real count is reported either way.
Scope: generated scenarios explore the reference mechanisms in
process. This is property exploration, not a formal proof, and it is
named that way on purpose.
"""
import sys
sys.path.insert(0, ".")
from agentfleet.invariants import run_scenario, CHECKS

def prove(scenarios: int = 2000) -> dict:
    totals = {name: 0 for name in CHECKS}
    examples: dict[str, str] = {}
    for seed in range(scenarios):
        results = run_scenario(seed)
        for name, violations in results.items():
            totals[name] += len(violations)
            if violations and name not in examples:
                examples[name] = f"seed {seed}: {violations[0]}"
    return {"scenarios": scenarios, "violations_by_invariant": totals,
            "total_violations": sum(totals.values()), "examples": examples}

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    out = prove(n)
    print(f"scenarios run: {out['scenarios']}")
    for name, count in out["violations_by_invariant"].items():
        print(f"  {name}: {count} violations")
    print(f"total violations: {out['total_violations']}")
    for name, ex in out["examples"].items():
        print(f"  example {name}: {ex}")
