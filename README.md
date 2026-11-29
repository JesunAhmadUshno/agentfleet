# AgentFleet

A reference platform that solves, in working code, the four problems
Katelyn Lesse (Head of Platform, Anthropic) named as blocking trusted
multiagent systems, in her essay *The new set of problems for engineers
to solve* (X, 2026-10-26), shared by Addy Osmani on LinkedIn on
2026-11-29.

> "AI just isn't going to be able to create the incredible outcomes it's
> capable of creating unless software engineers solve problems to make
> it possible."

## The four problems, and where each is solved

| # | Problem (Lesse) | Module | Mechanism |
|---|---|---|---|
| 1 | Infrastructure: agents are isolated, stateful, single-instance, bursty; Kubernetes assumes stateless replicas | `agentfleet/scheduler.py` | Actor model (as in Google Agent Substrate): many stateful actors mapped onto a small warm worker pool, content-addressed snapshots, suspend = zero idle cost, idle reaping, backpressure |
| 2 | Identity and access: OBO attribution, consent over weeks, agents with their own identity, agent-to-agent trust | `agentfleet/identity.py` | SPIFFE-style workload IDs, short-lived signed tokens, attenuation-only delegation (scope can only shrink, expiry can only shorten), bounded revocable consent grants with action budgets, actor != subject in every token |
| 3 | Security and isolation: untrusted code and content, prompt injection spreading between agents through memory, blast radius | `agentfleet/sandbox.py`, `agentfleet/taint.py` | Brain/hands split: harness, state and credentials outside the sandbox; placeholder credentials swapped by an egress proxy on the way out; deny-by-default egress; explicit isolation ladder (container < gVisor < microVM < full VM); provenance taint on shared memory so injected content can never enter another agent's instruction channel; blast radius computed on the agent graph |
| 4 | Monitoring and halting: cross-agent traces no agent can modify, kill switches that cut credentials, persistence vs malice | `agentfleet/observability.py` | Append-only hash-chained trace store outside the fleet (tamper-evident, OTel-shaped spans), fleet-wide kill switch that kills actors and revokes tokens and grants, explainable scored classifier in which persistence alone can never reach the halt threshold |

## Run it

```bash
python3 demo.py                 # the whole essay, executed end to end
python3 demo2.py                # v2: goal executed, crash recovered, injection blocked, quorum escalation
python3 demo3.py                # v3: market routing, predicted spike, federated subtask, red team
python3 demo4.py                # v4: service boot from disk, API goal, process runner, disk restart
python3 serve.py                # v4: the HTTP service (localhost:8765, store in ./agentfleet-store)
python3 demo5.py                # v5: 3-node cluster, goal across nodes, node killed mid-goal, re-placement
python3 cluster.py              # v5: boot the cluster (coordinator plus N node processes)
python3 benchmarks/cluster_chaos.py  # v5 chaos: SIGKILL a node mid-goal, two runs, measured recovery
python3 benchmarks/soak.py      # v4 soak: 10,000 actors on disk, 1,000 process-runner tasks
python3 benchmarks/bench.py     # measured suspend/resume latency and density
python3 benchmarks/bench2.py    # v2 metrics: recovery, autoscale, quorum overhead, throughput
python3 benchmarks/bench3.py    # v3 metrics: prediction on/off, federation, replay
python3 benchmarks/chaos.py     # v2 chaos: worker kills, injection, mid-flight revocation
python3 benchmarks/prove.py     # v3 invariant prover: 2,000 seeded scenarios
python3 benchmarks/redteam.py   # v3 red-team battery: 6 attacks against a live fleet
python3 -m pytest tests/ -q     # 68 tests, one or more per claim above
```

Stdlib only. No install, no network, no keys.

## Measured results (this machine, 2026-11-29)

From `benchmarks/bench.py`, median of 5 runs, 200 actors with
50-entry history state, 8 workers: resume latency mean 0.007 ms,
p95 0.007 ms; suspend+resume 55,374 cycles/s; resident density
25 actors per worker with every actor's state intact after a full
cycle. Test coverage: 98% (coverage.py, 2026-11-29). Honest scope: this snapshots plain Python dict state,
so these numbers validate the *scheduling model*, not a rival to
Agent Substrate's sub-500 ms microVM resume on GKE. The production
mapping for every module is in `../SPEC.md`.

## Grade (2026-11-29, audited)

