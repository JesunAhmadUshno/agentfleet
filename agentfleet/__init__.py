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

Stdlib only. Every claim in the README is backed by a test or a benchmark.
"""
__version__ = "2.0.0"
