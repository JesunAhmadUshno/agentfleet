# AgentFleet Benchmark: 100 points, 50 checks, 2 points each

Defined before the audit run on 2026-11-29. A check passes only on
evidence produced in the audit, never on assertion. Any failed check
is a deduction with a name; the audit fixes deductions and re-runs
until the evidence passes, or the deduction stays on the record.

## A. Source fidelity (10)
A1 Post author, role, date, and URL verified live. A2 Essay full text
read from the primary article, not a summary. A3 Both authors'
identities and employers verified. A4 Comment thread read in full:
40 comments reconciled (36 top-level, 4 replies, 1 duplicate removed).
A5 Engagement counts recorded at capture, with fluctuation noted.

## B. Research depth (10)
B1 40+ cited sources, every URL returned by a search or open tool.
B2 Primary sources separated from secondary synthesis. B3 One primary
source or more per problem, per problem. B4 Substantive criticism
included (Cognition, MAST, Orleans, token-spend effect). B5 Honest
gaps section written, naming what could not be verified.

## C. Identity and access (10)
C1 Attenuation-only delegation, tested. C2 Actor != subject in every
token, tested. C3 Consent budget enforced, tested. C4 Expiry enforced,
tested. C5 Forged and revoked tokens rejected, tested.

## D. Infrastructure (10)
D1 Suspend frees the worker, tested. D2 Resume restores exact state,
tested. D3 Actors exceed workers under backpressure, tested. D4 Idle
reaping to zero compute, tested. D5 Dead actors cannot resume, tested.

## E. Security and isolation (10)
E1 Deny-by-default egress, tested. E2 Credential injected outside the
sandbox only, tested, with a leak guard. E3 Sandbox limits destroy the
sandbox, tested. E4 Tainted memory excluded from the instruction
channel, tested. E5 Instruction blast radius zero with enforcement
on, and full reachable set with it off, tested.

## F. Monitoring and halting (10)
F1 Trace tampering detected by chain verification, tested. F2
Persistence alone never halts, tested at 50 misses. F3 Malice-shaped
combination halts, with an explainable score, tested. F4 Kill switch
kills actors and revokes tokens and grants, tested. F5 Late approval
cannot resurrect a halted run, tested.

## G. Tests and code health (10)
G1 Full test suite passes (19 tests). G2 Line coverage at or above
95% (measured 98%). G3 All modules compile. G4 Demo runs end to end
with no network and no keys. G5 Packaging and CI present
(pyproject.toml, GitHub Actions workflow).

## H. Benchmark honesty (10)
H1 Benchmark reports the median of 5 runs, not a best run. H2
Resident density measured with state integrity checked. H3 Scope of
the numbers stated in the README beside the numbers. H4 No claim
rivals vendor production numbers. H5 Benchmark is one reproducible
command, run in the audit.

## I. Documentation and production mapping (10)
I1 README maps each problem to its module and mechanism. I2 Spec
lists acceptance criteria, each tied to a test. I3 Production mapping
table covers every module. I4 Threat model written, with out-of-scope
named. I5 Open problems section names what nobody has solved.

## J. Hygiene (10)
J1 No em dash character in any repo file (grep, 0 hits). J2 No real
secret in any file (grep scan, only placeholders and guards). J3
Stdlib only: no third-party runtime dependency. J4 SECURITY.md and
LICENSE present. J5 Jev re-evaluation completed and logged, with any
review-band item named, not buried.

## Audit result, 2026-11-29

Round 1 deductions found and fixed: no pyproject or CI (G5), no
LICENSE or SECURITY.md (J4), benchmark reported a single run and a
misleading sequential density figure (H1, H2), coverage at 94% (G2).
Round 2: all 50 checks pass on re-run evidence. Score: 100/100
against this benchmark, with its scope stated in H3 and I5.
Jev grading and re-evaluation: see AUDIT.md.

## K. v2 autonomy extension (20 points, 10 checks, defined 2026-11-29 before the v2 audit run)

K1 Supervisor restarts a crashed actor from its last checkpoint with
exact checkpoint state, tested. K2 A stale heartbeat is treated as a
crash and recovered, tested. K3 Autoscale grows the pool under queue
pressure and shrinks it when drained, tested, and every scale event is
traced. K4 Protective halt fires on malice-shaped behaviour and never
on persistence alone, tested. K5 Policy gate denies by default
(unknown action, no token, expired token), tested, and every decision
is written to the hash-chained trace. K6 Policy gate enforces consent
budget and delegation attenuation, tested. K7 Orchestrator runs a task
DAG in dependency order, retries a failed task on a different agent,
bounds retries, and blocks dependents of a failed task, tested. K8
Orchestrator refuses tainted inputs as instructions, tested. K9
Quorum accepts on agreement, rejects below threshold, and escalates
on disagreement; an escalation halts the run for review, tested. K10
Chaos simulation reports measured results (state loss, injection
uptake, post-revocation successes) and bench2 reports median-of-5 v2
metrics with the model scope stated beside them.

## v2 audit result, 2026-11-29

Deductions found during the v2 build and fixed before scoring: a real
bug in the policy gate (delegate check without an explicit scope
crashed on a frozenset operation, found by a new test), autoscale
originally sized the pool after the queue drained, which hid the
pressure it was meant to react to (fixed: demand is measured before
the drain), package coverage opened at 94.96% (715 of 753 statements),
under the 95% line (fixed with branch tests, re-measured 98%), and a
mislabelled chaos output key (fixed). Final: all 10 K checks pass on
run evidence, and the v1 50 checks were re-verified in the same run
(45 tests total, all passing). Combined score: 120/120 against this
benchmark as extended, scope as stated in H3, I5, and the v2 sections
of the README and AUDIT.md. Jev v2 grading: see AUDIT.md.