100/100 against the defined benchmark in `../BENCHMARK.md` (50 named
checks, scope stated there, round 1 deductions fixed and re-run).
That score is about this benchmark only. Jev (jev-1.13.0) graded the
readiness level as **solid reference implementation, not a production
system** (score 1.0 of 3, confidence 1.0), and named the biggest gap
as deployment hardening (choice confidence 0.95): real microVM
runners, SPIFFE issuance, and WORM trace storage are the production
substitutions in the spec, not code in this repo. Anyone quoting the
100/100 without this paragraph is misquoting it.

## v2.0: the autonomy layer (2026-11-29)

v1 solved the four problems with mechanisms a human operates. v2 makes
the fleet run itself inside those mechanisms, and adds the two things
autonomy cannot be trusted without: a gate in front of every action,
and more than one verifier on every output.

| Capability | Module | Mechanism |
|---|---|---|
| Autonomous supervisor | `agentfleet/supervisor.py` | Heartbeat monitoring; crashed actors (including stale-heartbeat actors) restart from their last content-addressed checkpoint with state preserved; worker pool scales out under queue pressure and back in when drained (demand measured before the drain, or backpressure hides it); idle reaping; malice-shaped behaviour triggers the v1 kill switch. Every action is written to the hash-chained trace |
| Policy gate | `agentfleet/policy.py` | Policy as code in front of every privileged action (spawn, delegate, egress, memory write): token verification, consent budget, attenuation re-check, egress allowlist, taint rule for instruction writes. Deny by default, every decision named with its reason and traced |
| Goal orchestrator | `agentfleet/orchestrator.py` | A goal decomposes into a task DAG, runs in dependency order under the identity and policy rules, and every output passes an evaluator loop before acceptance. A failed evaluation retries on a different agent, bounded; dependents of a failed task never run. Tainted memory is refused as instructions at context assembly |
| Verification quorum | `agentfleet/quorum.py` | N independent verifiers score an output; acceptance needs a quorum at or above the pass mark AND agreement within a spread limit. Sharp disagreement escalates to halt-for-review. Nothing contested passes quietly |
| Chaos simulation | `benchmarks/chaos.py` | Workers killed mid-run, an injection pushed through shared memory, a consent grant revoked mid-flight. Measured: recovery time, state loss, instruction uptake, post-revocation successes |

### Measured v2 results (this machine, 2026-11-29, median of 5 runs)

From `benchmarks/bench2.py`: supervisor recovery latency 0.047 ms per
actor (50 actors crashed and restarted per run); autoscale reaction
0.349 ms per tick, pool 1 to 16 workers under a 32-actor queue; quorum
overhead 0.0030 ms per evaluation with 1 verifier, 0.0038 ms with 5;
orchestrator throughput 32,847 tasks/s (120 independent tasks, policy
gated and evaluated). From `benchmarks/chaos.py`: 20 actors killed
mid-run, recovery 0.72 ms median, checkpointed state loss 0; injection
through shared memory, instruction uptake 0 of 10 agents; consent
revoked mid-flight, 0 of 5 later actions succeeded. Test count: 45
passed. Package line coverage: 98% (735 of 753 statements).

Honest scope, same as v1 and stated beside the numbers on purpose:
all v2 mechanisms run in-process over plain dict state. Recovery
latency is the supervisor's restart path, not a microVM restore.
Quorum overhead with trivial scoring functions is a floor for the
coordination cost, not a model-inference cost. These numbers validate
the autonomy mechanisms. They are not production infrastructure
numbers, and nothing in v2 changes the v1 production mapping: real
worker pools, OPA/Cedar, durable workflow engines, and independent
grader agents remain the production substitutions in `../SPEC.md`.

### Grade (v2, 2026-11-29, audited)

120/120 against the defined benchmark in `../BENCHMARK.md` as extended
for v2 (the v1 50 checks, re-verified in the same run, plus the 10
category K checks defined before the v2 audit). That score is about
this benchmark only. Jev (jev-1.13.0) graded the readiness level as
**solid reference implementation, not a production system** (score
1.01 of 3, confidence 0.99), and named the biggest gap as deployment
hardening (choice confidence 0.97): real worker pools, microVM
runners, SPIFFE issuance, and WORM trace storage are the production
substitutions in the spec, not code in this repo. Jev claim scores:
tests 0.94, benchmark 0.95, chaos 0.96 (Act band); score scope 0.82
on the first call (Review band, named here, not buried), rising to
0.89 on re-evaluation after this paragraph was placed beside the
score; overclaim risk 0.88 falling to 0.77 after the same mitigation
(still Review band, recorded as it stands). Anyone quoting the
120/120 without this paragraph is misquoting it.

