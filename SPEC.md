# AgentFleet: Spec and Production Mapping

Status: v2.0, 2026-11-29 (v1.0 sections unchanged below the v2 block).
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
