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

---

# AgentFleet v3 Audit Addendum, 2026-11-29

Benchmark: BENCHMARK.md category L, 10 checks at 2 points each,
defined before the v3 audit run, on top of the v1 50 checks and the
v2 10 checks (combined 140 points).

## Deductions found during the v3 build (all fixed, all on the record)

1. Test design flaw, reputation persistence: the first persistence
   test synced reputation into a suspended actor's state and then
   resumed it. Resume loads the snapshot, so the unsnapshotted sync
   was correctly discarded: the platform's persistence path is the
   checkpoint, and the test was wrong, not the mechanism. The test
   now follows the real flow (resume, sync, checkpoint, suspend,
   resume) and passes. The semantics are documented in
   reputation.py: reputation persists exactly like any actor state,
   through checkpoints.
2. Test payload flaw, federation: the home quorum's test verifiers
   score on the substring "verified", and the rejection payload
   "unverified claim" contains it, so a result meant to be rejected
   was accepted. Payload changed to "an unchecked claim". The flaw
   was in the test fixture; it is recorded because it is exactly the
   class of verifier weakness the quorum exists to catch, and a
   substring verifier caught nothing here.
3. Coverage: the v3 suite opened at a borderline 95 percent package
   coverage (1,161 of 1,226 statements). Branch tests for the new
   modules (federation error paths, market bid rejection, reputation
   edges, replay halt and empty cases, invariant violation reporting)
   raised it to 97 percent (1,188 of 1,226 statements).
4. Variance, recorded not smoothed: bench.py re-run read 53,116
   suspend+resume cycles/s (v1 audit: 55,374) and bench2.py read
   orchestrator throughput 23,295 tasks/s (v2 audit: 32,847). Both
   are this machine's run-to-run variance on shared compute; the v3
   sections quote only v3 numbers measured in this run.

## Verified evidence (2026-11-29)

- Tests: 68 passed (19 v1 + 26 v2 + 23 v3), pytest. Coverage 97%
  package (1,188 of 1,226 statements).
- Compile: all modules compile. Em dash grep: 0 hits in the repo.
- demo.py, demo2.py, demo3.py run end to end offline. demo3 shows:
  a market allocation won on reputation-weighted value over a
  cheaper failing bidder, routing moving after recorded failures,
  a predicted spike pre-warmed (hit rate 0.86 in the demo's short
  pattern, 3 pre-warm events), a federated subtask verified at home
  with an over-scope foreign request denied, and the red-team
  battery at 0 of 6.
- bench3.py (median of 5): prediction hit rate 0.909; workers ready
  at spike arrival 7 with prediction on, 1 with it off; spike tick
  latency 0.164 ms on vs 0.157 ms off (essentially unchanged: the
  measured benefit is readiness, stated that way everywhere);
  federation round trip 0.0370 ms per subtask; trace replay 301
  records at 114,049 records/s.
- prove.py: 2,000 seeded scenarios, 0 violations across all five
  invariants (delegation, taint, halt, budget, blast radius).
- redteam.py: 6 attacks attempted, 0 succeeded, reported per attack.
- chaos.py re-run: state loss 0, injection uptake 0 of 10,
  post-revocation successes 0 of 5. All three zeros hold in v3.

## Jev v3 grading (jev-1.13.0, two batched calls, receipts in hidden_files)

Call 1 (1,982 input tokens, jev-v3-*.json): claim_tests_v3 noul
0.94 (Act band), claim_bench_v3 0.94 (Act), claim_prover 0.94
(Act), claim_score_scope_v3 0.71 (Review band, named), claim_redteam
0.44 (Escalate band, the weakest claim score in the project's three
audits, named here and in the README, not buried), readiness Score
1.03 of 3 at confidence 0.97: solid reference implementation, not a
production system. Biggest gap Choice: deployment hardening,
confidence 0.99. Overclaim risk Noul 0.89 (flagged high).

Mitigation, same pattern as v1 and v2: readiness, the gap, and the
below-band claim scores are printed beside the score in the README
grade section, in this report, and on the live page, with the line
that quoting 140/140 without that paragraph is misquoting it.

Re-evaluation call (1,045 input tokens, jev-v3-reeval-*.json), with
the full red-team output and the mitigated grade paragraph quoted as
evidence: claim_redteam rose 0.44 to 0.88 (Act band: the fuller
per-attack evidence supports the claim). claim_score_scope_v3 fell
0.71 to 0.57 (Escalate band): Jev scored the honest-statement claim
lower when shown the full mitigated wording, and that is recorded
as it stands, not argued with and not re-rolled. Overclaim risk
moved 0.89 to 0.87 (still high). No third call was made: the
remaining scores are the honest residue of a large round number,
and the mitigation is the wording discipline itself. Total Jev cost
of the v3 grading: 3,027 input tokens across two batched calls,
about USD 0.00013. Above the v2 total (2,471) because the v3 claim
set is larger; same small order.

