# AgentFleet: Spec and Production Mapping

Status: v5.0, 2026-11-29 (earlier sections unchanged below the v5 block).
Source essay: Katelyn Lesse, "The new set of
problems for engineers to solve" (X, 2026-10-26). Amplified by Addy
Osmani, LinkedIn, 2026-11-29.

## 1. Problem statement

Multiagent systems are moving from human-in-the-loop chat, to long
cloud runs, to orchestrators with subagents, to persistent fleets of
thousands of agents working on research, discovery, and hardware
design. Four engineering problems block that last step. This project
builds one integrated reference platform in which each problem is
solved by an enforceable mechanism, not by a guideline.

## 2. Acceptance criteria (all verified 2026-11-29)

1. Delegation can never widen scope or extend expiry. Test:
   test_attenuation_cannot_widen. PASS.
2. A receiving system can always distinguish agent from human.
   actor != subject in every verified token. PASS.
3. Consent is bounded: expiry plus action budget, revocable, and a
   revoked or exhausted grant fails verification. PASS.
4. Suspend frees the worker and resume restores exact state. PASS.
5. More actors than workers run without loss, by backpressure. PASS.
6. Idle actors are reaped to zero compute. PASS.
7. A sandbox-visible string never contains a real secret; credentials
   are injected by the egress proxy, outside the sandbox, only for an
   allowlisted host and method. PASS.
8. Untrusted content written to shared memory never appears in any
   agent's instruction channel, and its instruction blast radius on
   the agent graph is zero with enforcement on. PASS.
9. Any modification, deletion, or reordering of the trace is detected
   by chain verification. PASS.
10. Persistence alone (any number of allowlist misses) never triggers
    a halt; malice-shaped combinations do, with an explainable score.
    PASS.
11. Halt kills every actor, revokes every token and grant, and seals
    the trace. PASS.
12. Demo runs end to end with no network and no keys. PASS.
Test count: 15 passed (pytest, 2026-11-29). Test 15 covers the
question Eugene Starchak raised in the LinkedIn thread: a halt issued
while an agent waits for approval cannot be undone by that approval
arriving late. The actor is dead, the grant is revoked, both fail.

## 2b. v2 acceptance criteria (all verified 2026-11-29)

13. A crashed actor restarts from its last checkpoint with the exact
    checkpoint state; a stale heartbeat is treated as a crash. Tests:
    test_supervisor_restarts_crashed_actor_with_state,
    test_supervisor_stale_heartbeat_is_a_crash. PASS.
14. The worker pool scales out under queue pressure and back in when
    drained, with demand measured before the queue drains, and every
    scale event traced. Test: test_supervisor_autoscales_out_and_in.
    PASS.
15. Malice-shaped behaviour triggers a protective fleet halt through
    the v1 kill switch; persistence alone never does. Test:
    test_supervisor_protective_halt_on_malice_not_persistence. PASS.
16. Every privileged action (spawn, delegate, egress, memory write)
    passes the policy gate first; unknown actions, missing tokens, and
    expired tokens are denied with a named reason; decisions are
    traced. Tests: test_policy_allows_and_denies_with_reasons,
    test_policy_deny_by_default, test_policy_decisions_are_traced.
    PASS.
17. The policy gate enforces the consent budget and re-checks
    delegation attenuation. Tests:
    test_policy_consent_budget_blocks_when_exhausted,
    test_policy_delegate_widening_denied_and_instruction_taint_denied.
    PASS.
18. A goal decomposes into a task DAG that runs in dependency order;
    a failed evaluation retries on a different agent with bounded
    retries; dependents of a failed task are blocked, never run on an
    unaccepted output. Tests: test_orchestrator_runs_dag_in_dependency_order,
    test_orchestrator_retries_with_different_agent,
    test_orchestrator_bounded_retries_fail_and_block_dependents. PASS.
19. Tainted memory entries never enter a task's instruction context;
    they are visible only as labelled data. Test:
    test_orchestrator_refuses_tainted_instructions. PASS.
20. Output acceptance needs a verification quorum; sharp disagreement
    escalates to halt-for-review and blocks the rest of the run.
    Tests: test_quorum_accepts_on_agreement,
    test_quorum_rejects_below_threshold, test_quorum_disagreement_escalates,
    test_orchestrator_quorum_escalation_halts_run. PASS.