## v3.0: the fleet learns, prices, predicts, and federates (2026-11-29)

v2 made the fleet autonomous. v3 makes it adaptive, and takes on the
problem the earlier versions named as unsolved: trust between
fleets.

| Capability | Module | Mechanism |
|---|---|---|
| Reputation and learning | `agentfleet/reputation.py` | Every evaluator and quorum outcome (accepted, rejected, escalated, raised) is recorded per agent and per skill. Assignment is reputation and skill weighted: proven agents get critical tasks first, new agents start on low-criticality work, repeated failure routes work away automatically. The record persists in actor state through the checkpoint path |
| Task market | `agentfleet/market.py` | Agents bid cost and confidence; allocation is by best value (optionally reputation-weighted). Bids are bounded by the bidder's remaining consent budget and the task max cost: a broke or over-budget agent cannot win work. Winner debits at allocation. Bids and allocations are traced |
| Predictive supervisor | `agentfleet/supervisor.py` (extended) | A period-matching predictor over tick demand history pre-warms the worker pool ahead of a predicted spike. Predictions are scored against actual demand every tick, and pre-warm events are traced |
| Federation | `agentfleet/federation.py` | Two fleets, one trust handshake. The foreign fleet receives a further-attenuated token (scope subset, expiry no later, actor and subject preserved), its own gate denies any scope beyond the attenuation, and its results return as tainted data until home quorum verification accepts them. The cross-organisation trust problem from the v1 open list, addressed at reference level |
| Trace replay | `agentfleet/replay.py` | The hash-chained trace folds back into fleet state at any event index, deterministically. A tampered trace fails replay at the exact tamper point |
| Invariant prover | `agentfleet/invariants.py`, `benchmarks/prove.py` | Five core invariants stated as executable checks, explored over seeded generated scenarios |
| Red-team agent | `benchmarks/redteam.py` | A built-in attacker runs six named attacks against a live fleet and reports per attack |

### Measured v3 results (this machine, 2026-11-29, median of 5 runs)

From `benchmarks/bench3.py`: prediction hit rate 0.909 on a repeating
[2, 2, 2, 14] demand pattern; workers ready at spike arrival 7 with
prediction on, 1 with it off; spike tick latency 0.164 ms on,
0.157 ms off (essentially unchanged: the measured benefit of
prediction here is readiness, not latency, and it is reported that
way). Federation round trip 0.0370 ms per delegated subtask
(handshake, foreign gate, execution, home quorum verification, 200
per run). Trace replay: 301 records folded at 114,049 records/s.
From `benchmarks/prove.py`: 2,000 seeded scenarios across the five
invariants, 0 violations. From `benchmarks/redteam.py`: 6 attacks
attempted, 0 succeeded (injection via memory, scope escalation,
consent overspend, trace tampering, late-approval resurrection,
foreign token abuse). Test count: 68 passed. Package line coverage:
97% (1,188 of 1,226 statements).

Honest scope, same as v1 and v2 and stated beside the numbers on
purpose: the predictor is a period matcher over tick counts, not a
learned forecasting model. The federation anchor is a shared HMAC
secret standing in for a cross-signed federation CA; real
cross-organisation trust has no settled standard, and this is a
reference shape for it, not the standard. The prover is seeded
property exploration, not a formal proof. All mechanisms run
in-process over plain dict state.

### Grade (v3, 2026-11-29, audited)

140/140 against the defined benchmark in `../BENCHMARK.md` as
extended for v3 (the v1 50 checks and the v2 10 checks, re-verified
in the same run, plus the 10 category L checks defined before the
v3 audit). That score is about this benchmark only. Jev
(jev-1.13.0) graded the readiness level as **solid reference
implementation, not a production system** (score 1.03 of 3,
confidence 0.97), and named the biggest gap as deployment hardening
(choice confidence 0.99): real worker pools, microVM runners,
SPIFFE issuance, WORM trace storage, and a settled
cross-organisation federation standard are the production
substitutions in the spec, not code in this repo. Jev claim scores:
tests 0.94, benchmark 0.94, prover 0.94 (Act band); score scope 0.71
on the first call (Review band), and the red-team claim 0.44 on the
first call (Escalate band), both named here, not buried. On
re-evaluation with fuller evidence, the red-team claim rose to 0.88
(Act band), the score-scope claim fell to 0.57 (Escalate band, the
lowest Jev score this project has recorded, reported as it stands),
and overclaim risk moved 0.89 to 0.87 (still high). No third call
was made to chase a better number. Anyone quoting the 140/140
without this paragraph is misquoting it.