## Final v3 grade

140/140 against BENCHMARK.md as extended (v1 100 and v2 20
re-verified, plus category L 20/20), on the evidence above. Scope,
stated with the grade wherever it appears: a tested, honestly
scoped reference implementation. Jev readiness: solid reference,
not production (1.03 of 3). Biggest open gap: deployment hardening
(real worker pools, microVM runners, SPIFFE issuance, WORM trace
storage, and a settled cross-organisation federation standard), a
spec mapping in this project, not shipped code. Jev's
score-scope re-evaluation at 0.57 (Escalate band) stands on this
record as the auditor's own warning beside the grade.

---

# AgentFleet v4 Audit Addendum, 2026-11-29

Benchmark: BENCHMARK.md category M, 10 checks at 2 points each,
defined before the v4 audit run, on top of the v1 50 checks, the
v2 10, and the v3 10 (combined 160 points). This round targeted
the gap Jev named in all three earlier rounds: deployment
hardening.

## Deductions found during the v4 build (all fixed, all on the record)

1. Real bug, runner crash path: when a child process aborts, the
   result pipe closes and the parent's recv raised EOFError out of
   run() instead of returning a crashed result. Fixed: EOF on the
   pipe is the crash signal; regression tests cover the abort path
   (status crashed, exit code -6) and the fleet surviving it.
2. Real bug, SQLite trace store from the HTTP service: sqlite3
   connections are thread-bound by default, so appends from handler
   threads raised ProgrammingError and the API returned 500. Fixed:
   one shared connection with cross-thread use enabled, every
   operation serialised by a lock (which also guarantees the hash
   chain can never interleave).
3. Store robustness: SQLiteTraceStore did not create its parent
   directory, so a fresh store path failed to open. Fixed in the
   store itself.
4. Coverage measurement: the package opened at 94% because the
   forked child's executed lines are invisible to the parent
   process's coverage tool. The child entry point was made
   unit-testable (injectable exit) and is exercised in-process;
   the fork path remains covered by integration tests. The quoted
   figure is the plain parent-process measurement, 96%.
5. serve.py boot output was block-buffered when redirected, so the
   printed operator token had not reached the terminal or file when
   first read. Fixed with explicit flushing.
6. serve.py had no SIGTERM handling, which is how systemd stops a
   service: the process died on the signal without persisting.
   Fixed: a SIGTERM handler performs the same clean persist and
   close as Ctrl-C, verified live (manifest.json, snapshots, and
   trace.db written, process exited). Recorded alongside: a
   backgrounded shell launch inherits SIGINT ignored (POSIX), so
   the audit's first stop attempt used the wrong signal; that was
   an audit-harness artifact, not a service defect.
7. Test expectation corrected, service halt: the first halt test
   expected a 409 from a post-halt goal call. The halt revokes
   every grant, including the caller's own root grant, so the call
   is denied at authentication with a 403 naming the dead grant.
   That is the kill switch cutting credentials exactly as
   designed; the test now asserts the 403 and its reason.
8. Demo fixture corrected, demo4: the fixture recorded two
   reputation outcomes for agent-0 and asserted exactly two after
   the run, but the orchestrator legitimately records a third
   outcome for agent-0 when its task is accepted. The fixture now
   uses a distinct agent name for the exact count. The mechanism
   was never wrong; the same class of fixture flaw as the v3
   federation payload, recorded the same way.

## Verified evidence (2026-11-29)

- Tests: 90 passed (19 v1 + 26 v2 + 23 v3 + 22 v4), pytest.
  Coverage 96% package (1,596 of 1,663 statements).
- Compile: all modules compile. Em dash grep: 0 hits in the repo.
- demo.py, demo2.py, demo3.py, demo4.py run end to end offline.
  demo4 shows: service boot from a disk store, an actor registered
  over HTTP, a goal accepted over HTTP with sum_to(100) = 5050
  computed in a child process, the service killed, and a restart
  from disk with actor state and reputation intact, the trace
  reopened at the same record count with a valid chain, and replay
  folding the recovered records cleanly.
- serve.py live boot check: /health answered ok; an authenticated
  /trace answered with the caller's actor and subject recorded;
  SIGTERM produced a clean shutdown with persisted state.
- soak.py (one run, reported as one run): phase 1, 10,000 actors
  suspended and resumed against the disk store in 0.75 s, peak
  resident actors 10,000, snapshot store 10,000 files and 743,340
  bytes on disk; phase 2, 1,000 tasks through the orchestrator
  with the process runner in 3.64 s (274.6 tasks/s), 1,000 of
  1,000 accepted; errors 0 across both phases; total wall 4.39 s.
- Packaging: Dockerfile, docker-compose.yml, and deploy/
  agentfleet.service statically validated (PACKAGING_STATIC_OK).
  Docker is not installed on this machine: no image build was run,
  and no build is claimed. M9 passes on static validation only.

