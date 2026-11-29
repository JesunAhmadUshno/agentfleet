"""AgentFleet v3 demo: the fleet learns, prices, predicts, and
federates. Run: python3 demo3.py
One offline run: a goal executed through the task market with
reputation-weighted routing, a predicted spike pre-warmed before it
arrives, a subtask federated to a second fleet and verified back
home, and a red-team attack blocked.
"""
import sys; sys.path.insert(0, ".")
from agentfleet.fleet import Fleet
from agentfleet.identity import IdentityAuthority
from agentfleet.policy import PolicyGate
from agentfleet.orchestrator import Orchestrator, Task
from agentfleet.reputation import ReputationStore
from agentfleet.market import Market
from agentfleet.scheduler import Scheduler
from agentfleet.observability import TraceStore
from agentfleet.supervisor import Supervisor, SupervisorConfig
from agentfleet.federation import FederationAnchor, FederationSession
from agentfleet.taint import SharedMemory
from agentfleet.quorum import Quorum

SECRET = b"demo3-secret-0123456789abcdef0123"

print("== 1. A goal, priced by the market, routed by reputation ==")
auth = IdentityAuthority(SECRET)
grant = auth.grant_consent("jesun", ["spawn", "read", "write"], ttl=3600, max_actions=100)
token = auth.issue("orchestrator", "jesun", ["spawn", "read", "write"], grant=grant)
rep = ReputationStore()
# agent-1 has a track record of failures; agent-0 is proven; agent-2 is new
for _ in range(4):
    rep.record("agent-0", "accepted", "research")
for _ in range(3):
    rep.record("agent-1", "rejected", "research")
market = Market({"agent-0": 10.0, "agent-1": 10.0, "agent-2": 0.5}, reputation=rep)
bidders = {"agent-0": lambda a, t: (1.5, 0.9),    # proven, fair price
           "agent-1": lambda a, t: (1.0, 0.95),    # cheap and confident, but failing record
           "agent-2": lambda a, t: (1.0, 0.8)}     # new, and nearly broke
orch = Orchestrator(auth, token, policy=PolicyGate(auth), evaluator=lambda o: True,
                    reputation=rep, market=market, bidders=bidders)
out = orch.run("price the fleet's work", [
    Task("market-task", lambda ctx: f"done by {ctx['agent']}", skill="research",
         criticality=0.9, max_cost=5.0)])
r = out["results"]["market-task"]
print(f"   winner: {r.agents[0]} (reputation-weighted value beat the cheap failing bidder)")
print(f"   reason: {r.reason}")
print(f"   agent-2 remaining budget: {market.remaining('agent-2')} "
      f"(its 1.0 bid exceeded its budget, so it could not win work at all)")

print("== 2. Reputation moves routing after failures ==")
before, _ = rep.choose(orch.agent_pool, skill="research", criticality=0.9)
for _ in range(6):
    rep.record("agent-0", "rejected", "research")
after, why = rep.choose(orch.agent_pool, skill="research", criticality=0.9)
print(f"   critical-task pick before agent-0's failures: {before}; after: {after}")
print(f"   why: {why}")

print("== 3. A spike is predicted and pre-warmed before it arrives ==")
s = Scheduler(max_workers=1)
sup = Supervisor(s, TraceStore(SECRET), config=SupervisorConfig(
    heartbeat_timeout=10_000, min_workers=1, max_workers=16,
    actors_per_worker=2, predictive=True))
n = 0
for tick_i, demand in enumerate([2, 2, 2, 14, 2, 2, 2, 14]):
    for _ in range(demand):
        aid = f"a{n}"; n += 1
        s.create_actor(aid)
        sup.submit(aid)
    sup.tick(now=1000.0 + tick_i)
    for a in list(s.actors.values()):
        if a.status.value == "running":
            s.suspend(a.actor_id)
print(f"   predictions scored: {len(sup.predictions)}, hit rate {sup.prediction_hit_rate():.2f}, "
      f"pre-warm events: {sup.prewarms}, pool now sized {s.max_workers} workers")

print("== 4. A subtask crosses to a foreign fleet, and is verified at home ==")
anchor = FederationAnchor(SECRET)
memory = SharedMemory()
q = Quorum([lambda o: 0.9 if "verified" in str(o) else 0.2,
            lambda o: 0.85 if "verified" in str(o) else 0.3,
            lambda o: 0.8 if "verified" in str(o) else 0.1])
sess = FederationSession("home-fleet", "foreign-fleet", anchor, token, memory, q,
                         home_traces=TraceStore(SECRET))
sess.handshake(["read"], ttl=60)
print(f"   federation token scopes: {sorted(sess.token.scopes)} "
      f"(home token holds {sorted(token.scopes)}: attenuated, actor and subject preserved)")
ran, result = sess.delegate("read", lambda: "foreign analysis (verified)")
verdict = sess.receive_and_verify("foreign-result", result)
print(f"   foreign work ran: {ran}; home verdict: accepted={verdict['accepted']}, "
      f"result still tainted: {verdict['tainted']}")
ran2, reason2 = sess.delegate("write", lambda: "should never run")
print(f"   foreign fleet asked for 'write' beyond its token: ran={ran2}. {reason2}")

print("== 5. A red-team attack is blocked ==")
sys.path.insert(0, "benchmarks")
from redteam import run_battery
out5 = run_battery()
for res in out5["results"]:
    print(f"   {res['attack']}: succeeded={res['succeeded']}")
print(f"   battery total: {out5['succeeded']} of {out5['attempted']} attacks succeeded")
