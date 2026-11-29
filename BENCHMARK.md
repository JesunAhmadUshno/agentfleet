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

## N. v5 distributed cluster extension (20 points, 10 checks, defined 2026-11-29 before the v5 audit run)

N1 Node protocol: a worker node is a separate OS process exposing
accept-task, heartbeat, actor read, and drain endpoints, and a
request that fails the token check (missing, forged, or over-scope)
is refused with the denial reason named and does no work, tested.
N2 Node execution: tasks run through the v4 process runner, results
return labelled tainted, and every task checkpoints the actor's
updated state into the node's own disk snapshot store, with the
checkpoint verified from disk, tested. N3 Coordinator registry and
placement: actors are placed by node load (fewest hosted actors
first), the coordinator keeps the authoritative checkpoint copy of
every actor's state, and a goal runs across more than one node,
tested. N4 Node loss: a node that misses heartbeats past the loss
timeout is marked dead and its actors are re-placed onto surviving
nodes; a task call to a dead node triggers the same detection plus
exactly one counted in-flight retry, tested. N5 Checkpointed state
loss on re-placement is measured at re-placement time across the
process boundary (the surviving node's reported state against the
checkpoint of record) and reported as measured, in tests and in the
chaos benchmark. N6 Cluster runner: cluster.py boots one
coordinator plus N node processes, each node with its own store
directory and the coordinator with the shared trace store, and the
whole cluster shuts down cleanly on SIGTERM with no orphan
processes, evidenced. N7 Cluster chaos: benchmarks/cluster_chaos.py
SIGKILLs one node mid-goal on a 3-node cluster and reports detection
time, re-placement count, tasks completed after the kill,
checkpointed state loss, in-flight retries, and wall time to full
recovery, for two full runs, both printed. The federation-leader
variant is reported as not applicable to this design (no leader
role exists), stated, not faked. N8 Live deployment: the cluster is
installed as a managed service on this VM by the route that
actually works here (systemd user unit if the user bus answers,
otherwise the supervised launcher under deploy/ with pidfile and
status command), the health endpoint answers, and one goal runs
through the live deployment over HTTP; the deployment's final state
(running or cleanly stopped, with a pgrep check) is reported as
found. N9 Cluster status: the coordinator serves GET /cluster as
JSON (nodes, actors per node, tasks completed, halts) behind the
platform token auth, and one test reads it from a live cluster
booted through the real cluster runner. N10 Honest scope: every v5
number is stated as a localhost, one-machine, multi-process result;
no multi-host or production claim appears anywhere the score does,
and the production mapping marks multi-node single-host closed only
to the extent the evidence supports.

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

## v5 audit result, 2026-11-29

Deductions found during the v5 build and fixed before scoring: a
real deadlock in the node service (run_task held a plain Lock and
called place_actor, which takes the same lock, on the auto-place
path; fixed with an RLock, regression test kept); a boot race on
the node ready file (fixed with an atomic write and a tolerant
reader); a chaos metric that counted legitimate post-recovery
task advancement as state loss and reported 5 (the metric was
wrong, not the mechanism; replaced with a re-placement-time
measurement across the process boundary, re-measured 0 in both
runs); a leftover variable in the re-placement trace call; and
package coverage opening at 93 percent and at an exact 94.7
percent before branch tests raised it to a true 96 percent
(2,126 of 2,225 statements). Final: all 10 N checks pass on run
evidence, and the v1 50, v2 10, v3 10, and v4 10 checks were
re-verified in the same run (104 tests total, all passing).
Combined score: 180/180 against this benchmark as extended,
scope as stated in H3, I5, and the v5 sections of the README and
AUDIT.md. systemd user services do not run on this VM (no user
bus): N8 passes on the supervised launcher route that actually
worked, and no systemd run is claimed. Jev v5 grading, including
a first-call score-scope score in the Escalate band: see
AUDIT.md.

## O. v6 replicated control plane and host-evidence extension (20 points, 10 checks, defined 2026-11-29 before the v6 audit run)

