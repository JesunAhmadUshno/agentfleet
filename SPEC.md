# AgentFleet: Spec and Production Mapping

Status: v1.0, 2026-11-29. Source essay: Katelyn Lesse, "The new set of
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