21. Chaos evidence: worker kill mid-run loses zero checkpointed state,
    injection through shared memory has zero instruction uptake, and
    zero actions succeed after a mid-flight consent revocation.
    Evidence: benchmarks/chaos.py output, 2026-11-29. PASS.
Test count after v2: 45 passed (pytest, 2026-11-29). Package line
coverage: 98% (735 of 753 statements, coverage.py).

## 2c. v3 acceptance criteria (all verified 2026-11-29)

22. Reputation is recorded from evaluator and quorum outcomes, per
    agent and per skill, and assignment is reputation weighted:
    proven agents receive critical tasks first, and routing changes
    after recorded failures. Tests:
    test_reputation_score_moves_with_outcomes,
    test_reputation_routing_changes_after_failures,
    test_orchestrator_records_reputation_from_outcomes. PASS.
23. New agents start on low-criticality work while an experienced
    alternative exists, and reputation persists in actor state
    through the checkpoint and snapshot path. Tests:
    test_reputation_new_agents_start_low_criticality,
    test_reputation_persists_in_actor_state. PASS.
24. The task market allocates by best value, debits the winner's
    budget at allocation, and a broke or over-budget agent cannot
    win; task max cost is enforced. Tests:
    test_market_best_value_wins_and_budget_debits,
    test_market_broke_agent_cannot_win,
    test_market_max_cost_and_reputation_weighting,
    test_orchestrator_market_allocation_and_denial. PASS.
25. The predictive supervisor pre-warms the pool ahead of a periodic
    spike; predictions are scored per tick and pre-warms are traced.
    Tests: test_load_predictor_finds_period,
    test_predictive_supervisor_prewarms_spike. Evidence:
    benchmarks/bench3.py (hit rate and on/off spike readiness). PASS.
26. Federation: the foreign token is a strict attenuation of the
    home token (scope subset, expiry no later, actor and subject
    preserved), and the foreign gate denies any scope beyond it.
    Tests: test_federation_attenuation_and_attribution,
    test_federation_gate_denies_over_scope,
    test_federation_expired_and_wrong_fleet_tokens. PASS.
27. Foreign results are tainted data at home until home quorum
    verification accepts them; rejection and escalation leave them
    tainted. Tests:
    test_federation_result_tainted_until_home_verifies,
    test_federation_no_quorum_and_escalation_paths. PASS.
28. Replay: folded trace state equals live state at the index, is
    deterministic, and a tampered trace fails at the tamper point.
    Tests: test_replay_equals_live_state_at_index,
    test_replay_fails_at_tamper_point, test_replay_halt_and_empty.
    PASS.
29. Invariants and red team: the seeded prover reports violations
    per invariant over generated scenarios (2,000 run in the audit,
    0 found), and the red-team battery reports successes per attack
    (6 attempted, 0 succeeded). Tests:
    test_invariants_hold_on_generated_scenarios,
    test_invariant_checks_report_violations_when_broken. Evidence:
    benchmarks/prove.py, benchmarks/redteam.py output. PASS.
Test count after v3: 68 passed (pytest, 2026-11-29). Package line
coverage: 97% (1,188 of 1,226 statements, coverage.py).

## 2d. v4 acceptance criteria (all verified 2026-11-29)

30. Task code executes in a separate OS process with CPU and memory
    limits applied in the child, and secret-shaped environment
    variables are scrubbed before task code runs. Tests:
    test_runner_echo_and_sum, test_runner_scrubs_secret_environment,
    test_runner_memory_limit_contains_allocation,
    test_runner_child_logic_in_process. PASS.
31. A runaway task is killed at the wall-clock timeout and a
    crashing task is contained: the fleet survives, and the
    supervisor restart path restarts the affected actor from its
    checkpoint. Tests: test_runner_timeout_kills_runaway_and_fleet_survives,
    test_runner_crash_contained_and_supervisor_restarts. PASS.
32. Disk snapshots are content-addressed, written atomically, and a
    corrupted snapshot file is detected and rejected on load. Tests:
    test_disk_snapshot_roundtrip_and_content_addressing,
    test_disk_snapshot_corruption_detected,
    test_restore_rejects_corrupted_snapshot. PASS.
33. The SQLite trace store blocks UPDATE and DELETE by trigger,
    and the hash chain continues and verifies across close and
    reopen. Test: test_sqlite_trace_append_only_and_chain_across_reopen.
    PASS.
