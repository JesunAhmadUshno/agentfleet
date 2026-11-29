"""AgentFleet v3 benchmarks. Run: python3 benchmarks/bench3.py
Median of 5 runs, this machine, same rule as bench.py and bench2.py:
measured, not asserted, scope stated with the numbers.

Three v3 measurements:

1. Predictive supervisor, prediction ON vs OFF, same scenario both
   ways: a repeating demand pattern [2, 2, 2, 14] actors per tick
   over 12 ticks (a quiet fleet with a periodic spike). Reported:
   prediction hit rate (a prediction hits when the predicted demand
   covers the demand that actually arrived), workers ready at spike
   arrival (the pool size before the spike tick runs: the pre-warm
   benefit), and spike tick latency both ways.
2. Federation round trip: handshake, attenuated delegation, foreign
   execution, home quorum verification of the returned result.
3. Trace replay: folding a generated hash-chained trace back into
   fleet state, records per second.

Scope: in-process dict state throughout, as in v1 and v2. The
predictor is a period matcher over tick demand counts, not a learned
forecasting model; the federation anchor is a shared HMAC secret
standing in for a cross-signed federation CA. The numbers validate
the v3 mechanisms at reference level.
"""
import sys, time, statistics
sys.path.insert(0, ".")
from agentfleet.scheduler import Scheduler
from agentfleet.observability import TraceStore
from agentfleet.supervisor import Supervisor, SupervisorConfig
from agentfleet.identity import IdentityAuthority
from agentfleet.federation import FederationAnchor, FederationSession
from agentfleet.taint import SharedMemory
from agentfleet.quorum import Quorum
from agentfleet.replay import replay

SECRET = b"b" * 32
PATTERN = [2, 2, 2, 14] * 3

def prediction_scenario(predictive: bool):
    hit_rates, ready_at_spike, spike_latencies = [], [], []
    for _ in range(5):
        s = Scheduler(max_workers=1)
        sup = Supervisor(s, TraceStore(SECRET), config=SupervisorConfig(
            heartbeat_timeout=10_000, min_workers=1, max_workers=16,
            actors_per_worker=2, predictive=predictive))
        n = 0
        for tick_i, demand in enumerate(PATTERN):
            if demand == 14:
                ready_at_spike.append(s.max_workers)
            for _ in range(demand):
                aid = f"a{n}"; n += 1
                s.create_actor(aid)
                sup.submit(aid)
            t0 = time.perf_counter()
            sup.tick(now=1000.0 + tick_i)
            if demand == 14:
                spike_latencies.append((time.perf_counter() - t0) * 1000)
            for a in list(s.actors.values()):
                if a.status.value == "running":
                    s.suspend(a.actor_id)
        hit_rates.append(sup.prediction_hit_rate())
    return {"hit_rate": statistics.median(hit_rates),
            "workers_ready_at_spike": int(statistics.median(ready_at_spike)),
            "spike_tick_latency_ms": round(statistics.median(spike_latencies), 3)}

def federation_roundtrip():
    vals = []
    for _ in range(5):
        auth = IdentityAuthority(SECRET)
        g = auth.grant_consent("human", ["read", "write"], ttl=3600, max_actions=100000)
        tok = auth.issue("orchestrator", "human", ["read", "write"], grant=g)
        anchor = FederationAnchor(SECRET)
        q = Quorum([lambda o: 0.9, lambda o: 0.85, lambda o: 0.8])
        t0 = time.perf_counter()
        for i in range(200):
            sess = FederationSession("home", "foreign", anchor, tok, SharedMemory(), q)
            sess.handshake(["read"], ttl=60)
            ran, res = sess.delegate("read", lambda: "foreign result (verified)")
            out = sess.receive_and_verify(f"r{i}", res)
            assert ran and out["accepted"]
        vals.append((time.perf_counter() - t0) * 1000 / 200)
    return statistics.median(vals)

def replay_speed():
    s = Scheduler(max_workers=8)
    traces = TraceStore(SECRET)
    sup = Supervisor(s, traces, config=SupervisorConfig(heartbeat_timeout=10_000))
    for i in range(100):
        s.create_actor(f"a{i}", state={"step": i})
        s.resume(f"a{i}")
        sup.checkpoint(f"a{i}")
    for i in range(100):
        sup.crash(f"a{i}")
    sup.tick()
    records = traces.records()
    vals = []
    for _ in range(5):
        t0 = time.perf_counter()
        replay(records)
        vals.append(len(records) / (time.perf_counter() - t0))
    return len(records), statistics.median(vals)

if __name__ == "__main__":
    on = prediction_scenario(True)
    off = prediction_scenario(False)
    print(f"predictive supervisor ON:  hit rate {on['hit_rate']:.3f}, workers ready at spike "
          f"{on['workers_ready_at_spike']}, spike tick latency {on['spike_tick_latency_ms']} ms (median of 5)")
    print(f"predictive supervisor OFF: hit rate {off['hit_rate']:.3f}, workers ready at spike "
          f"{off['workers_ready_at_spike']}, spike tick latency {off['spike_tick_latency_ms']} ms (median of 5)")
    fed = federation_roundtrip()
    print(f"federation round trip: {fed:.4f} ms per delegated subtask "
          f"(handshake + gate + execute + home quorum verify, 200 per run, median of 5)")
    n, rps = replay_speed()
    print(f"trace replay: {n} records folded at {rps:.0f} records/s (median of 5)")
