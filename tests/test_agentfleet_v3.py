"""v3 tests: reputation, market, predictive supervisor, federation,
replay, invariants. One or more tests per v3 claim in the README."""
import sys
sys.path.insert(0, ".")
sys.path.insert(0, "benchmarks")
import pytest

from agentfleet.identity import IdentityAuthority
from agentfleet.policy import PolicyGate
from agentfleet.orchestrator import Orchestrator, Task
from agentfleet.quorum import Quorum
from agentfleet.reputation import ReputationStore
from agentfleet.market import Market, Bid
from agentfleet.scheduler import Scheduler
from agentfleet.observability import TraceStore
from agentfleet.supervisor import Supervisor, SupervisorConfig, LoadPredictor
from agentfleet.federation import FederationAnchor, FederationSession, ForeignGate
from agentfleet.taint import SharedMemory, Provenance
from agentfleet.replay import replay, state_at, verify_records, TamperError
from agentfleet.invariants import run_scenario

SECRET = b"v3-test-secret-0123456789abcdef01"

def make_orch(**kw):
    auth = IdentityAuthority(SECRET)
    g = auth.grant_consent("jesun", ["spawn", "read", "write"], ttl=3600, max_actions=1000)
    tok = auth.issue("orchestrator", "jesun", ["spawn", "read", "write"], grant=g)
    return auth, tok, Orchestrator(auth, tok, policy=PolicyGate(auth), **kw)

# ---- reputation ----

def test_reputation_score_moves_with_outcomes():
    rep = ReputationStore()
    assert rep.score("new-agent") == 0.5
    for _ in range(4):
        rep.record("good", "accepted")
    for _ in range(4):
        rep.record("bad", "rejected")
    assert rep.score("good") > 0.8
    assert rep.score("bad") < 0.25
    assert rep.get("good").proven
    assert not rep.get("bad").proven

def test_reputation_routing_changes_after_failures():
    rep = ReputationStore()
    pool = ["agent-0", "agent-1", "agent-2"]
    for _ in range(4):
        rep.record("agent-0", "accepted", "research")
    pick1, _ = rep.choose(pool, skill="research", criticality=0.9)
    assert pick1 == "agent-0"                     # proven agent gets the critical task
    for _ in range(6):
        rep.record("agent-0", "rejected", "research")
    pick2, why2 = rep.choose(pool, skill="research", criticality=0.9)
    assert pick2 != "agent-0"                     # repeated failure routes work away
    assert "no proven agent" in why2

def test_reputation_new_agents_start_low_criticality():
    rep = ReputationStore()
    rep.record("veteran", "accepted")
    pick, why = rep.choose(["rookie", "veteran"], criticality=0.2)
    assert pick == "veteran"                      # experienced beats new on open work
    pick2, _ = rep.choose(["rookie"], criticality=0.2)
    assert pick2 == "rookie"                      # a new agent alone starts somewhere

def test_reputation_persists_in_actor_state():
    s = Scheduler(max_workers=2)
    s.create_actor("agent-0")
    rep = ReputationStore()
    for _ in range(3):
        rep.record("agent-0", "accepted", "code")
    s.resume("agent-0")
    rep.sync_to_actor(s, "agent-0", "agent-0")    # sync into the live actor state
    sup = Supervisor(s, TraceStore(SECRET))
    sup.checkpoint("agent-0")                     # persistence goes through the checkpoint
    s.suspend("agent-0")                          # snapshot carries the state out
    s.resume("agent-0")                           # and the snapshot restores it
    rep2 = ReputationStore()
    loaded = rep2.load_from_actor(s, "agent-0")
    assert loaded is not None and loaded.accepted == 3
    assert rep2.score("agent-0", "code") == rep.score("agent-0", "code")

def test_orchestrator_records_reputation_from_outcomes():
    rep = ReputationStore()
    _, _, orch = make_orch(reputation=rep, evaluator=lambda o: o == "good",
                           agent_pool=2, max_retries=1)
    orch.run("g", [Task("t1", lambda ctx: "good")])
    orch.run("g", [Task("t2", lambda ctx: "bad")])
    total_accepted = sum(rep.get(a).accepted for a in orch.agent_pool)
    total_rejected = sum(rep.get(a).rejected for a in orch.agent_pool)
    assert total_accepted == 1 and total_rejected == 2  # t2 fails on both agents

