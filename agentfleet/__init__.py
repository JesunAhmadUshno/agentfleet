"""AgentFleet: a reference platform solving the four problems Katelyn Lesse
named for multiagent systems (X, 2026-10-26):

1. Infrastructure  - stateful, single-instance, bursty agent workloads
2. Identity        - workload identity, OBO delegation, consent, A2A trust
3. Security        - brain/hands split, sandboxing, egress credential injection,
                     prompt-injection taint that cannot propagate via memory
4. Observability   - hash-chained immutable traces, kill switch, and a
                     persistence-vs-malice classifier

Stdlib only. Every claim in the README is backed by a test or a benchmark.
"""
__version__ = "1.0.0"