34. A fleet restarted from disk recovers actors, reputation, and
    the full trace, and replay verifies on the recovered records.
    Tests: test_fleet_restart_from_disk_recovers_everything,
    test_persist_without_reputation_and_dead_actor_restore. Evidence:
    demo4.py output. PASS.
35. The HTTP service runs a goal end to end over the API, halts the
    fleet over the API, and shuts down cleanly; unauthenticated and
    over-scope requests are denied with named reasons, and actor and
    subject are recorded on every authenticated request. Tests:
    test_service_goal_end_to_end_and_halt,
    test_service_auth_denials_have_named_reasons,
    test_service_single_task_and_bad_body,
    test_service_actor_list_bearer_auth_and_persist. Evidence:
    demo4.py and the serve.py boot check. PASS.
36. Key rotation: previous-key tokens verify inside the grace
    window and fail after it; new-key tokens verify throughout;
    rotation events are recorded and traced by the service. Tests:
    test_key_rotation_three_phases,
    test_key_rotation_rejects_unknown_key_and_short_secret,
    test_service_traces_rotation. PASS.
37. Packaging: Dockerfile, docker-compose.yml, and the systemd unit
    are present and statically validated. Docker is not installed on
    this machine, so no image build is claimed. Evidence:
    PACKAGING_STATIC_OK check, 2026-11-29. PASS (static only).
38. Soak: 10,000 actors through suspend and resume against the disk
    store, 1,000 tasks through the orchestrator with the process
    runner, 0 errors, one run reported as one run. Evidence:
    benchmarks/soak.py output, 2026-11-29. PASS.
Test count after v4: 90 passed (pytest, 2026-11-29). Package line
coverage: 96% (1,596 of 1,663 statements, coverage.py).

## 2e. v5 acceptance criteria (all verified 2026-11-29)

39. A worker node is a separate OS process exposing accept-task,
    heartbeat, actor-read, and drain endpoints; a request with a
    missing, forged, or over-scope token is refused with the denial
    reason named and does no work. Tests:
    test_node_refuses_bad_and_missing_tokens,
    test_node_health_needs_no_auth. PASS.
40. Node tasks run through the v4 process runner, results return
    labelled tainted, and every task checkpoints the actor's state
    into the node's own disk store, verified from disk. Tests:
    test_node_accepts_task_and_checkpoints_to_its_own_disk,
    test_node_drain_refuses_new_tasks,
    test_node_service_branches_and_http_edges. PASS.
41. The coordinator places actors by node load, keeps the
    authoritative checkpoint copy of every actor's state, and runs
    a goal across more than one node. Tests:
    test_coordinator_places_by_load_and_runs_tasks,
    test_coordinator_goal_runs_across_nodes. PASS.
42. Node loss is detected by heartbeat timeout and by a failed task
    call; the dead node's actors are re-placed onto surviving nodes
    from the coordinator's checkpoints, the in-flight task is
    retried exactly once and counted, and checkpointed state loss
    measured across the process boundary at re-placement is zero.
    Tests: test_coordinator_replaces_dead_node_actors_without_state_loss,
    test_cluster_killed_node_process_is_replaced. Evidence:
    benchmarks/cluster_chaos.py, two runs. PASS.
43. The coordinator serves GET /cluster as JSON (nodes, actors per
    node, tasks completed, halts) behind platform token auth, read
    by a test from a live cluster booted through the real cluster
    runner; goals and halt run over the same API. Tests:
    test_cluster_status_endpoint_from_live_cluster,
    test_cluster_api_error_branches. PASS.
44. Live deployment on this VM: systemd user services do not work
    here (no user bus, verified), so the cluster is deployed with
    the supervised launcher in deploy/ (pidfile, status command),
    the health endpoint answers, one goal runs through the live
    deployment over HTTP across all three nodes, and the deployment
    is then shut down cleanly with a pgrep check showing no orphan
    processes. Evidence: deployment log in the audit addendum. PASS.
45. Cluster chaos: with a goal running across 3 nodes, one node
    process is SIGKILLed mid-run; detection time, re-placement
    count, tasks completed after the kill, checkpointed state loss,
    in-flight retries, and wall time to full recovery are measured
    and reported for two full runs. The federation-leader variant
    is not applicable (this design has no federation leader role)
    and is stated, not faked. Evidence: benchmarks/cluster_chaos.py
    output, 2026-11-29. PASS.
