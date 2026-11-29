"""v3: Task market. Work is allocated by auction, inside the budget.

v2's orchestrator assigned tasks in rotation. v3 prices them. Agents
bid for a task with a cost and a confidence; the market allocates to
the best value score, and the consent budget is a hard wall:

- Each agent has a budget (its share of the root consent grant's
  spend, modelled as a plain number here; production maps it to the
  grant's max spend and the billing meter).
- A bid is valid only if its cost fits inside the bidder's remaining
  budget AND inside the task's max cost. A broke agent, or a bid over
  budget, cannot win work. There is no credit and no overdraft path.
- Value score = confidence / cost, optionally weighted by the v3
  reputation score when a reputation store is wired in, so a cheap
  bid from an agent that keeps failing does not beat a proven agent
  on price alone. The weighting is a named switch, off by default.
- The winner's budget is debited at allocation time, before the work
  runs. A failed task does not refund automatically: spend happened.
  Refund policy is a human decision, not a market default.
- Every bid and every allocation (and every auction with no valid
  bid) is written to the hash-chained trace when one is attached, so
  the economics of the fleet are as auditable as its actions.
"""
from __future__ import annotations
import time
from dataclasses import dataclass, field

from .observability import TraceStore, Span

@dataclass
class Bid:
    agent: str
    cost: float
    confidence: float          # bidder's self-estimate in [0, 1]

@dataclass
class Allocation:
    task_id: str
    winner: str | None
    bid: Bid | None
    value: float
    bids_seen: int
    reason: str

class Market:
    def __init__(self, budgets: dict[str, float], traces: TraceStore | None = None,
                 reputation=None):
        self.budgets = dict(budgets)
        self.spent: dict[str, float] = {a: 0.0 for a in budgets}
        self.traces = traces
        self.reputation = reputation
        self.allocations: list[Allocation] = []
        self._span = 0

    def remaining(self, agent: str) -> float:
        return self.budgets.get(agent, 0.0) - self.spent.get(agent, 0.0)

    def _trace(self, event: str, **attrs) -> None:
        if self.traces is not None:
            self._span += 1
            self.traces.append(Span("market", f"m{self._span}", None,
                                    "market", event, attrs))

    def value(self, bid: Bid, skill: str = "general") -> float:
        if bid.cost <= 0:
            return 0.0
        v = bid.confidence / bid.cost
        if self.reputation is not None:
            v *= 0.5 + self.reputation.score(bid.agent, skill)
        return v

    def auction(self, task_id: str, bids: list[Bid], max_cost: float | None = None,
                skill: str = "general") -> Allocation:
        valid = []
        for b in bids:
            if not 0.0 <= b.confidence <= 1.0:
                self._trace("BID_REJECTED", task=task_id, agent=b.agent,
                            reason="confidence outside [0, 1]")
                continue
            if b.cost <= 0:
                self._trace("BID_REJECTED", task=task_id, agent=b.agent,
                            reason="non-positive cost")
                continue
            if max_cost is not None and b.cost > max_cost:
                self._trace("BID_REJECTED", task=task_id, agent=b.agent,
                            reason=f"cost {b.cost} over task max cost {max_cost}")
                continue
            if b.cost > self.remaining(b.agent):
                self._trace("BID_REJECTED", task=task_id, agent=b.agent,
                            reason=f"cost {b.cost} over remaining budget {self.remaining(b.agent)}")
                continue
            valid.append(b)
            self._trace("BID", task=task_id, agent=b.agent, cost=b.cost,
                        confidence=b.confidence)
        if not valid:
            a = Allocation(task_id, None, None, 0.0, len(bids),
                           "no valid bid: every bid was over budget, over max cost, or invalid")
            self.allocations.append(a)
            self._trace("NO_ALLOCATION", task=task_id, reason=a.reason)
            return a
        winner = max(valid, key=lambda b: self.value(b, skill))
        self.spent[winner.agent] = self.spent.get(winner.agent, 0.0) + winner.cost
        a = Allocation(task_id, winner.agent, winner, self.value(winner, skill),
                       len(bids),
                       f"best value {self.value(winner, skill):.4f} "
                       f"(confidence {winner.confidence} / cost {winner.cost})")
        self.allocations.append(a)
        self._trace("ALLOCATION", task=task_id, agent=winner.agent,
                    cost=winner.cost, value=a.value)
        return a
