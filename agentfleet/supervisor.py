"""v2: Autonomous supervisor. The fleet watches itself, within bounds.

v1 gave a human (or a monitor) a kill switch. v2 adds the control loop
that runs between human decisions, and every action it takes is bounded
by v1 mechanisms and written to the hash-chained trace:

- Heartbeats: every running actor must heartbeat. A running actor whose
  heartbeat goes stale past the timeout is treated as crashed.
- Crash recovery: a crashed actor is restarted from its last
  content-addressed checkpoint snapshot. State at the checkpoint is
  preserved exactly; work after the last checkpoint is the only thing a
  crash can lose, which is why checkpoint() exists and is cheap.
- Autoscaling: the supervisor tracks a pending queue (submitted actors
  waiting for a worker). On each tick it sizes the worker pool to the
  pressure: scale out up to max_workers under load, scale in down to
  min_workers when the queue drains. It never exceeds the scheduler's
  hard cap semantics: it moves the cap, it does not break it.
- Idle reaping: delegated to the scheduler's reap_idle on every tick.
- Protective halt: behaviour events observed per actor are scored by the
  v1 persistence-vs-malice classifier. A malice-shaped score triggers
  the v1 kill switch: fleet halted, credentials revoked, trace sealed.
  Persistence alone still cannot halt anything (the classifier's cap
  is unchanged).

Nothing here can widen a scope, mint a token, or undo a halt. The
supervisor restarts actors; it cannot resurrect dead ones.
"""
from __future__ import annotations
import math, time
from dataclasses import dataclass, field

from .scheduler import Scheduler, ActorState
from .observability import TraceStore, Span, KillSwitch, classify

class LoadPredictor:
    """v3: a deliberately simple, explainable load predictor.

    It looks for a repeating period in the demand history: the
    smallest period p (2 to 8 ticks) whose last two demands match the
    demands one period earlier predicts that the next demand is the
    one that followed that window last cycle. With no period found it
    falls back to the maximum of the last three demands, which is
    conservative in the safe direction (pre-warm too much, never too
    little). It is a pattern matcher over tick counts, not a learned
    model, and the benchmark reports its hit rate as measured: a
    prediction counts as a hit when the predicted demand covers the
    actual demand that arrived (the spike was pre-warmed for)."""
    def __init__(self):
        self.history: list[int] = []

    def observe(self, demand: int) -> None:
        self.history.append(demand)

    def predict(self) -> int:
        h = self.history
        if not h:
            return 0
        for p in range(2, 9):
            if len(h) >= p + 2 and h[-1] == h[-1 - p] and h[-2] == h[-2 - p]:
                return h[len(h) - p]
        return max(h[-3:])

@dataclass
class SupervisorConfig:
    heartbeat_timeout: float = 10.0
    min_workers: int = 1
    max_workers: int = 16
    actors_per_worker: int = 4     # target pressure: pending+running per worker
    predictive: bool = False       # v3: pre-warm ahead of predicted spikes

