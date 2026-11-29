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

@dataclass
class SupervisorConfig:
    heartbeat_timeout: float = 10.0
    min_workers: int = 1
    max_workers: int = 16
    actors_per_worker: int = 4     # target pressure: pending+running per worker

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