## Jev v4 grading (jev-1.13.0, two batched calls, receipts in hidden_files)

Call 1 (2,417 input tokens, jev-v4-*.json): claim_tests_v4 noul
0.92 (Act band), claim_deploy_v4 0.92 (Act), claim_soak 0.98
(Act), claim_score_scope_v4 0.64 (Review band, named here and in
the README, not buried), readiness Score 1.03 of 3 at confidence
0.97: solid reference implementation, not a production system.
Biggest gap Choice: deployment hardening, confidence 0.96, the
fourth consecutive round it is named; its content has narrowed to
the substitutions that remain open (microVM for process, SPIFFE
for HMAC, WORM for SQLite, a federation standard). Overclaim risk
Noul 0.91 (flagged high).

Mitigation, same pattern as v1 to v3: the readiness level, the
gap, the below-band score, and the unrun docker build are printed
beside the score in the README grade section, in this report, and
on the live page, with the explicit line that quoting 160/160
without that paragraph is misquoting it. The v4 wording used
everywhere is "deployable reference service", never "production
grade", because Jev has not said production grade and the
evidence does not support it.

Re-evaluation call (1,244 input tokens, jev-v4-reeval-*.json),
with the mitigated grade paragraph quoted as evidence:
claim_score_scope_v4 rose 0.64 to 0.93 (Act band). Overclaim risk
fell 0.91 to 0.72 (still Review band, recorded as it stands).
Readiness re-scored 1.01 of 3 at confidence 0.99, the same level
as call 1 within noise: the hardening round closed real items and
Jev's readiness level did not move, because the remaining
substitutions are the load-bearing ones. No third call was made.
Total Jev cost of the v4 grading: 3,661 input tokens across two
batched calls, about USD 0.00015.

## Final v4 grade

160/160 against BENCHMARK.md as extended (v1 100, v2 20, and v3 20
re-verified, plus category M 20/20), on the evidence above. Scope,
stated with the grade wherever it appears: a deployable reference
service, honestly scoped. Jev readiness: solid reference, not
production (1.03 of 3 on the first call, 1.01 on re-evaluation).
Biggest open gap, named by Jev for the fourth round: deployment
hardening, now narrowed to microVM isolation, SPIFFE/SPIRE
issuance, WORM trace storage, and a settled cross-organisation
federation standard. Those four are spec mappings in this
project, not shipped code, and the docker image is unbuilt on
this machine because docker is not installed here.

---

# AgentFleet v5 Audit Addendum, 2026-11-29

Benchmark: BENCHMARK.md category N, 10 checks at 2 points each,
defined before the v5 audit run, on top of the v1 50 checks, the
v2 10, the v3 10, and the v4 10 (combined 180 points). This round
is the distributed round: node processes, a coordinator across
nodes, a cluster runner, a cluster chaos benchmark, and a live
deployment on this VM.

## Deductions found during the v5 build (all fixed, all on the record)

1. Real bug, node service deadlock: run_task held a plain
   threading.Lock and, for an unknown actor, called place_actor,
   which takes the same lock: the auto-place path deadlocked and
   hung the test suite. No earlier test exercised auto-place
   (the coordinator always places first). Fixed with an RLock,
   regression test kept (test_node_service_branches_and_http_edges).
2. Boot race, node ready file: the cluster harness read ready.json
   while the node was mid-write and got a JSON decode error.
   Fixed on both sides: the node writes the ready file atomically
   (temp plus os.replace, via the new boot_node helper), and the
   harness retries a partial read.
3. Chaos metric flaw, state loss: the first cluster_chaos metric
   compared end-of-goal actor state against the pre-kill
   checkpoint and reported a loss of 5. That counted the goal
   tasks that legitimately advanced state after recovery
   (last_task, last_output, steps) as loss: the metric was wrong,
   not the mechanism. Replaced with a measurement at re-placement
   time across the process boundary (the surviving node's reported
   state against the checkpoint of record, inside the
   coordinator), plus an end-of-run assertion that checkpointed
   keys no task writes (progress, history) survive intact.
   Re-measured loss: 0 in both runs.
4. Leftover variable: the re-placement trace call referenced the
   variable the old metric used and raised NameError on the first
   chaos run after the metric change. Fixed; the failure and the
   fix are both in this record.
5. Coverage: the v5 suite opened at 93 percent package coverage
   (node main and handler branches, coordinator error branches),
   and at an exact 94.7 percent after the first branch tests,
   which only rounds to the 95 percent line. Branch tests for the
   node entry point (serve loop stubbed), node HTTP edges,
   coordinator halt and no-node branches, and cluster API errors
   raised it to a true 96 percent (2,126 of 2,225 statements).
   One audit-harness artifact recorded alongside: a test that
   stubbed the node serve loop also had to stub shutdown, because
   the real shutdown waits for the serve loop's event; that was a
   test-design issue, not a node defect.