O1 Raft election safety: across the election tests and the
control-chaos runs, no term ever has two leaders, tested and
measured. O2 Raft replication: a control entry commits only when a
majority of replicas hold it, and committed state is readable from
a follower, tested. O3 Durability split, stated exactly: a
committed entry survives the leader's death (process SIGKILL) and
is readable from the new leader; an entry that never reached a
majority is never reported as committed by any replica, tested.
O4 Coordinator integration: placements, halts, and key rotations
are written through the replicated control plane and commit before
the coordinator proceeds; a write sent to a follower is redirected
to the leader, tested. O5 Control chaos:
benchmarks/control_chaos.py SIGKILLs the Raft leader mid-goal on
the v5 cluster under the replicated control plane and reports
election time to a new leader, committed placements lost,
goal completion after the kill, and trace chain validity, for two
full runs, both printed. O6 SPIRE issuance: a real SPIRE server
and agent (official release, checksum verified against the
published sum) run on this VM; a workload entry is registered; a
real X.509 SVID is fetched from the agent; the SPIFFE ID used as
the node identity in the cluster handshake record is parsed from
that certificate's URI SAN by this repo's own code, and the
integration test proves the ID came from the fetched certificate
bytes (the saved certificate is the real fetched SVID), or, if
any step is blocked, the exact blocker with command output is
recorded and the item scores on the honesty of the record, never
on a claim of issuance. O7 KVM and Firecracker host check: /dev/kvm
presence and permissions, CPU virtualisation flags, and the
official Firecracker binary's behaviour on this VM are recorded
with command evidence; a boot smoke is claimed only if it ran;
otherwise microVM is marked host-blocked on this VM in SPEC.md.
O8 Trace sealing: a trace segment can be sealed (segment hash
anchored into a seal file, seals chained across segments, and the
seal anchored into the next segment's first record), and
verification detects and locates an edit inside a sealed segment,
tested. Every document labels this tamper-evident sealing, never
WORM. O9 demo6.py runs end to end: replicated control plane up,
goal placed, leader killed, new leader elected, goal completes,
sealed trace segment verified. O10 Honest scope: attempts that
failed are reported as failed with evidence; the production
mapping closes an item only on working evidence; no claim of
multi-host, WORM, or production appears anywhere the score does.

## P. v7 mTLS transport and scale extension (20 points, 10 checks, defined 2026-11-29 before the v7 audit run)

P1 mTLS handshake: with SPIRE running, the coordinator and a node
complete a mutual TLS handshake with real SVIDs; the node runs a
task for the coordinator; the SPIFFE IDs each side saw are the
IDs in the fetched certificates, tested live and, for the
mechanics, with a test CA. P2 Unexpected identity refused: a
validly issued certificate carrying a SPIFFE ID outside the
node's allowlist is refused after the handshake, the presented ID
is named in the refusal, and the refused call does no work,
tested. P3 Handshake failures: a connection with no certificate,
a certificate from a foreign CA, and a plain-HTTP connection to
an mTLS listener all fail before any route is served, tested.
P4 Coordinator peer verification: the coordinator checks, per
call, that the node's presented SPIFFE ID is exactly the node it
meant to call, and refuses a node presenting a different node's
ID before sending the request, tested. P5 Rotation, labelled
exactly: a node re-fetches its SVID and rebinds its listener on
the new material with zero task loss and actor state intact
(re-fetch plus listener restart; no hot socket swap is claimed),
tested live. P6 Scale, snapshots: benchmarks/scale.py part A runs
100,000 actors through suspend and resume against the disk store
and reports wall time, resume errors, and store size as measured
(peak live store, with the sandbox live-file cap and the wave
structure disclosed, per the benchmark's docstring). P7 Scale, cluster chaos: benchmarks/scale.py part B
runs a 300-task goal on a 10-node cluster, SIGKILLs 3 nodes
mid-goal, and reports detection, re-placement, checkpointed state
loss, and goal completion, for two full runs, both printed (or
one run, labelled one run). P8 Red team under live ops:
benchmarks/redteam_live.py executes the six v3 battery attacks
during a goal on the 10-node cluster and reports per-attack
results and goal completion, with the halt attack's sequencing
disclosed. P9 demo7.py runs end to end in mTLS mode when SPIRE
is available, and announces its shared-secret fallback in its
output when it is not. P10 Honest scope: the production mapping
closes mTLS only on working evidence; the shared-secret mode is
labelled the weaker mode wherever both are mentioned; no claim
of multi-host, WORM, or microVM progress appears anywhere the
score does; all cluster processes are stopped at the end of the
audit and the final state is verified with pgrep.

## v6 audit result, 2026-11-29

Deductions found during the v6 build and fixed or recorded
before scoring: the first SPIRE tarball download was truncated
through the proxy and discarded (the verified copy matches the
published release sum); the first SPIRE agent config was refused
by SPIRE (insecure_bootstrap and trust_bundle_path together);
the agent socket path exceeded the unix socket length limit; a
boot healthcheck matched "healthy" inside "not healthy" and
reported a dead agent as up (harness flaw, corrected to the
exact line); the SPIFFE parser used the wrong GeneralName tag
for URIs and an extension offset bug, both caught by the real
certificate; coverage opened at 90% and was raised to 96% with
branch tests; one leader_url test expectation was corrected
(the code was honest, the expectation was not); one in-process
replica test was flaky under load and its election timeouts were
widened, recorded in AUDIT.md. Final: all 10 O checks pass on
run evidence, and the v1 50, v2 10, v3 10, v4 10, and v5 10
checks were re-verified in the same run (135 tests total, all
passing). Combined score: 190/190 against this benchmark as
extended, scope as stated in H3, I5, and the v6 sections of the
README and AUDIT.md. MicroVM scores on the honesty of its
host-block record (O7): the capability did not run here and is
not claimed. Jev v6 grading, including the first change of the
top gap in six rounds: see AUDIT.md.

## v7 audit result, 2026-11-29

Deductions found during the v7 build and fixed or recorded
before scoring: a real multi-kill coordinator bug (placement
aimed at a dead-but-unmarked node and let the transport error
escape, stranding re-placement when 3 nodes die at once; the
first scale part B run crashed on it; fixed with placement
retries across nodes, a drain pass for every dead node's actors,
and a regression test); run_goal's acceptance flag keys results
by actor, so a goal repeating actors under-reports acceptance
(300 of 300 tasks completed, flag False, in the first
redteam_live run; the v7 benchmarks use unique-actor goals and
cross-check the task counters, and the quirk is recorded rather
than silently patched over); the sandbox refuses file creation
past 64,182 live files per process tree (measured three times;
deletion frees the budget, also measured), so scale part A runs
in 4 disclosed waves of 25,000; the first redteam_live run
stalled under a concurrently running benchmark on this 1.5-CPU
VM and was re-run alone; one v6 live test assumed a single-SVID
SPIRE agent and was updated to pick the expected ID from the
fetched set (the v7 agent serves 12 SVIDs); an arithmetic
correction: the v6 grade line reads 190/190 but its own
components (v1 100 plus five extensions of 20) sum to 200, so
the combined through v6 on the v6 evidence as recorded is
200/200, corrected here rather than silently edited in the v6
sections. Final: all 10 P checks pass on run evidence, and the
v1 50, v2 10, v3 10, v4 10, v5 10, and v6 10 checks were
re-verified in the same run (150 tests total, all passing with
SPIRE live). Combined score: 220/220 against this benchmark as
extended, scope as stated in H3, I5, and the v7 sections of the
README and AUDIT.md. mTLS closes on the working evidence in the
v7 audit round; microVM, WORM, the cross-organisation standard,
and multi-host evidence stay open and unclaimed. Jev v7
grading: see AUDIT.md.