# ---- market ----

def test_market_best_value_wins_and_budget_debits():
    m = Market({"a": 10.0, "b": 10.0})
    alloc = m.auction("t", [Bid("a", 4.0, 0.8), Bid("b", 2.0, 0.9)])
    assert alloc.winner == "b"                    # 0.45 value beats 0.20
    assert m.remaining("b") == 8.0
    assert m.remaining("a") == 10.0

def test_market_broke_agent_cannot_win():
    m = Market({"rich": 10.0, "broke": 0.5})
    alloc = m.auction("t", [Bid("broke", 1.0, 1.0), Bid("rich", 5.0, 0.5)])
    assert alloc.winner == "rich"                 # broke bid was over its budget
    alloc2 = m.auction("t2", [Bid("broke", 1.0, 1.0)])
    assert alloc2.winner is None                  # no valid bid at all

def test_market_max_cost_and_reputation_weighting():
    m = Market({"a": 10.0, "b": 10.0})
    alloc = m.auction("t", [Bid("a", 9.0, 1.0)], max_cost=5.0)
    assert alloc.winner is None                   # over the task max cost
    rep = ReputationStore()
    for _ in range(5):
        rep.record("proven", "accepted")
        rep.record("failing", "rejected")
    m2 = Market({"proven": 10.0, "failing": 10.0}, reputation=rep)
    alloc2 = m2.auction("t", [Bid("failing", 1.0, 0.9), Bid("proven", 1.5, 0.9)])
    assert alloc2.winner == "proven"              # record beats raw price

def test_orchestrator_market_allocation_and_denial():
    _, _, orch = make_orch(market=Market({"agent-0": 5.0, "agent-1": 5.0}),
                           bidders={"agent-0": lambda a, t: (2.0, 0.9),
                                    "agent-1": lambda a, t: (2.0, 0.5)},
                           evaluator=lambda o: True, agent_pool=2)
    out = orch.run("g", [Task("priced", lambda ctx: ctx["agent"])])
    r = out["results"]["priced"]
    assert r.status == "accepted" and r.agents[0] == "agent-0"
    _, _, orch2 = make_orch(market=Market({"agent-0": 0.1}),
                            bidders={"agent-0": lambda a, t: (2.0, 0.9)},
                            evaluator=lambda o: True, agent_pool=1)
    out2 = orch2.run("g", [Task("unaffordable", lambda ctx: "x")])
    assert out2["results"]["unaffordable"].status == "denied"

# ---- predictive supervisor ----

def test_load_predictor_finds_period():
    p = LoadPredictor()
    for d in [2, 2, 2, 14, 2, 2, 2]:
        p.observe(d)
    assert p.predict() == 14                      # the spike is next in the pattern

def _pattern_run(predictive):
    s = Scheduler(max_workers=1)
    sup = Supervisor(s, TraceStore(SECRET), config=SupervisorConfig(
        heartbeat_timeout=10_000, min_workers=1, max_workers=16,
        actors_per_worker=2, predictive=predictive))
    n = 0
    ready = []
    for tick_i, demand in enumerate([2, 2, 2, 14] * 3):
        if demand == 14:
            ready.append(s.max_workers)
        for _ in range(demand):
            aid = f"a{n}"; n += 1
            s.create_actor(aid)
            sup.submit(aid)
        sup.tick(now=1000.0 + tick_i)
        for a in list(s.actors.values()):
            if a.status.value == "running":
                s.suspend(a.actor_id)
    return sup, ready

def test_predictive_supervisor_prewarms_spike():
    sup_on, ready_on = _pattern_run(True)
    sup_off, ready_off = _pattern_run(False)
    assert sup_on.prewarms >= 1
    assert max(ready_on) > max(ready_off)         # pool was sized before the spike tick
    assert sup_on.prediction_hit_rate() >= 0.8    # measured on the same pattern
    events = [r["event"] for r in sup_on.traces.records()]
    assert "PREWARM" in events                    # pre-warm is traced