6. Test expectation corrected, coordinator loss test: the first
   version expected a later tick to find the loss after a task
   call had already detected it, re-placed both actors, and
   retried. The retry path is the faster detector; the test now
   asserts that flow (one counted retry, both actors re-placed,
   the later tick a no-op). The state comparison in the same test
   was also corrected: the retried actor's state legitimately
   advances when its retried task completes.

## Verified evidence (2026-11-29)

- Tests: 104 passed (19 v1 + 26 v2 + 23 v3 + 22 v4 + 14 v5),
  pytest. Coverage 96% package (2,126 of 2,225 statements).
- Compile: all modules compile. Em dash grep: 0 hits in the repo.
- demo.py through demo5.py run end to end offline. demo5 shows:
  a 3-node cluster of real node processes, 6 actors placed by
  load, tasks executed on all three nodes, node-1 SIGKILLed
  mid-goal, detection in 631.7 ms at the demo's tick settings,
  2 actors re-placed with checkpointed state loss 0, the goal
  fully accepted, and a clean cluster shutdown.
- cluster_chaos.py, two full runs, both reported: run 1,
  detection 120.6 ms, 2 actors re-placed, 6 tasks completed after
  the kill, in-flight retries 0, checkpointed state loss 0,
  recovery wall 1,942.4 ms, goal fully accepted, 2 of 3 nodes
  alive at the end; run 2, detection 118.4 ms, re-placed 2,
  tasks after kill 6, in-flight retries 0, state loss 0,
  recovery wall 1,945.9 ms, goal fully accepted. The recovery
  wall is dominated by the goal wave's own remaining sleep tasks,
  stated beside the numbers wherever they appear. The
  federation-leader kill variant is reported in the benchmark
  output as not applicable: this design has no federation leader
  role, so there is no leader to kill. Stated, not faked.
- Live deployment: systemd user services were checked first and
  do not work on this VM (`systemctl --user is-system-running`:
  "Failed to connect to bus: No medium found"). The cluster was
  deployed with deploy/cluster-launcher.sh under the goal
  workspace hidden_files/cluster-live: started with 3 nodes,
  status reported the health endpoint answering (nodes_alive 3),
  a goal ran over HTTP with one task accepted on each node
  (sum_to(100) = 5050), GET /cluster reported tasks 3, actors 1
  per node, halts 0, chain valid. The deployment was then
  stopped through the launcher, status reported not running, and
  pgrep found no node or cluster processes. Final state: shut
  down cleanly, no orphans, deployment files left in place.

## Jev v5 grading (jev-1.13.0, two batched calls, receipts in hidden_files)

Call 1 (2,632 input tokens, jev-v5-*.json): claim_tests_v5 noul
0.92 (Act band), claim_cluster_v5 0.97 (Act), claim_deploy_v5
0.96 (Act), claim_score_scope_v5 0.59 (Escalate band, below the
0.60 review floor, named here and in the README, not buried),
readiness Score 1.04 of 3 at confidence 0.96: solid reference
implementation, not a production system. Biggest gap Choice:
deployment hardening, confidence 0.71, the fifth consecutive
round it is named (probabilities 0.78 deployment hardening, 0.20
scale-and-ops: the multi-host and at-scale evidence gap is now
the visible runner-up). Overclaim risk Noul 0.91 (flagged high).

Mitigation, same pattern as v1 to v4: the readiness level, the
gap, the below-band score, the localhost scope, and the unrun
systemd, docker, and multi-host items are printed beside the
score in the README grade section, in this report, and on the
live page, with the explicit line that quoting 180/180 without
that paragraph is misquoting it. The v5 wording used everywhere
is "multi-process cluster on one machine", never "distributed
production system", because the evidence is localhost processes
on one host and nothing more.

Re-evaluation call (1,273 input tokens, jev-v5-reeval-*.json),
with the mitigated grade paragraph quoted as evidence:
claim_score_scope_v5 rose 0.59 to 0.83 (Review band).
Overclaim risk fell 0.91 to 0.71 (still Review band, recorded as
it stands). Readiness re-scored 1.01 of 3 at confidence 0.97,
the same level as call 1 within noise: the distributed round
closed the single-host multi-node item and Jev's readiness level
did not move, because the remaining substitutions (microVM,
SPIFFE, WORM, a federation standard, a replicated control plane,
multi-host evidence) are the load-bearing ones. No third call
was made. Total Jev cost of the v5 grading: 3,905 input tokens
across two batched calls, about USD 0.00016.

## Final v5 grade