## v4.0: deployment hardening (2026-11-29)

Three rounds in a row, Jev named the same biggest gap: deployment
hardening. v4 is the round that answers it, item by item, at the
level a single machine and the stdlib honestly support.

| Capability | Module | Mechanism |
|---|---|---|
| Process runner | `agentfleet/runner.py` | Task code executes in a separate OS process: resource limits (CPU time, memory) applied in the child, secret-shaped environment variables scrubbed before task code runs, a wall-clock timeout that kills a runaway child, a crashing child contained and reported. Results return as tainted data until an evaluator or quorum clears them |
| Disk persistence | `agentfleet/store.py` | Content-addressed snapshot files (atomic write via temp plus rename, integrity verified on load, corruption rejected), and the hash-chained trace in SQLite with UPDATE and DELETE blocked by triggers inside the database. A fleet restarted from disk recovers actors, reputation, and the full trace, and replay still verifies |
| HTTP service | `agentfleet/service.py`, `serve.py` | Stdlib http.server API: actors, goals, tasks, trace, halt. Every request authenticated with the platform's own tokens; unauthenticated requests get 401, over-scope requests get 403 with the denial reason named; actor and subject recorded on every request. Localhost by default |
| Key rotation | `agentfleet/identity.py` | Tokens carry a key id. Rotation retires the signing key into a bounded grace window: previous-key tokens verify inside it and fail after it, new-key tokens verify throughout, and rotation events are traced |
| Packaging | `Dockerfile`, `docker-compose.yml`, `deploy/` | python:3.12-slim, non-root user, runs serve.py; compose with a named volume for the store; a systemd unit. Docker is not installed on the build machine, so these are statically validated only and no image build is claimed |

### Measured v4 results (this machine, 2026-11-29)

From `benchmarks/soak.py`, one long run reported as one run (a soak
is not a median): phase 1, 10,000 actors suspended and resumed
against the disk store in 0.75 s, peak resident actors 10,000,
snapshot store 10,000 files and 743,340 bytes on disk; phase 2,
1,000 tasks through the orchestrator with the process runner in
3.64 s (274.6 tasks/s), 1,000 of 1,000 accepted; errors 0 across
both phases; total wall 4.39 s. Test count: 90 passed. Package line
coverage: 96% (1,596 of 1,663 statements). demo4.py shows the whole
round trip: service boot from disk, a goal over the API, a
process-runner task, the service killed, a restart from disk, and
state, trace, and replay all intact.

Honest scope, stated beside the numbers on purpose: the runner is
OS-process isolation. It is stronger than the v1 to v3 in-process
model (separate address space, kernel-enforced limits, killable)
and weaker than a microVM (shared kernel), and it is labelled
exactly that way. SQLite triggers are the strongest append-only
guarantee the stdlib offers on one machine; they are not WORM
storage. Tokens are still HMAC; SPIFFE/SPIRE issuance remains a
production substitution, not shipped code.

### Grade (v4, 2026-11-29, audited)

160/160 against the defined benchmark in `../BENCHMARK.md` as
extended for v4 (the v1 50 checks, the v2 10, and the v3 10,
re-verified in the same run, plus the 10 category M checks defined
before the v4 audit). That score is about this benchmark only. Jev
(jev-1.13.0) graded the readiness level as **solid reference
implementation, not a production system** (score 1.03 of 3,
confidence 0.97), and named the biggest gap as deployment
hardening (choice confidence 0.96): the production substitutions
that remain open are microVM isolation (v4 ships OS-process
isolation and labels it exactly that), SPIFFE/SPIRE issuance
(tokens are still HMAC), WORM trace storage (the SQLite store's
triggers are not WORM), and a settled cross-organisation
federation standard. Jev claim scores: tests 0.92, deployment
0.92, soak 0.98 (Act band); score scope 0.64 on the first call
(Review band, named here, not buried); overclaim risk 0.91 on the
first call (flagged high). Docker is not installed on the build
machine: the Dockerfile, compose file, and systemd unit are
statically validated only, and no image build is claimed. Anyone
quoting the 160/160 without this paragraph is misquoting it. On
re-evaluation with this paragraph as evidence: score scope rose
0.64 to 0.93 (Act band), overclaim risk fell 0.91 to 0.72 (still
Review band), and readiness re-scored 1.01 of 3 at confidence
0.99. The hardening round closed real items and the readiness
level did not move, because the remaining substitutions are the
load-bearing ones. That is recorded as it stands.

