"""AgentFleet: a reference platform solving the four problems Katelyn Lesse
named for multiagent systems (X, 2026-10-26):

1. Infrastructure  - stateful, single-instance, bursty agent workloads
2. Identity        - workload identity, OBO delegation, consent, A2A trust
3. Security        - brain/hands split, sandboxing, egress credential injection,
                     prompt-injection taint that cannot propagate via memory
4. Observability   - hash-chained immutable traces, kill switch, and a
                     persistence-vs-malice classifier

v2 adds the autonomy layer on top: an autonomous supervisor (heartbeat
crash recovery, autoscaling, protective halt), a policy gate in front of
every privileged action, a goal orchestrator (task DAGs with evaluator
loops), and a verification quorum with halt-for-review escalation.
v3 adds reputation-weighted routing with a task market, a predictive
supervisor that pre-warms ahead of spikes, cross-fleet federation with
attenuated tokens and home-side verification, deterministic trace
replay, an invariant prover, and a red-team battery.
v4 is deployment hardening: task code runs in separate OS processes
under resource limits (runner), snapshots and the hash-chained trace
persist on disk (store), the fleet is served over authenticated HTTP
(service, serve.py), and the token issuer rotates its signing key
with a bounded grace window (identity).
v5 is the distributed round: worker nodes as separate OS processes
with their own disk stores (node), a coordinator that places actors
by load, heartbeats node processes, and re-places a dead node's
actors from its authoritative disk checkpoints (coordinator), booted
as one cluster by cluster.py and measured under a mid-goal SIGKILL
by benchmarks/cluster_chaos.py. One machine, localhost, processes
not hosts, and labelled exactly that way.

Stdlib only. Every claim in the README is backed by a test or a benchmark.
"""
__version__ = "5.0.0"