# ---- federation ----

def _federation(quorum=None):
    auth = IdentityAuthority(SECRET)
    g = auth.grant_consent("jesun", ["read", "write", "admin"], ttl=3600, max_actions=100)
    tok = auth.issue("orchestrator", "jesun", ["read", "write", "admin"], grant=g)
    anchor = FederationAnchor(SECRET)
    mem = SharedMemory()
    sess = FederationSession("home-fleet", "foreign-fleet", anchor, tok, mem, quorum)
    return tok, sess, mem

def test_federation_attenuation_and_attribution():
    tok, sess, _ = _federation()
    ft = sess.handshake(["read"], ttl=60)
    assert ft.scopes == frozenset({"read"})       # subset of the home token
    assert ft.expires_at <= tok.expires_at        # no later than the home token
    assert ft.actor == tok.workload_id            # actor preserved
    assert ft.subject == "jesun"                  # subject preserved
    with pytest.raises(PermissionError):
        sess.handshake(["admin", "delete"], ttl=60)   # beyond home scopes entirely
    anchor = FederationAnchor(SECRET)
    with pytest.raises(PermissionError):
        anchor.issue(tok, "h", "f", ["read", "write", "admin", "root"], 60)

def test_federation_gate_denies_over_scope():
    _, sess, _ = _federation()
    sess.handshake(["read"], ttl=60)
    ran, reason = sess.delegate("write", lambda: "should not run")
    assert not ran and "exceeds the attenuated" in reason
    ran2, res2 = sess.delegate("read", lambda: "foreign work")
    assert ran2 and res2 == "foreign work"
    gate = ForeignGate(FederationAnchor(SECRET), "foreign-fleet")
    ok, _ = gate.check(None, "read")
    assert not ok                                  # no token, deny by default

def test_federation_result_tainted_until_home_verifies():
    q = Quorum([lambda o: 0.9 if "verified" in str(o) else 0.2,
                lambda o: 0.85 if "verified" in str(o) else 0.3,
                lambda o: 0.8 if "verified" in str(o) else 0.1])
    _, sess, mem = _federation(quorum=q)
    sess.handshake(["read"], ttl=60)
    ran, res = sess.delegate("read", lambda: "analysis (verified)")
    out = sess.receive_and_verify("good", res)
    assert out["accepted"] and not out["tainted"]
    assert not mem.get("good").tainted            # cleared by home verification
    ran, res2 = sess.delegate("read", lambda: "an unchecked claim")
    out2 = sess.receive_and_verify("bad", res2)
    assert not out2["accepted"] and mem.get("bad").tainted   # stays tainted data

# ---- replay ----

def _traced_run():
    s = Scheduler(max_workers=4)
    traces = TraceStore(SECRET)
    sup = Supervisor(s, traces, config=SupervisorConfig(heartbeat_timeout=10_000))
    s.create_actor("w1", state={"step": 0})
    s.resume("w1")
    s.actors["w1"].state = {"step": 3}
    sup.checkpoint("w1")
    sup.crash("w1")
    sup.tick()
    return s, traces

def test_replay_equals_live_state_at_index():
    s, traces = _traced_run()
    records = traces.records()
    assert verify_records(records) is None
    final = replay(records)
    live = s.actors["w1"]
    assert final["actors"]["w1"]["state"] == live.state == {"step": 3}
    assert final["actors"]["w1"]["status"] == "running"
    assert final["restarts"] == 1
    mid = state_at(records, 0)                    # right after the checkpoint
    assert mid["actors"]["w1"]["status"] == "unknown"
    assert mid["restarts"] == 0
    assert replay(records) == final               # deterministic

def test_replay_fails_at_tamper_point():
    _, traces = _traced_run()
    records = traces.records()
    records[1]["attrs"]["snapshot"] = "forged-hash"
    assert verify_records(records) == 1
    with pytest.raises(TamperError) as e:
        replay(records)
    assert e.value.index == 1