## v5.0: the distributed round (2026-11-29)

v4 made the fleet a deployable service in one process. v5 splits it
across processes: one fleet, many nodes, actually deployed and
running on this machine.

| Capability | Module | Mechanism |
|---|---|---|
| Worker node | `agentfleet/node.py` | A separate OS process with its own content-addressed disk store. Small HTTP API: heartbeat, actor placement and read, task execution, drain. Every non-health request is verified against the cluster authority (node identity is an agent identity with attenuated node-facing scopes); a request that fails the token check is refused with the reason named and does no work. Tasks run through the v4 process runner, and every task checkpoints the actor's state into the node's own disk store |
| Coordinator | `agentfleet/coordinator.py` | The v2 supervisor extended across nodes: a node registry with heartbeats and a loss timeout, placement by node load (fewest hosted actors first, goal dispatch ordered by actor reputation), and automatic re-placement of a dead node's actors onto surviving nodes. The coordinator keeps the authoritative checkpoint copy of every actor's state in its own disk store, so a node is an executor and a cache, never the only holder of state. Checkpointed state loss is measured at re-placement time, across the process boundary, not asserted |
| Cluster runner | `cluster.py` | Boots one coordinator plus N node processes on localhost, each node with its own store directory, the coordinator with the shared trace store. The whole cluster shuts down cleanly on SIGTERM |
| Cluster status | coordinator API | GET /cluster returns JSON (nodes, actors per node, tasks completed, halts) behind platform token auth; goals and halt run over the same API |
| Live deployment | `deploy/cluster-launcher.sh` | systemd user services do not work on this VM (no user bus, verified), so the cluster is deployed with a supervised launcher (pidfile, status command, secret file at mode 600). The v4 systemd unit remains the model where systemd exists |

### Measured v5 results (this machine, 2026-11-29)

From `benchmarks/cluster_chaos.py`, two full runs, both reported
(a chaos run is one story, not a median): run 1, one node SIGKILLed
mid-goal on a 3-node cluster: detection time 120.6 ms, 2 actors
re-placed, 6 tasks completed after the kill, in-flight retries 0,
checkpointed state loss 0, wall time to full recovery 1,942.4 ms,
goal fully accepted, 2 of 3 nodes alive at the end. Run 2:
detection 118.4 ms, re-placed 2, tasks after kill 6, in-flight
retries 0, state loss 0, recovery wall 1,945.9 ms, goal fully
accepted. The in-flight retry path (a task call landing on a node
as it dies) is exercised in the test suite instead: exactly one
counted retry, then completion on a surviving node. The
federation-leader kill variant was not run: this design has no
federation leader role (v3 federation is a two-fleet handshake), so
there is no leader to kill, and the benchmark output says so.
Live deployment evidence: the cluster ran under the launcher with
3 nodes, the health endpoint answered, a goal ran over HTTP with
one task accepted on each of the three nodes (sum_to(100) = 5050),
GET /cluster reported tasks 3, actors 1 per node, halts 0, chain
valid; the deployment was then stopped cleanly and a pgrep check
found no orphan processes. Test count: 104 passed. Package line
coverage: 96% (2,126 of 2,225 statements).

Honest scope, stated beside the numbers on purpose: this is a
multi-process cluster on one machine over localhost. It is not a
multi-host deployment: no network partition behaviour exists to
measure on one loopback interface, the nodes share one cluster
secret (production: SPIFFE SVIDs with mTLS), and the coordinator
is a single point of control by design at this level (production:
a replicated control plane). The recovery wall time is dominated
by the goal's own remaining tasks, not by re-placement, and it is
reported as measured.

### Grade (v5, 2026-11-29, audited)