## L. v3 learning, market, federation extension (20 points, 10 checks, defined 2026-11-29 before the v3 audit run)

L1 Reputation records evaluator and quorum outcomes per agent and
per skill; the score moves with recorded outcomes, tested. L2
Reputation routing: proven agents receive critical tasks first, new
agents start on low-criticality work, and routing demonstrably
changes after recorded failures, tested. L3 Reputation persists in
actor state through the checkpoint and snapshot path, tested. L4
Task market: best value wins, the winner's budget debits at
allocation, a broke or over-budget agent cannot win, task max cost
is enforced, tested. L5 Predictive supervisor: the period predictor
pre-warms the pool ahead of a predicted spike, pre-warm events are
traced, and bench3 reports prediction hit rate plus workers ready at
spike arrival with prediction on and off on the same scenario. L6
Federation token is attenuated across the border (scope subset,
expiry no later, actor and subject preserved), tested. L7 The
foreign gate denies over-scope requests, and foreign results stay
tainted until home quorum verification accepts them, tested. L8
Trace replay reconstructs state equal to live state at an index, is
deterministic, and fails at the exact tamper point on a tampered
trace, tested. L9 Invariant prover runs 2,000 seeded scenarios over
the five core invariants and reports violations per invariant. L10
Red-team battery runs the six named attacks against a live fleet and
reports successes per attack.

## M. v4 deployment hardening extension (20 points, 10 checks, defined 2026-11-29 before the v4 audit run)

M1 Process runner: agent task code executes in a separate OS
process with resource limits (CPU time and memory via
resource.setrlimit in the child) and no inherited environment
secrets, tested. M2 A wall-clock timeout kills a runaway task and a
crashing task is contained: the fleet survives, the actor is marked
failed, and the supervisor restart path still works, tested. M3
Disk snapshot store: content-addressed files, atomic write via temp
plus rename, and a corrupted snapshot file is detected and rejected
on load, tested. M4 SQLite trace store: append-only enforced by
triggers blocking UPDATE and DELETE, hash chain maintained across
close and reopen, tested. M5 A fleet restarted from disk recovers
actors, reputation records, and the full trace, and replay still
verifies on the recovered records, tested. M6 HTTP service: a goal
runs end to end over the API on an ephemeral port, the fleet halts
over the API, and the server shuts down cleanly, tested. M7 Service
auth: unauthenticated requests are denied, over-scope requests are
denied with named reasons, and every authenticated request records
actor and subject, tested. M8 Key rotation: tokens issued under the
previous key verify during a bounded grace window and fail after
it; tokens under the new key verify throughout; rotation events are
traced, tested. M9 Packaging: Dockerfile (python:3.12-slim,
non-root user, runs serve.py), docker-compose.yml with a named
volume for the store, and a systemd unit under deploy/ are present
and statically valid; a docker build is claimed only if docker
actually ran on this machine. M10 Soak: benchmarks/soak.py runs
10,000 actors through suspend and resume cycles against the disk
store and 1,000 tasks through the orchestrator with the process
runner, and reports wall time, the real error count, peak resident
actors, and snapshot store size on disk, as one long run (not a
median).

## v3 audit result, 2026-11-29

Deductions found during the v3 build and fixed before scoring: the
reputation persistence test failed twice on first run (a sync into
actor state does not survive a resume by itself, because resume
loads the snapshot; the checkpoint is the persistence path, and the
test now follows the real flow: resume, sync, checkpoint, suspend,
resume), a federation test payload flaw (the string "unverified"
contains the substring "verified", so the home quorum's test
verifiers accepted a result meant to be rejected; payload fixed, the
flaw was in the test, not the mechanism), and package coverage
opening at a borderline 95 percent (1,161 of 1,226 statements),
raised to 97 percent (1,188 of 1,226) with branch tests for the new
modules. Final: all 10 L checks pass on run evidence, and the v1 50
checks and v2 10 checks were re-verified in the same run (68 tests
total, all passing). Combined score: 140/140 against this benchmark
as extended, scope as stated in H3, I5, and the v3 sections of the
README and AUDIT.md. Jev v3 grading, including two scores below the
Act band and one re-evaluation score in the Escalate band, recorded
in full: see AUDIT.md.

## v4 audit result, 2026-11-29

Deductions found during the v4 build and fixed before scoring: the
runner's crash path raised EOFError out of the pipe read instead of
returning a crashed result (fixed: EOF on the result pipe is the
crash signal, regression tests kept); the SQLite trace store failed
from HTTP handler threads (sqlite3 connections are thread-bound by
default; fixed with a shared connection under a lock, which also
serialises chain appends); the SQLite store did not create its
parent directory (fixed in the store); a coverage measurement gap
(the forked child's lines are invisible to the parent process's
coverage; the child entry point was made unit-testable and is
exercised in-process, while the fork path is covered by integration
tests; the plain parent-process measurement is the one quoted);
serve.py printed its boot lines unflushed (fixed) and had no SIGTERM
handler (added: clean persist and close, verified live); the halt
test's expectation was corrected (a halt revokes the caller's own
root grant, so a post-halt call is denied at authentication, which
is the kill switch working as designed); and the demo4 fixture
double-counted a reputation outcome the orchestrator legitimately
records (fixture fixed, mechanism unchanged). Final: all 10 M
checks pass on run evidence, and the v1 50, v2 10, and v3 10 checks
were re-verified in the same run (90 tests total, all passing).
Combined score: 160/160 against this benchmark as extended, scope
as stated in H3, I5, and the v4 sections of the README and AUDIT.md.
Docker is not installed on this machine: M9 passes on static
validation only and no image build is claimed anywhere. Jev v4
grading: see AUDIT.md.
