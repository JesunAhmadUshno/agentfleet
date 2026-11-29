# AgentFleet: Spec and Production Mapping

Status: v3.0, 2026-11-29 (earlier sections unchanged below the v3 block).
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

## 3. Reference to production mapping

| Reference (this repo) | Production |
|---|---|
| HMAC short-lived tokens, SPIFFE-style IDs | SPIFFE/SPIRE SVIDs (X.509 or JWT), mTLS between workloads |
| Attenuation-only delegation | OAuth 2.0 Token Exchange (RFC 8693) with scope down-scoping, or macaroons with caveats |
| Consent grants with budgets | Policy engine (OPA/Cedar) evaluating per-action policy, human approval service for high-risk scopes |
| Dict snapshot store, actor/worker pool | Google Agent Substrate on GKE (actors to workers, microVM/gVisor snapshots, sub-500 ms resume, 10x density, per Google) or Firecracker snapshot/restore |
| Isolation ladder enum + policy | runsc (gVisor) or Firecracker/Cloud Hypervisor microVMs per worker pool; full VMs for regulated tenants |
| Egress proxy placeholder swap | Agent Substrate gateway / Anthropic Managed Agents egress proxy pattern: vault outside sandbox, credential injected per destination |
| Hash-chained trace store | OTel traces (GenAI semantic conventions) exported to a write-only collector; WORM object storage for audit retention |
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