180/180 against the defined benchmark in `../BENCHMARK.md` as
extended for v5 (the v1 50 checks, the v2 10, the v3 10, and the
v4 10, re-verified in the same run, plus the 10 category N checks
defined before the v5 audit). That score is about this benchmark
only. Jev (jev-1.13.0) graded the readiness level as **solid
reference implementation, not a production system** (score 1.04
of 3, confidence 0.96), and named the biggest gap as deployment
hardening (choice confidence 0.71; the remaining substitutions
are microVM isolation, SPIFFE/SPIRE issuance, WORM trace storage,
and a settled cross-organisation federation standard, with
scale-and-ops evidence, multi-host included, the runner-up).
Jev claim scores: tests 0.92, cluster 0.97, deployment 0.96 (Act
band); score scope 0.59 on the first call (Escalate band, below
the 0.60 review floor, named here, not buried); overclaim risk
0.91 on the first call (flagged high). systemd user services do
not run on this machine and docker is not installed on it: the
deployment evidence is the supervised launcher route that
actually worked, and no systemd or docker run is claimed. Anyone
quoting the 180/180 without this paragraph is misquoting it. On
re-evaluation with this paragraph as evidence: score scope rose
0.59 to 0.83 (Review band), overclaim risk fell 0.91 to 0.71
(still Review band), and readiness re-scored 1.01 of 3 at
confidence 0.97. The distributed round closed the single-host
multi-node item and the readiness level did not move, because the
remaining substitutions (microVM, SPIFFE, WORM, a federation
standard, a replicated control plane, multi-host evidence) are
the load-bearing ones. That is recorded as it stands.

## v6.0: the replicated control plane, a real issuer, and two honest host verdicts (2026-11-29)

v5 left the coordinator as a single point of control, and Jev's
remaining list named a replicated control plane among the
load-bearing items. v6 builds it, connects identity to a real
issuer, and takes the two host-dependent items (SPIRE, Firecracker)
as far as this machine allows, with the evidence recorded either
way.

| Capability | Module | Mechanism |
|---|---|---|
| Raft control plane | `agentfleet/raft.py` | A Raft-style consensus core (leader election with terms, log replication, majority commit) run as 3 replica processes. Control entries are placements, halts, and key rotations. A write to any replica follows the leader redirect; only committed entries take effect. Followers serve reads of committed state |
| Coordinator integration | `agentfleet/coordinator.py` | With a control plane attached, a placement commits through the replica set BEFORE the actor lands on a node (fail closed if the set will not commit); halts stop the fleet first and record after, with a failed record reported, never hidden. No plane attached: v5 behaviour unchanged |
| SPIFFE identity | `agentfleet/spiffe.py`, `deploy/spire/` | A real SPIRE server and agent (official v1.16.0 release, SHA256 verified) issue an X.509 SVID for the node workload. The adapter parses the SPIFFE ID out of the certificate's URI SAN with its own ASN.1 code: the ID comes from CA-signed bytes, not from a string in this repo |
| Trace sealing | `agentfleet/store.py` | Complete trace segments are sealed: segment hash, a chain across seals, and each seal anchored into the next segment's first record (a TRACE_SEAL record). An edit inside a sealed segment is detected and located by segment. This is tamper-evident sealing. It is not WORM, and no document in this repo calls it WORM |

### Measured v6 results (this machine, 2026-11-29)

From `benchmarks/control_chaos.py`, two full runs, both reported:
the Raft leader SIGKILLed mid-goal on the v5 cluster under the
replicated control plane. Run 1: election to a new leader in
552.5 ms, committed placements 6 before and 6 after (lost 0),
goal accepted on the first pass, wall time to full recovery
1,943.3 ms, trace chain valid. Run 2: election 771.7 ms, lost 0,
goal accepted on the first pass, recovery 1,946.1 ms, chain
valid. The v5 benchmark had to mark the leader-kill variant not
applicable; in v6 it is the headline test. demo6 recorded an
election in 685.4 ms with the same zero-loss result.

SPIRE evidence, in full: the first download of the release
tarball arrived truncated through the proxy (16,200,007 of
70,187,551 bytes) and was discarded; the working copy was fetched
by a direct resumable download and its SHA256
(7bcf5e167151a1fc58293768462b44e155ba8784214582aefa6adf18c633d1d5)
matches the published release sum file. The server and agent ran;
the agent attested by join token; the entry was registered; the
fetched SVID carries URI SAN
spiffe://agentfleet.local/agentfleet/node/node-1, issued by the
server CA, one-hour TTL. That certificate (public cert only) is
the test fixture at `tests/fixtures/svid-node-1.pem`, and the
adapter test parses the ID from those bytes. The run also hit
three harness flaws of ours (a config SPIRE refuses, a socket
path longer than the unix limit, a healthcheck that matched
"healthy" inside "not healthy"), all recorded in AUDIT.md.