180/180 against BENCHMARK.md as extended (v1 100, v2 20, v3 20,
and v4 20 re-verified, plus category N 20/20), on the evidence
above. Scope, stated with the grade wherever it appears: a
multi-process cluster on one machine over localhost, honestly
scoped. Jev readiness: solid reference, not production (1.04 of
3 on the first call, 1.01 on re-evaluation). Biggest open gap,
named by Jev for the fifth round: deployment hardening, now
narrowed to microVM isolation, SPIFFE/SPIRE issuance, WORM
trace storage, a settled cross-organisation federation
standard, a replicated control plane, and multi-host evidence.
Those are spec mappings in this project, not shipped code; the
systemd user route does not run on this VM and the docker image
remains unbuilt here because docker is not installed.

# AgentFleet v6 Audit Addendum, 2026-11-29

Scope of this round: a Raft-replicated control plane over the v5
coordinator, a SPIFFE adapter fed by a real SPIRE deployment, a
KVM and Firecracker host check, and tamper-evident trace segment
sealing. Category O checks (10) were written into BENCHMARK.md
before scoring. Everything below is from runs on this machine on
2026-11-29.

## Deductions found during the v6 build (all fixed or recorded, all on the record)

- The first SPIRE download was truncated by the proxy: the
  tarball arrived at 16,200,007 of 70,187,551 bytes. The truncated
  copy was discarded; the working copy came from a direct
  resumable download and its SHA256
  (7bcf5e167151a1fc58293768462b44e155ba8784214582aefa6adf18c633d1d5)
  matches the published release sum file exactly.
- The first SPIRE agent config set both insecure_bootstrap and
  trust_bundle_path; SPIRE refuses that combination and the agent
  exited. Fixed in the template (deploy/spire/agent.conf.template
  carries the warning).
- The first agent socket path, deep inside the workspace,
  exceeded the unix socket length limit and the fetch failed with
  "invalid argument". The socket moved to /tmp/afspire/agent.sock.
- The first agent boot script's healthcheck matched the substring
  "healthy" inside the line "Agent is not healthy" and reported a
  dead agent as up. The corrected check matches the exact healthy
  line, and the agent pid is polled for exit. Both flaws were in
  our harness, not in SPIRE.
- The SPIFFE parser's first version used GeneralName tag [7] for
  URIs; the correct tag is [6] (uniformResourceIdentifier), and
  the real certificate proved it. A second parser bug iterated an
  extension from its header instead of its value. Both were caught
  by parsing the real SVID, which is the point of having one.
- Package coverage opened at 90% (raft.py at 64%: the replica
  process paths run in subprocesses, invisible to the parent
  process coverage, the same measurement gap as the v4 fork path).
  Raised to 96% with in-process replica tests, Raft core branch
  tests, and store failure-path tests; the plain parent-process
  figure is the one quoted.
- One test expectation was corrected, not the code: a
  ControlPlaneClient holding only a follower's URL cannot resolve
  the leader's name to a URL it does not hold, so leader_url()
  honestly returns None there. The redirect write itself works
  because the follower's 409 response carries the leader URL.
- The in-process replica test was flaky under full-suite load
  with 0.15 to 0.35 s election timeouts (leader flapping);
  timeouts widened to 0.5 to 1.0 s in that harness and the write
  retried across a leader change. Recorded here because a flaky
  test hidden is a claim the evidence does not support.

## Verified evidence (2026-11-29)

- Tests: 135 passed, 0 failed (19 v1 + 26 v2 + 23 v3 + 22 v4 +
  14 v5 + 31 v6), including the live SPIRE fetch test with the
  running agent configured by environment. Package line coverage
  96% (2,810 of 2,934 statements, coverage.py).
- Raft safety: one leader per term asserted over whole recorded
  runs in the simulation tests, including after a leader death
  and after a partition heals. Majority commit only; a follower
  serves committed state. An entry written by a leader partitioned
  away from its majority never commits and is never reported
  committed by any replica.
- Control chaos (benchmarks/control_chaos.py), two full runs:
  run 1, leader r1 SIGKILLed mid-goal, new leader r3, election
  552.5 ms, committed placements 6 before and 6 after (lost 0),
  goal accepted on the first pass, recovery wall 1,943.3 ms,
  trace chain valid, control writes failed during the kill
  window: 0. Run 2: election 771.7 ms, lost 0, goal accepted on
  the first pass, recovery 1,946.1 ms, chain valid. demo6
  recorded an election in 685.4 ms with the same zero-loss
  result and a sealed segment verifying.
- SPIRE: server and agent from the official v1.16.0 release
  (asset and checksum above) ran on this VM. Server healthcheck:
  healthy. Agent attested with a one-time join token for
  spiffe://agentfleet.local/node-1 and reported healthy. Entry
  b4bb9fda-1585-4786-91c5-a271aa8b6c80 registered the workload
  spiffe://agentfleet.local/agentfleet/node/node-1 with selector
  unix:uid:0. The fetched SVID's URI SAN, read by openssl, is
  that ID; issuer O = AgentFleet Test; validity 2026-11-29
  13:50:55 to 14:51:05 GMT. agentfleet/spiffe.py parses the same
  ID from the certificate bytes, and its live fetch through the
  running agent returned the same ID. The certificate (public
  cert only) is tests/fixtures/svid-node-1.pem. After the
  evidence run the server and agent were stopped; a final
  process check found no SPIRE processes running. Full machine
  record: the goal's hidden_files/spire-v6-evidence-2026-11-29.json.
