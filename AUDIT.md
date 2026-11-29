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

---

# AgentFleet v2 Audit Addendum, 2026-11-29

Benchmark: BENCHMARK.md category K, 10 checks at 2 points each,
defined before the v2 audit run, on top of the v1 50 checks.

## Deductions found during the v2 build (all fixed, all on the record)

1. Real bug, policy gate: the delegate check without an explicit
   scope crashed with AttributeError (frozenset has no pop). Found by
   a new audit test, fixed in policy.py, regression test kept.
2. Design flaw, supervisor: autoscale originally sized the pool after
   the pending queue drained, and backpressure drains the queue
   instantly, so the pressure the scaler exists to react to was
   invisible. Fixed: demand is measured before the drain.
3. Coverage: the v2 suite opened at 94.96% package coverage (715 of
   753 statements), under the 95% line. Fixed with branch tests
   (policy edges, supervisor reap and halt paths, orchestrator
   numeric evaluator, exception, and escalation paths). Re-measured:
   98% (735 of 753 statements).
4. Chaos output hygiene: one result key was mislabelled
   "restarted_median" for a final-run count. Fixed and re-run.

## Verified evidence (2026-11-29)

- Tests: 45 passed (19 v1 + 26 v2), pytest. Coverage 98% package.
- Compile: all modules compile. Em dash grep: 0 hits in the repo.
- demo.py and demo2.py run end to end offline. demo2 shows: goal
  executed by the orchestrator with quorum acceptance, a crash
  recovered by the supervisor with checkpoint state intact, an
  injection excluded from the instruction channel, and a quorum
  escalation halting a run for review.
- bench2.py (median of 5): recovery latency 0.047 ms per actor,
  autoscale reaction 0.349 ms per tick (pool 1 to 16 under a
  32-actor queue), quorum overhead 0.0030 ms (1 verifier) and
  0.0038 ms (5 verifiers) per evaluation, orchestrator throughput
  32,847 tasks/s over 120 tasks.
- chaos.py (median of 5 where timed): 20 actors killed mid-run,
  recovery 0.72 ms, checkpointed state loss 0; injection uptake 0
  of 10 agents; post-revocation successes 0 of 5 attempts.
- bench.py re-run in the same session: resume mean 0.007 ms,
  p95 0.008 ms, 54,592 cycles/s. Run-to-run variance against the v1
  audit figures (0.007 / 0.007 / 55,374) is normal for this machine
  and is recorded here rather than smoothed over.

## Jev v2 grading (jev-1.13.0, one batched call, receipts in hidden_files)

Call (1,700 input tokens, spec and results as jev-v2-*.json):
claim_tests_v2 noul 0.94 (Act band), claim_bench_v2 0.95 (Act),
claim_chaos 0.96 (Act), claim_score_scope_v2 0.82 (Review band,
named here and in the README, not buried), readiness Score 1.01
of 3 at confidence 0.99: solid reference implementation, not a
production system. Biggest gap Choice: deployment hardening,
confidence 0.97. Overclaim risk Noul 0.88 (Act band: flagged high).

Mitigation, same pattern as v1: the readiness level and the biggest
gap are printed beside the score in the README grade section, in
this report, and on the live page, with the explicit line that
quoting 120/120 without that paragraph is misquoting it.

Re-evaluation call (771 input tokens, jev-v2-reeval-*.json):
overclaim risk fell 0.88 to 0.77 (still Review band, and still
higher than v1's mitigated 0.39; recorded as it stands, not argued
with). claim_score_scope_v2 rose 0.82 to 0.89 (Act band). No third
call was made: the remaining risk is the honest residue of a large
round number, and the mitigation is the wording discipline itself.
Total Jev cost of the v2 grading: 2,471 input tokens across two
batched calls, about USD 0.0001. That is above v1's 1,917 tokens
because the v2 claim set is larger; it is the same small order.

## Final v2 grade

120/120 against BENCHMARK.md as extended (v1 100 re-verified plus
category K 20/20), on the evidence above. Scope, stated with the
grade wherever it appears: a tested, honestly scoped reference
implementation of the autonomy layer. Jev readiness: solid
reference, not production. Biggest open gap: deployment hardening
(real worker pools, microVM runners, SPIFFE issuance, WORM trace
storage), a spec mapping in this project, not shipped code.