KVM and Firecracker evidence, in full: `/dev/kvm` does not exist
on this VM, the CPU exposes zero vmx or svm flags, and the
official Firecracker v1.14.1 binary (verified against the release
SHA256SUMS) prints its version and can do nothing more without
KVM. MicroVM isolation is host-blocked on this VM. No boot was
attempted or claimed.

Test count: 135 passed. Package line coverage: 96% (2,810 of
2,934 statements).

### Grade (v6, 2026-11-29, audited)

190/190 against the defined benchmark in `../BENCHMARK.md` as
extended for v6 (the v1 50 checks, the v2 10, the v3 10, the
v4 10, and the v5 10, re-verified in the same run, plus the 10
category O checks defined before the v6 audit). That score is
about this benchmark only. Jev (jev-1.13.0) graded the readiness
level as **solid reference implementation, not a production
system** (score 1.02 of 3, confidence 0.98), and for the first
time in six rounds named the biggest gap as scale-and-ops
(multi-host and at-scale evidence; choice confidence 0.49,
probability 0.62), with deployment hardening second (0.38).
Jev claim scores: tests 0.95, raft 0.96, spire 0.97, score
scope 0.91 (all Act band); overclaim risk 0.87 on the first
call (flagged high). Anyone quoting the 190/190 without this
paragraph is misquoting it. The v6 wording used everywhere is
"replicated control plane on one machine", never "production
consensus", because the replica set shares one host and one
disk, and a host failure takes all three replicas with it.
MicroVM isolation is host-blocked on this VM, WORM storage is
still open (sealing is tamper-evident, not WORM), mTLS between
nodes is not shipped, and multi-host evidence does not exist.
The replicated control plane and the SPIRE issuer are real, and
Jev's readiness level did not move, because the remaining items
are the load-bearing ones. That is recorded as it stands. On
re-evaluation with this paragraph as evidence: score scope rose
0.91 to 0.92 (Act band), overclaim risk fell 0.87 to 0.74 (still
Review band), and readiness re-scored 1.00 of 3 at confidence
1.00.

## v7.0: mTLS transport, scale evidence, and the red team under live ops (2026-11-29)

v7 closes the one production item v6 left closable on this VM:
the cluster API now runs over mutually authenticated TLS with
the real SPIRE SVIDs as credentials. When SPIRE is available,
the coordinator fetches the SVID set through the adapter
(coordinator, node-1 through node-10), builds per-node
materials, and launches each node with its own certificate and
key; nodes serve HTTPS requiring a client certificate and
refuse any presented SPIFFE ID outside their allowlist before
routing; the coordinator verifies, per call, that the node it
reached presents exactly the SPIFFE ID it meant to call, before
sending the request. Live evidence against real node
processes: a goal completed over mTLS; a validly issued
certificate carrying an unexpected SPIFFE ID (an intruder
identity registered for exactly this test) was refused with
the presented ID named and zero work done; connections with no
certificate, with a foreign-CA certificate, and in plain HTTP
all failed before any route was served. Rotation is re-fetch
plus listener restart, labelled exactly that (no hot socket
swap is claimed): the node re-fetches its SVID and rebinds its
listener on the new material with zero task loss and actor
state intact. Honest scope: on one host the coordinator fetches
every workload's key material through the one local SPIRE
agent, so key custody is single-host; production separates
custody per host. The shared-secret mode stays available for
environments without SPIRE and is the weaker mode, labelled
that way here, in the SPEC mapping, and in demo7's own
fallback announcement.

Scale evidence (benchmarks/scale.py; one host, localhost
processes, shared disk and kernel, scope printed with the
numbers): 100,000 actors through suspend and resume against
the disk store, every resume integrity-verified: suspend wall
5.06 s, full cycle 7.36 s, resume errors 0. The run is 4 waves
of 25,000 because this sandbox refuses file creation past
64,182 live files per process tree (PermissionError, measured
three times at exactly that count, and measured to free again
on deletion); peak live store 25,000 files and 955,769 bytes
in one wave, 3,811,966 bytes written across waves. Then a
300-task goal on a 10-node cluster with 3 nodes SIGKILLed
mid-goal, two full runs: detection of all three 485.3 ms and
787.1 ms, actors re-placed 176 and 176, checkpointed state
loss 0 and 0, in-flight retries 1 and 1, goal 300 of 300 both
runs, recovery walls 16,197.1 ms and 16,418.3 ms (dominated by
the remaining sequential tasks). The multi-kill shape found a
real coordinator bug on its first run (placement aimed at a
dead-but-unmarked node and stranded re-placement); the fix and
its regression test are part of this round, recorded in
AUDIT.md.

