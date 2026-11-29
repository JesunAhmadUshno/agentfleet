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
v6 replicates the control plane (raft): placements, halts, and key
rotations commit through a 3-replica Raft-style consensus group
before the coordinator proceeds, and the leader can be killed
mid-goal without losing a committed entry. Node identity gains a
real issuer: a SPIRE server and agent run on the build machine and
issue X.509 SVIDs, and spiffe.py parses the SPIFFE ID out of the
certificate itself. The trace gains tamper-evident segment sealing
(store): edits inside a sealed segment are detected and located.
Sealing is not WORM, and microVM isolation is host-blocked on the
build VM (no /dev/kvm, no virtualisation flags): both facts are on
the record in AUDIT.md, not smoothed over.

Stdlib only. Every claim in the README is backed by a test or a benchmark.
"""
__version__ = "6.0.0"