class Supervisor:
    def __init__(self, scheduler: Scheduler, traces: TraceStore,
                 kill_switch: KillSwitch | None = None,
                 config: SupervisorConfig | None = None):
        self.scheduler = scheduler
        self.traces = traces
        self.kill = kill_switch
        self.cfg = config or SupervisorConfig()
        self._heartbeats: dict[str, float] = {}
        self._crashed: set[str] = set()
        self._pending: list[str] = []
        self._events: dict[str, list[str]] = {}
        self._span = 0
        self.halted = False
        self.restarts = 0
        self.scale_events: list[dict] = []
        # v3 predictive state
        self.predictor = LoadPredictor()
        self.predictions: list[dict] = []
        self._pending_prediction: int | None = None
        self.prewarms = 0

    # ---- v3: prediction and pre-warming ----
    def prediction_hit_rate(self) -> float:
        if not self.predictions:
            return 0.0
        return sum(1 for p in self.predictions if p["hit"]) / len(self.predictions)

    def _prewarm(self, predicted_demand: int) -> dict | None:
        want = self._desired_workers(predicted_demand)
        if want <= self.scheduler.max_workers:
            return None
        old = self.scheduler.max_workers
        self.scheduler.max_workers = want
        self.prewarms += 1
        ev = {"from": old, "to": want, "predicted_demand": predicted_demand}
        self._trace("PREWARM", **ev)
        return ev

    # ---- tracing ----
    def _trace(self, event: str, **attrs) -> None:
        self._span += 1
        self.traces.append(Span("supervisor", f"sup{self._span}", None,
                                "supervisor", event, attrs))

    # ---- heartbeats and checkpoints ----
    def heartbeat(self, actor_id: str, now: float | None = None) -> None:
        self._heartbeats[actor_id] = time.time() if now is None else now

    def checkpoint(self, actor_id: str) -> str:
        """Snapshot the actor's current state into the content-addressed
        store without suspending it. Returns the snapshot hash."""
        a = self.scheduler.actors[actor_id]
        h = self.scheduler.store.put(actor_id, a.state)
        self.scheduler._snap[actor_id] = h
        self._trace("CHECKPOINT", actor=actor_id, snapshot=h[:12])
        return h

    def crash(self, actor_id: str) -> None:
        """Simulate a crash: the worker and the in-memory state are gone.
        Only the last checkpoint snapshot survives."""
        a = self.scheduler.actors[actor_id]
        if a.worker_id is not None:
            for w in self.scheduler.workers:
                if w.busy_with == actor_id:
                    w.busy_with = None; w.cached_snapshot = None
        a.worker_id = None
        a.status = ActorState.SUSPENDED
        a.state = {}                      # volatile memory lost in the crash
        self._crashed.add(actor_id)
        self._trace("CRASH_DETECTED", actor=actor_id)

    # ---- queue / autoscaling ----
    def submit(self, actor_id: str) -> None:
        if actor_id not in self._pending:
            self._pending.append(actor_id)

    def _desired_workers(self, demand: int | None = None) -> int:
        if demand is None:
            running = sum(1 for a in self.scheduler.actors.values()
                          if a.status == ActorState.RUNNING)
            demand = running + len(self._pending)
        want = math.ceil(demand / max(1, self.cfg.actors_per_worker)) if demand else self.cfg.min_workers
        return max(self.cfg.min_workers, min(self.cfg.max_workers, want))

    def _autoscale(self, now: float, demand: int | None = None) -> dict | None:
        want = self._desired_workers(demand)
        have_cap = self.scheduler.max_workers
        if want == have_cap:
            return None
        old = have_cap
        self.scheduler.max_workers = want
        if want < have_cap:
            # scale in: drop idle worker slots beyond the new cap
            idle = [w for w in self.scheduler.workers if w.busy_with is None]
            excess = len(self.scheduler.workers) - want
            for w in idle[:max(0, excess)]:
                self.scheduler.workers.remove(w)
        ev = {"from": old, "to": want, "pending": len(self._pending)}
        self.scale_events.append(ev)
        self._trace("AUTOSCALE", **ev)
        return ev

    # ---- anomaly observation ----
    def observe(self, actor_id: str, event: str) -> dict:
        self._events.setdefault(actor_id, []).append(event)
        return classify(self._events[actor_id])

    # ---- the control loop ----
    def tick(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        actions: dict = {"restarted": [], "reaped": [], "scaled": None, "halted": False}
        if self.halted:
            actions["halted"] = True
            return actions
        # 1. anomaly check first: a malice-shaped actor stops the fleet
        for aid, evs in list(self._events.items()):
            verdict = classify(evs)
            if verdict["halt"]:
                self._trace("PROTECTIVE_HALT", actor=aid, score=verdict["score"],
                            contributions=verdict["contributions"])
                if self.kill is not None:
                    self.kill.halt_all(f"supervisor: malice-shaped behaviour by {aid} "
                                       f"(score {verdict['score']})", "supervisor")
                self.halted = True
                actions["halted"] = True
                return actions
        # 2. crash detection: explicit crashes + stale heartbeats
        crashed_now = set(self._crashed)
        for a in self.scheduler.actors.values():
            if a.status == ActorState.RUNNING:
                last = self._heartbeats.get(a.actor_id, a.last_active)
                if now - last > self.cfg.heartbeat_timeout:
                    self.crash(a.actor_id)
                    crashed_now.add(a.actor_id)
        # 3. restart crashed actors from their last checkpoint
        for aid in sorted(crashed_now):
            t0 = time.perf_counter()
            self.scheduler.resume(aid, now=now)
            self._crashed.discard(aid)
            self._heartbeats[aid] = now
            self.restarts += 1
            ms = (time.perf_counter() - t0) * 1000
            self._trace("RESTART", actor=aid, recovery_ms=round(ms, 4),
                        state_restored=self.scheduler.actors[aid].state)
            actions["restarted"].append(aid)
        # 4. autoscale to the demand measured BEFORE the queue drains:
        #    backpressure would otherwise hide the pressure entirely.
        running = sum(1 for a in self.scheduler.actors.values()
                      if a.status == ActorState.RUNNING)
        demand = running + len(self._pending)
        actions["scaled"] = self._autoscale(now, demand)
        # 4b. v3 predictive: score the prediction made last tick against
        #     the demand that actually arrived, learn this tick's demand,
        #     and (when enabled) pre-warm the pool for the next tick.
        if self._pending_prediction is not None:
            self.predictions.append({"predicted": self._pending_prediction,
                                     "actual": demand,
                                     "hit": self._pending_prediction >= demand})
            self._pending_prediction = None
        self.predictor.observe(demand)
        nxt = self.predictor.predict()
        self._pending_prediction = nxt
        actions["predicted_next"] = nxt
        if self.cfg.predictive:
            actions["prewarmed"] = self._prewarm(nxt)
        # 5. drain the pending queue onto workers
        still_pending = []
        for aid in self._pending:
            try:
                self.scheduler.resume(aid, now=now)
                self._heartbeats.setdefault(aid, now)
            except RuntimeError:
                still_pending.append(aid)
        self._pending = still_pending
        # 6. reap idle actors to zero compute
        actions["reaped"] = self.scheduler.reap_idle(now=now)
        if actions["reaped"]:
            self._trace("REAP_IDLE", actors=actions["reaped"])
        return actions