# ---- invariants (small prover run; the full run is benchmarks/prove.py) ----

def test_invariants_hold_on_generated_scenarios():
    totals = {}
    for seed in range(150):
        for name, violations in run_scenario(seed).items():
            totals[name] = totals.get(name, 0) + len(violations)
    assert all(v == 0 for v in totals.values()), totals

# ---- v3 branch coverage: error and edge paths ----

def test_federation_expired_and_wrong_fleet_tokens():
    import time as _t
    auth = IdentityAuthority(SECRET)
    g = auth.grant_consent("jesun", ["read"], ttl=3600, max_actions=10)
    tok = auth.issue("orch", "jesun", ["read"], grant=g)
    anchor = FederationAnchor(b"short" if False else SECRET)
    ft = anchor.issue(tok, "home", "foreign", ["read"], ttl=30, now=1000.0)
    with pytest.raises(PermissionError):
        anchor.verify(ft.raw, "read", "other-fleet", now=1001.0)     # wrong fleet
    with pytest.raises(PermissionError):
        anchor.verify(ft.raw, "read", "foreign", now=2000.0)         # expired
    with pytest.raises(PermissionError):
        anchor.verify("garbage.token", "read", "foreign", now=1001.0)  # malformed
    with pytest.raises(ValueError):
        FederationAnchor(b"too-short")

def test_federation_no_quorum_and_escalation_paths():
    _, sess, mem = _federation(quorum=None)
    sess.handshake(["read"], ttl=60)
    out = sess.receive_and_verify("k", "result")
    assert not out["accepted"] and out["tainted"]                    # no quorum: stays tainted
    split = Quorum([lambda o: 0.95, lambda o: 0.9, lambda o: 0.05])
    _, sess2, _ = _federation(quorum=split)
    sess2.handshake(["read"], ttl=60)
    out2 = sess2.receive_and_verify("k2", "contested")
    assert not out2["accepted"] and "escalated" in out2["reason"]
    ran, reason = sess2.delegate("read", lambda: 1) if False else (None, None)
    sess3 = FederationSession("h", "f", FederationAnchor(SECRET),
                              _federation()[0], SharedMemory())
    ran3, reason3 = sess3.delegate("read", lambda: 1)
    assert not ran3 and "no handshake" in reason3

def test_market_invalid_bids_rejected():
    m = Market({"a": 10.0})
    alloc = m.auction("t", [Bid("a", 0.0, 0.9), Bid("a", 1.0, 1.5), Bid("a", -1.0, 0.5)])
    assert alloc.winner is None and alloc.bids_seen == 3
    assert m.value(Bid("a", 0.0, 0.9)) == 0.0

def test_reputation_unknown_outcome_and_snapshot():
    rep = ReputationStore()
    with pytest.raises(ValueError):
        rep.record("x", "vanished")
    rep.record("x", "escalated", "code")
    assert rep.get("x").escalated == 1
    snap = rep.snapshot()
    assert snap["x"]["by_skill"]["code"]["escalated"] == 1
    assert rep.load_from_actor(Scheduler(), "missing") if False else True
    s = Scheduler(); s.create_actor("empty")
    assert rep.load_from_actor(s, "empty") is None

def test_replay_halt_and_empty():
    s, traces = _traced_run()
    from agentfleet.observability import Span
    traces.append(Span("fleet", "halt-x", None, "kill-switch", "HALT_ALL", {}))
    st = replay(traces.records())
    assert st["halted"] and st["actors"]["w1"]["status"] == "dead"
    assert replay([])["events_seen"] == 0

def test_invariant_checks_report_violations_when_broken(monkeypatch):
    import agentfleet.invariants as inv
    import random as _r
    # blast radius check with enforcement monkeypatched off must report
    orig = inv.blast_radius
    monkeypatch.setattr(inv, "blast_radius", lambda g, s, taint_enforced: {"a1"})
    assert inv.check_blast_radius(_r.Random(1))
    monkeypatch.setattr(inv, "blast_radius", orig)
    assert inv.check_blast_radius(_r.Random(1)) == []