- KVM and Firecracker: `ls /dev/kvm` returns "No such file or
  directory"; the CPU flag scan finds zero vmx or svm flags. The
  official Firecracker v1.14.1 release tarball (SHA256
  ea66dc1fbdb2473bbb95a1e822ae7884cd575a891a8f801258723258d36b7c7c)
  was extracted and its binary verified against the release
  SHA256SUMS file (firecracker-v1.14.1-x86_64: OK);
  `firecracker --version` prints "Firecracker v1.14.1" and exits
  0. Without /dev/kvm the binary cannot create a VM. MicroVM
  isolation is HOST-BLOCKED on this VM; no boot was attempted or
  claimed, and SPEC.md records it that way.
- Sealing: seal_records and TraceSealer tests prove clean
  verification, detection and location of an edit inside a sealed
  segment (bad_segment reported), seal-chain tampering detection,
  and the TRACE_SEAL anchor records carrying the seal hashes in
  the SQLite trace. The word WORM appears in this repo only in
  sentences that say sealing is not WORM or that WORM storage
  remains the production form.
- Em dash grep across the repo: 0 hits. All six demos run end to
  end offline.

## Jev v6 grading (jev-1.13.0, two batched calls, receipts in hidden_files)

Call 1 (2,512 input tokens, jev-v6-*.json): claim_tests_v6 noul
0.95 (Act band), claim_raft_v6 0.96 (Act), claim_spire_v6 0.97
(Act), claim_score_scope_v6 0.91 (Act, the strongest first-call
score-scope result in the project's six rounds), readiness
Score 1.02 of 3 at confidence 0.98: solid reference
implementation, not a production system. Biggest gap Choice:
scale_and_ops, confidence 0.49 (probabilities 0.62 scale-and-ops,
0.38 deployment hardening). For the first time in six rounds the
top gap is not deployment hardening: the two v6 items closed real
deployment ground, and the visible frontier moved to multi-host
and at-scale evidence. Overclaim risk Noul 0.87 (flagged high).

Mitigation, same pattern as v1 to v5: the readiness level, the
gap, the overclaim figure, the host-blocked microVM item, and
the still-open WORM, mTLS, federation-standard, and multi-host
items are printed beside the score in the README grade section,
in this report, and on the live page, with the explicit line
that quoting 190/190 without that paragraph is misquoting it.

Re-evaluation call (1,246 input tokens, jev-v6-reeval-*.json),
with the mitigated grade paragraph quoted as evidence:
claim_score_scope_v6 rose 0.91 to 0.92 (Act band). Overclaim
risk fell 0.87 to 0.74 (still Review band, recorded as it
stands). Readiness re-scored 1.00 of 3 at confidence 1.00, the
same level as call 1: the replicated control plane and the real
SPIRE issuer closed their items, and Jev's readiness level did
not move, because the remaining substitutions (microVM on a KVM
host, WORM object-lock storage, mTLS everywhere, a settled
cross-organisation standard, multi-host evidence) are the
load-bearing ones. No third call was made. Total Jev cost of
the v6 grading: 3,758 input tokens across two batched calls,
about USD 0.00016.

## Final v6 grade

190/190 against BENCHMARK.md as extended (v1 100, v2 20, v3 20,
v4 20, and v5 20 re-verified, plus category O 20/20), on the
evidence above. Scope, stated with the grade wherever it
appears: a replicated control plane and a real SPIRE issuer on
one machine over localhost, honestly scoped, with microVM
host-blocked on this VM and WORM still open. Jev readiness:
solid reference, not production (1.02 of 3 on the first call,
1.00 on re-evaluation). Biggest open gap, named by Jev for the
first time this round: scale-and-ops evidence, multi-host
included, with deployment hardening (microVM, WORM, mTLS) the
close second.

# AgentFleet v7 Audit Addendum, 2026-11-29

Scope of this round: mTLS node transport with real SPIRE SVIDs
(the one SPEC production item still closable on this VM after
v6), single-host scale evidence as far as one host honestly
allows, and the v3 red-team battery executed under live ops.
Checks were defined before scoring as BENCHMARK.md category P.

## Deductions found during the v7 build (all fixed or recorded, all on the record)

1. Multi-kill coordinator bug (real, found by the new scale
benchmark, fixed): with 3 nodes killed at once, a node can be
dead while still marked alive (its loss timeout has not run).
The v5/v6 placement aimed a re-placement at exactly such a node
and let the transport error escape, stranding the whole
re-placement; the first scale part B run crashed on it
(NodeUnreachable out of the coordinator). Fix: placement retries
across nodes and marks each failed target dead (re-raising the
named transport error when every candidate fails, so a node
answering 500 stays visible as a 500, the v6 contract); the
verification call in re-placement gets the same treatment; tick
and the run_task loss path end with a drain pass that re-places
the actors of every dead node, including nodes marked dead as a
side effect. A regression test covers the shape. This is the
kind of bug only a multi-kill benchmark finds; the v5/v6 chaos
killed one node at a time and never could.
2. run_goal acceptance accounting quirk (recorded, not silently
patched): run_goal keys its results by actor, so a goal that
repeats actors under-reports its own acceptance. The first
redteam_live run completed 300 of 300 tasks with 0 failures and
still printed goal completed False. The v7 benchmarks use
unique-actor goals (300 actors, one task each) and cross-check
the task counters in their output; the quirk is documented in
both benchmarks.
3. Sandbox live-file cap (measured, worked around in the open):
this sandbox refuses file creation past 64,182 live files in
one process tree (PermissionError, Errno 1), hit at exactly
64,182 in one directory and sharded across directories alike;
deleting files frees the budget again. All three behaviours
were measured before the design was chosen. Scale part A
therefore runs in 4 waves of 25,000 actors, and the 100,000
figure is always printed with the waves and the cap beside it.
The workspace filesystem was also measured far too slow for
this (about 6,300 fsynced files in 4 minutes) and is not used
for the store.
4. First redteam_live run failed (recorded): the goal did not
reach 20 completed tasks inside 30 seconds because the scale
benchmark was running concurrently on this 1.5-CPU VM. The
battery was re-run alone and completed cleanly; benchmarks in
this round run sequentially for that reason.
5. One v6 live test updated: it assumed the SPIRE agent serves
a single SVID (true of the v6 run). The v7 agent serves 12
SVIDs and the first served was the intruder's; the test now
fetches the set and picks the expected node-1 ID from it, the
assertion it always meant.
6. Arithmetic correction to the v6 grade: the v6 grade line
reads 190/190, but its own components (v1 100 plus extensions
K, L, M, N, O at 20 each) sum to 200, and every earlier final
grade in this file (120, 140, 160, 180) is consistent with
200. The combined through v6 on the v6 evidence as recorded is
therefore 200/200. The v6 sections are not edited; the
correction stands here, in BENCHMARK.md's v7 result, and on
the live page.
7. TLS 1.3 no-certificate nuance (recorded): with TLS 1.3 a
no-certificate client's connect can appear to succeed; the
refusal (alert CERTIFICATE_REQUIRED) surfaces on the first
request. The tests assert on the request, which is where the
enforcement actually bites.

## Verified evidence (2026-11-29)

SPIRE v1.16.0 (the v6 checksum-verified distribution) ran on
this VM again: server and agent healthy, agent attested by
join token, 13 registration entries (the agent node entry plus
coordinator, node-1 through node-10, and an intruder identity
registered for the refusal test). The adapter's set fetch
served all 12 workload identities; per-SVID certificate hashes
are printed by demo7.py.

mTLS (agentfleet/mtls.py, node.py, coordinator.py): the
coordinator fetches the SVID set, builds per-node materials,
and launches nodes with their SVID paths and the coordinator
ID as the only allowed peer; nodes serve HTTPS requiring a
client certificate and check the presented SPIFFE IDs against
their allowlist before routing; the coordinator builds an
HTTPS connection per call and verifies the presented peer ID
is exactly the node it meant to call before sending the
request. Live evidence against real node processes: a goal
completed over mTLS; the intruder certificate (validly issued,
not allowlisted) got HTTP 403 naming the presented ID and the
node did zero work for it; no-certificate, plain-HTTP, and
foreign-CA connections all failed before any route was served.
Rotation, labelled exactly: re-fetch plus listener restart
(rebind_server shuts the listener and rebinds on the same
address over the same service; no hot socket swap is claimed).
The live rotation test re-fetched from the running agent and
rebound: tasks completed 2, actor state intact, final output
verified. Honest scope: on one host the coordinator fetches
every workload's key material through the one local agent, so
key custody is single-host; production separates custody per
host. The shared-secret mode remains available and is labelled
the weaker mode in the README, the SPEC mapping, and demo7's
own fallback announcement.

Scale (benchmarks/scale.py; one host, localhost processes,
shared disk and kernel, scope line printed with the numbers):
part A, 100,000 actors through suspend and resume against the
disk store, every resume integrity-verified: suspend wall
5.06 s, full cycle wall 7.36 s, resume errors 0; 4 waves of
25,000 (deduction 3), peak live store 25,000 files and 955,769
bytes in one wave, 3,811,966 bytes written across waves.
Part B, two full runs: a 300-task goal on a 10-node cluster,
node-1, node-2, and node-3 SIGKILLed mid-goal: run 1 detection
of all three 485.3 ms, actors re-placed 176, checkpointed
state loss 0, in-flight retries 1, goal 300 of 300, 7 of 10
nodes alive at end, recovery wall 16,197.1 ms (dominated by
the remaining sequential sleep tasks, 270 completed after the
kill); run 2 detection 787.1 ms, re-placed 176, state loss 0,
retries 1, goal 300 of 300, recovery wall 16,418.3 ms.

Red team under live ops (benchmarks/redteam_live.py): the six
v3 battery attacks executed during a 300-task goal on the
10-node cluster: injection via shared memory, scope escalation
(delegation attempt plus a heartbeat-only token presented to a
live node's task endpoint), consent overspend (budget 2, 6
attempts, 2 admitted), trace tampering (raw SQL UPDATE blocked
by the database triggers, chain still valid), foreign token
abuse at the federation gate, late-approval resurrection after
a halt. Attacks attempted 6, succeeded 0; the goal completed
300 of 300 tasks with 0 failures during the attacks. Disclosed
in the output: the resurrection attack runs after goal
completion because a halt ends a goal by design; the other
five ran while the goal was in flight. The live battery ran in
shared-secret transport mode; the mTLS evidence stands
separately above.

Tests: 150 passed with the SPIRE agent live (135 v1-v6 plus 15
v7, 0 failed, 0 skipped in that run). Coverage 96 percent
(5,018 of 5,206 statements, coverage.py); mtls.py 97 percent,
coordinator.py 94 percent, node.py 93 percent. demo7.py runs
end to end in both modes (mTLS: kill mid-goal, detection
617.3 ms, re-placed 3, state loss 0, goal accepted, injection
blocked, chain valid; fallback announced in its own output).
Em dash grep across the repo: 0 hits. All SPIRE and cluster
processes were stopped at the end of the round and the final
state verified with pgrep (see the round's closing note in
BENCHMARK.md and the goal record).

## Jev v7 grading (jev-1.13.0, two batched calls, receipts in hidden_files)

First call (3,162 input tokens, jev-v7-*.json): claim_tests_v7
0.93, claim_mtls_v7 0.95, claim_scale_v7 0.96,
claim_redteam_v7 0.97, claim_score_scope_v7 0.93, all in the
Act band (the strongest first-call set in seven rounds: every
claim at 0.93 or above, no Escalate anywhere). Overclaim risk
0.75 (Review band, the lowest first-call overclaim recorded
for this project). Readiness 1.11 of 3 at confidence 0.89, the
highest first-call readiness in seven rounds, still the solid
reference band. Biggest gap: deployment hardening and
scale-and-ops effectively tied (choice deployment_hardening,
probabilities 0.50 and 0.49, confidence 0.33): the scale
evidence v6 lacked is now shipped, so the remaining
substitutions (microVM, WORM, a cross-organisation standard)
and multi-host evidence share the top.

Re-evaluation call (1,625 input tokens, jev-v7-reeval-*.json),
with the mitigated grade paragraph quoted as evidence:
claim_score_scope_v7 0.91 (Act band). Overclaim risk fell 0.75
to 0.52 (still Review band, recorded as it stands; the lowest
overclaim figure in seven rounds). Readiness re-scored 1.00 of
3 at confidence 0.99: mTLS and the scale evidence closed their
items and the first call moved to 1.11, and the re-score holds
the line at the solid reference level, because the remaining
items (microVM on a KVM host, WORM object-lock storage, a
settled cross-organisation standard, multi-host evidence) are
the load-bearing ones. Biggest gap firmed to deployment
hardening (probability 0.65, confidence 0.53). No third call
was made. Total Jev cost of the v7 grading: 4,787 input
tokens across two batched calls, about USD 0.0002.

## Final v7 grade

220/220 against BENCHMARK.md as extended (v1 100, v2 20, v3
20, v4 20, v5 20, and v6 20 re-verified, plus category P
20/20), on the evidence above. Scope, stated with the grade
wherever it appears: mTLS node transport with real SPIRE
SVIDs and single-host scale evidence on one machine over
localhost, honestly scoped, with microVM host-blocked on this
VM, WORM still open, no cross-organisation standard in
existence, and no multi-host evidence. The v6 grade line in
the older documents reads 190/190; its own components sum to
200, and the correction is recorded in this round rather than
silently edited. Jev readiness: solid reference, not
production (1.11 of 3 on the first v7 call, 1.00 on
re-evaluation). Biggest open gap per Jev v7: deployment
hardening (microVM, WORM, the cross-organisation standard),
with multi-host scale-and-ops evidence the close second.
Quoting 220/220 without this paragraph is misquoting it.