Test count after v5: 104 passed (pytest, 2026-11-29). Package line
coverage: 96% (2,126 of 2,225 statements, coverage.py).

## 2f. v6 acceptance criteria (all verified 2026-11-29)

46. Raft election safety: no term ever has two leaders, asserted
    over the whole recorded run in the simulation tests and the
    partition-heal test. Tests: test_raft_elects_one_leader_and_
    never_two_per_term, test_raft_election_after_leader_death_
    keeps_one_leader_per_term, test_raft_partition_heals_and_new_
    writes_commit. PASS.
47. Majority commit: an entry commits only when a majority of
    replicas hold it; committed state is readable from a follower.
    Tests: test_raft_commits_on_majority_and_followers_apply,
    test_raft_replica_http_layer_end_to_end. PASS.
48. The durability split, exactly: a committed entry survives the
    leader's death (simulation and process SIGKILL); an entry that
    never reached a majority is never reported committed by any
    replica. Tests: test_raft_committed_entry_survives_leader_
    death, test_raft_uncommitted_entry_is_never_reported_
    committed, test_raft_cluster_processes_commit_redirect_and_
    survive_leader_kill. PASS.
49. Coordinator integration: placements commit through the replica
    set before the coordinator proceeds (fail closed when the
    plane is down), halts and key rotations are recorded as
    committed entries, and a write addressed to a follower follows
    the leader redirect. Tests: test_coordinator_commits_
    placements_and_halt_through_control_plane, test_coordinator_
    fails_closed_when_control_plane_is_down, test_raft_client_
    write_via_follower_only_follows_redirect. PASS.
50. Control chaos: the Raft leader is SIGKILLed mid-goal on the
    v5 cluster under the replicated control plane; election time,
    committed placements lost, goal completion, and trace chain
    validity are measured for two full runs. Evidence:
    benchmarks/control_chaos.py output, 2026-11-29: election
    552.5 ms and 771.7 ms, committed placements lost 0 and 0,
    goal accepted on the first pass in both runs, chain valid.
    PASS.
51. SPIRE issuance: the official SPIRE v1.16.0 server and agent
    (SHA256 verified against the published release sum) run on
    this VM; a workload entry is registered; a real X.509 SVID is
    fetched; agentfleet/spiffe.py parses the SPIFFE ID
    spiffe://agentfleet.local/agentfleet/node/node-1 out of the
    certificate's URI SAN, and the fixture in tests/fixtures/ is
    that fetched certificate (public cert only). Tests:
    test_spiffe_fixture_is_a_real_svid_and_parses,
    test_spiffe_live_fetch_from_running_agent (runs when a live
    agent is configured). Evidence: AUDIT.md v6 addendum. PASS.
52. KVM and Firecracker host check: /dev/kvm is absent, the CPU
    exposes no vmx or svm flags (count 0), and the official
    Firecracker v1.14.1 binary (release SHA256SUMS verified) runs
    only far enough to print its version: it cannot create a VM
    without KVM. MicroVM isolation is therefore HOST-BLOCKED on
    this VM. No boot is claimed. Evidence: AUDIT.md v6 addendum.
    PASS (as an evidence item; the capability stays open).
53. Trace sealing: complete trace segments seal with a segment
    hash, a chain across seals, and the seal anchored into the
    next segment's first record (a TRACE_SEAL record); an edit
    inside a sealed segment is detected and located by segment.
    Labelled tamper-evident sealing everywhere, never WORM.
    Tests: test_seal_records_and_verify_clean, test_seal_detects_
    and_locates_an_edit, test_sealer_anchors_into_sqlite_trace_
    and_verifies, test_verify_seals_detects_chain_and_seal_
    tampering. PASS.
54. demo6.py runs end to end: replica set up, goal placed through
    committed entries, leader SIGKILLed mid-goal, new leader
    elected (685.4 ms in the recorded run), goal completes,
    sealed trace segment verified, chain valid. PASS.

Test count after v6: 135 passed (pytest, 2026-11-29, including the
live SPIRE fetch test with a running agent configured). Package
line coverage: 96% (2,810 of 2,934 statements, coverage.py).

## 3. Reference to production mapping