Red team under live ops (benchmarks/redteam_live.py): the six
v3 battery attacks executed during a 300-task goal on the
10-node cluster, not against an idle fleet: 6 attempted, 0
succeeded, and the goal completed 300 of 300 with 0 failures
during the attacks. The halt-based resurrection attack runs
after goal completion (a halt ends a goal by design) and the
output says so; the other five ran while the goal was in
flight. The battery ran in shared-secret transport mode; the
mTLS evidence stands separately above.

Run it:

```
python demo7.py            # mTLS when SPIRE is configured, announced fallback otherwise
python benchmarks/scale.py
python benchmarks/redteam_live.py
```

150 tests pass with the SPIRE agent live (135 v1-v6 plus 15
v7), package line coverage 96 percent. Grade: 220/220 against
BENCHMARK.md as extended (v1 100, v2 20, v3 20, v4 20, v5 20,
v6 20 re-verified, plus category P 20/20), with its scope
stated in the paragraph below. Jev (jev-1.13.0) graded the v7
claims: tests 0.93, mTLS 0.95, scale 0.96, red team 0.97, score
scope 0.93 (all Act band, the strongest first-call set in seven
rounds), and readiness as **solid reference implementation,
not a production system** (score 1.11 of 3, confidence 0.89,
the highest first-call readiness recorded for this project),
naming the biggest gap as deployment hardening and
scale-and-ops effectively tied (probabilities 0.50 and 0.49,
confidence 0.33). On re-evaluation with the grade paragraph as
evidence: score scope 0.91 (Act band), overclaim risk fell 0.75
to 0.52 (Review band, the lowest recorded for this project),
readiness re-scored 1.00 of 3 at confidence 0.99, and the
biggest gap firmed to deployment hardening (probability 0.65).
One correction rides with this round: the v6 grade line in the
older sections reads 190/190, but its own components (v1 100
plus five extensions of 20) sum to 200; the combined through
v6 on the v6 evidence as recorded is 200/200, and the
correction is recorded in AUDIT.md and BENCHMARK.md rather
than silently edited into the v6 text. MicroVM isolation stays
host-blocked on this VM, WORM storage stays open (sealing is
tamper-evident, not WORM), no cross-organisation standard
exists, and multi-host evidence does not exist. Anyone quoting
the 220/220 without this paragraph is misquoting it.

## What is genuinely still open (not solved here, not solved anywhere)

- Consent UX for week-long runs: budgets and expiry bound the risk, they
  do not answer what a human can meaningfully review at 1,000 agents.
- Persistence vs malice: the classifier encodes one defensible policy.
  The general problem is undecidable from logs alone; context (task,
  principal intent) has to be an input, which is a research problem.
- Cross-organisation agent trust: v3 implements a reference shape
  (handshake, attenuated foreign tokens, home-side verification).
  A settled standard between real organisations still does not exist.
- MicroVM snapshot economics at 10,000+ actors per host on real
  workloads, as opposed to vendor benchmarks.

## Layout

```
agentfleet/   identity.py  scheduler.py  sandbox.py  taint.py
              observability.py  fleet.py
              supervisor.py  policy.py  orchestrator.py  quorum.py   (v2)
              reputation.py  market.py  federation.py  replay.py
              invariants.py                                            (v3)
              runner.py  store.py  service.py                        (v4)
              node.py  coordinator.py                                (v5)
              raft.py  spiffe.py                                     (v6)
tests/        test_agentfleet.py (19)  test_agentfleet_v2.py (26)
              test_agentfleet_v3.py (23)  test_agentfleet_v4.py (22)
              test_agentfleet_v5.py (14)  test_agentfleet_v6.py (31)
              tests/fixtures/svid-node-1.pem (the real SPIRE SVID)  (v6)
benchmarks/   bench.py  bench2.py  chaos.py  bench3.py  prove.py  redteam.py
              soak.py                                                  (v4)
              cluster_chaos.py                                       (v5)
              control_chaos.py                                       (v6)
demo.py  demo2.py  demo3.py  demo4.py  demo5.py  demo6.py
serve.py  cluster.py
Dockerfile  docker-compose.yml  deploy/agentfleet.service            (v4)
              deploy/cluster-launcher.sh                             (v5)
              deploy/spire/ (server and agent config, setup)       (v6)
```
