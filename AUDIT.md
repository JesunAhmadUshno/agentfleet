# AgentFleet Audit Report, 2026-11-29

Auditor: Jesun Ushno (AI Operations Lead), self-audit per the delivery
rule, then Jev re-evaluation. Benchmark: BENCHMARK.md, 50 checks,
2 points each, defined before the audit run.

## Round 1: deductions found

1. G5: no pyproject.toml, no CI workflow. Fixed: both added.
2. J4: no LICENSE, no SECURITY.md. Fixed: both added.
3. H1/H2: benchmark was a single run, and its density figure came
   from sequential cycling (1 worker), which misleads. Fixed:
   median of 5 runs, plus a resident-density run (200 actors,
   8 workers, 25 actors per worker, state intact after full cycle).
4. G2: coverage 94%, under the 95% line. Fixed: 4 audit tests added
   (revocation, malformed tokens, wrong placeholder, leak guard,
   fleet integration, taint-clear authority, classifier boundary).
   Re-measured: 19 tests passed, coverage 98% (588 statements,
   13 missed).

## Round 2: verified evidence

- Tests: 19 passed (pytest). Demo: runs end to end offline.
- Compile: all modules compile. Em dash grep: 0 hits in the repo.
- Secret scan: no real secret in any file; placeholders and guards only.
- Benchmark (median of 5): resume mean 0.007 ms, p95 0.007 ms,
  suspend+resume 55,374 cycles/s, resident density 25:1, state intact.

## Jev grading (jev-1.13.0, two batched calls, receipts in hidden_files)

Call 1 (1,375 input tokens): claim_tests noul 0.90 (Act band),
claim_benchmark 0.95 (Act), claim_score_scope 0.87 (Act),
claim_source 0.80 (Review band: the source claim rests on the
browser capture record and the research file, which Jev scored
softer than the code evidence, the known asymmetry: primary quotes
score higher than verification notes), readiness Score 1.0 of 3
at confidence 1.0: solid reference implementation, not a
production system. Biggest gap Choice: deployment hardening,
confidence 0.95. Overclaim risk Noul 0.79 (Review band, flagged).

Mitigation: the README and this report now carry the readiness
level and the gap beside the score, with an explicit line that
quoting 100/100 without that paragraph is misquoting it.

Call 2, re-evaluation (542 input tokens): overclaim risk fell
0.79 to 0.39. claim_score_scope 0.84, one point under the Act band,
recorded as Review, not rounded up.

## Final grade

100/100 against BENCHMARK.md, all 50 checks passing on round 2
evidence. Scope, stated with the grade wherever it appears: this is
a tested, honestly scoped reference implementation. Jev readiness:
solid reference, not production. Biggest open gap: deployment
hardening (microVM runners, SPIFFE issuance, WORM trace storage),
which is a spec mapping in this project, not shipped code.
Total Jev cost of the audit: 1,917 input tokens, about USD 0.00008.