| Reference (this repo) | Production |
|---|---|
| HMAC short-lived tokens, SPIFFE-style IDs | PARTLY CLOSED in v6: a real SPIRE server and agent issue X.509 SVIDs on the build machine and agentfleet/spiffe.py consumes them as node identity (see the SPIFFE adapter row). CLOSED further in v7: the SVID is now the TLS credential between workloads (see the mTLS row). Production form remains SPIFFE/SPIRE at platform scale |
| Attenuation-only delegation | OAuth 2.0 Token Exchange (RFC 8693) with scope down-scoping, or macaroons with caveats |
| Consent grants with budgets | Policy engine (OPA/Cedar) evaluating per-action policy, human approval service for high-risk scopes |
| Dict snapshot store, actor/worker pool | Google Agent Substrate on GKE (actors to workers, microVM/gVisor snapshots, sub-500 ms resume, 10x density, per Google) or Firecracker snapshot/restore |
| Isolation ladder enum + policy | runsc (gVisor) or Firecracker/Cloud Hypervisor microVMs per worker pool; full VMs for regulated tenants |
| Egress proxy placeholder swap | Agent Substrate gateway / Anthropic Managed Agents egress proxy pattern: vault outside sandbox, credential injected per destination |
| Hash-chained trace store | OTel traces (GenAI semantic conventions) exported to a write-only collector; WORM object storage for audit retention |
| Process runner (v4): OS-process isolation, rlimits, env scrub, timeout kill | CLOSED at process level in v4. Production form remains a microVM (Firecracker) or gVisor sandbox per task: shared-kernel process isolation is stronger than in-process and weaker than a microVM, and is labelled exactly that way |
| Disk snapshot store (v4): content-addressed files, atomic write, verified load | CLOSED at single-machine level in v4. Production form: object storage with versioning and WORM retention for regulated fleets |
| SQLite trace store (v4): append-only triggers, chain across restarts | CLOSED at single-machine level in v4. Production form remains OTel export to WORM storage: SQLite triggers are the strongest stdlib guarantee on one machine, not WORM |
| HTTP service (v4): stdlib http.server, platform-token auth, localhost default | CLOSED as a deployable reference service in v4 (Dockerfile, compose, systemd unit shipped). Production form: TLS termination and a hardened ASGI/framework service behind it, same API and auth semantics |
| Signing-key rotation (v4): kid-tagged tokens, bounded grace window | CLOSED in v4 at HMAC level. Production form is SPIFFE/SPIRE SVID issuance with rotation handled by the SPIRE server; the issuer half of that form now runs locally (v6 SPIRE evidence), the fleet-wide cutover to SVID-only identity is not shipped |
| Federation anchor (v3) | STILL OPEN: a settled cross-organisation standard does not exist; the HMAC anchor remains a reference shape |
| Scored halt classifier | Streaming detection over OTel + egress logs; human-on-call confirmation for irreversible halts in high-stakes fleets |
| Kill switch | Control-plane halt that revokes SVIDs/tokens at the authority and terminates workers; tested by game-day, not just by unit test |
| Supervisor heartbeats, checkpoints, autoscale (v2) | Agent Substrate / Kubernetes-style control loop over real worker pools: liveness probes, snapshot restore, HPA-style scaling on queue depth |
| Policy gate (v2) | OPA or Cedar policy decision point in front of the control plane API; decisions logged to the same audit trace |
| Goal orchestrator (v2) | A durable workflow engine (Temporal-style) running the DAG, with agent harnesses as activities and the same evaluator contract |
| Verification quorum (v2) | Independent grader agents with separate identities and no shared memory with producers; escalation routes to a human review queue |
| Chaos simulation (v2) | Game-day fault injection against staging fleets (worker kills, injection drills, revocation drills) with the same three zero targets |
| Reputation store (v3) | Outcome telemetry from the evaluator/quorum layer feeding a routing policy; the record is fleet data, never an authorisation input |
| Task market (v3) | An internal allocation service pricing tasks against the consent grant's spend budget and the billing meter; reputation weighting becomes a routing policy input |
| Predictive supervisor (v3) | Queue-depth and demand forecasting (seasonal models over real load telemetry) driving pre-scaling of the worker pool |
| Federation (v3) | SPIFFE trust-domain federation: bundle exchange between trust domains, cross-domain SVID verification, foreign results held as untrusted until home verification. No settled standard exists yet; this row is a shape, not a product claim |
| Trace replay (v3) | Replay over the OTel/WORM trace archive for incident reconstruction and auditor time travel |
| Invariant prover (v3) | Property-based testing (Hypothesis-style) in CI over the same five invariants, with shrinking on failure |
| Red-team battery (v3) | Scheduled adversarial game-days against staging fleets, run by a team independent of the platform team |
| Worker node (v5): separate process, own disk store, token-verified node API, v4 runner inside | CLOSED at multi-process single-host level in v5; its transport is mTLS with SPIFFE SVIDs in v7 when SPIRE is available (see the mTLS row), with the shared-secret mode remaining as the labelled weaker mode. Production form: node hosts on separate machines, node-local stores replicated or backed by shared object storage |
| Coordinator (v5): load placement, node heartbeats, loss detection, re-placement from authoritative disk checkpoints | CLOSED at multi-process single-host level in v5; its control plane is replicated in v6 (see the Raft row). Production form: the same split across hosts |
| Raft control plane (v6): 3 replica processes, leader election with terms, majority commit of placements, halts, and rotations; leader SIGKILLed mid-goal in benchmarks/control_chaos.py | CLOSED at multi-process single-host level in v6. Production form: the same protocol across hosts (etcd, Consul, or a Raft library under a hardened service); a shared host failure still takes the whole replica set here, and multi-host evidence remains open |
| SPIFFE adapter (v6): spiffe.py parses the SPIFFE ID from a real SPIRE-issued X.509 SVID and carries it as node identity in the handshake record; deploy/spire/ holds the server and agent configuration that issued it | CLOSED for issuance and consumption on one machine in v6 (join-token attestation, local trust domain agentfleet.local). The adapter also fetches the full SVID set in v7 (fetch_svid_set). Production form: platform attestation instead of join tokens, and SPIFFE trust-domain federation across organisations (still open: no cross-organisation standard exists) |
| mTLS node transport (v7): agentfleet/mtls.py plus the TLS paths in node.py and coordinator.py; nodes and the coordinator fetch X.509 SVIDs through the SPIFFE adapter and serve/consume the cluster API over TLS (stdlib ssl) with mutual authentication, per-call SPIFFE ID allowlist verification on both sides, and rotation as re-fetch plus listener restart | CLOSED at multi-process single-host level in v7, on live evidence: handshake and task execution with real SVIDs against real node processes, a validly issued but unexpected SPIFFE ID refused with the ID named and no work done, no-certificate and plain-HTTP and foreign-CA connections failed, rotation with zero task loss. Production form: the same transport across hosts, with key custody separated per host (here the coordinator fetches every workload's material through the one local agent, disclosed single-host custody), platform attestation, and hot rotation. The shared-secret mode stays available for environments without SPIRE and is labelled the weaker mode |
| Trace segment sealing (v6): segment hashes chained across seals, each seal anchored into the next segment's first trace record; edits in sealed segments detected and located | Tamper-evident sealing, NOT WORM, labelled that way everywhere. Production form remains WORM object storage (S3 Object Lock, GCS retention locks) under the OTel export; true WORM stays OPEN |
| MicroVM isolation | HOST-BLOCKED on the build VM (checked 2026-11-29): /dev/kvm absent, zero vmx/svm CPU flags, the official Firecracker v1.14.1 binary verified and runnable only to its version print. Production form unchanged: Firecracker or gVisor per task on a KVM host. No boot is claimed |
| Cluster deployment (v5): cluster.py plus the supervised launcher in deploy/ | CLOSED as a localhost deployment in v5 (systemd user services do not run on this VM; the launcher is the route that worked, and the systemd unit from v4 remains the model where systemd exists). Production form: container orchestration across hosts with the same node/coordinator split |

## 4. Threat model (summary)

Adversaries: (a) untrusted content an agent reads (prompt injection),
(b) untrusted code an agent writes and runs, (c) one compromised agent
attacking peers, (d) a leaked or stolen credential, (e) a runaway
fleet causing cost or external harm.
Out of scope: a compromised control plane or identity authority
(that is the root of trust; it is hardened and audited separately),
and model-level alignment (whether the model's goals are good).

## 5. Non-goals

No LLM calls. No agent framework. AgentFleet is the platform layer
under a harness, the layer Lesse's essay is about.
