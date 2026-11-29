"""Problem 1: Infrastructure for agents.

Kubernetes was designed for stateless replicas or stable numbered StatefulSets.
An agent is the opposite: isolated, stateful, single-instance, idle for
arbitrary stretches, waiting on tools / inference / other agents / humans.

AgentFleet follows the Actor model that Google's Agent Substrate uses in
production (actors mapped onto a smaller pool of warm workers):
- Actor   = one stateful agent instance, with its own memory and files (dict state).
- Worker  = one execution slot. Far fewer workers than actors.
- Suspend = snapshot actor state out of the worker, free the worker. Zero idle cost.
- Resume  = load the snapshot into any free worker. Measured, not asserted:
  see benchmarks/bench.py for resume latency and density on this machine.
- Burst   = a queue drains onto the warm pool; pool grows to max_workers,
  then work queues with backpressure instead of falling over.

Scheduling is data-aware in one respect that matters: an actor is pinned to
no worker, but its snapshot is content-addressed, so resume is a cache hit
when the same worker still holds it.
"""
from __future__ import annotations
import hashlib, json, threading, time
from dataclasses import dataclass, field
from enum import Enum

class ActorState(Enum):
    RUNNING = "running"; SUSPENDED = "suspended"; DEAD = "dead"

@dataclass
class Actor:
    actor_id: str
    template: str
    state: dict = field(default_factory=dict)
    status: ActorState = ActorState.SUSPENDED
    worker_id: str | None = None
    last_active: float = 0.0
    steps: int = 0

class SnapshotStore:
    """Content-addressed snapshot store (production: local disk + object storage)."""
    def __init__(self):
        self._data: dict[str, bytes] = {}
        self.hits = 0; self.misses = 0
    def put(self, actor_id: str, state: dict) -> str:
        raw = json.dumps(state, sort_keys=True, default=str).encode()
        h = hashlib.sha256(actor_id.encode() + raw).hexdigest()
        self._data[h] = raw
        return h
    def get(self, h: str) -> dict:
        if h in self._data:
            self.hits += 1
        else:
            self.misses += 1
        return json.loads(self._data[h])

@dataclass
class Worker:
    worker_id: int
    busy_with: str | None = None
    cached_snapshot: str | None = None

class Scheduler:
    def __init__(self, max_workers: int = 8, idle_timeout: float = 30.0):
        self.max_workers = max_workers
        self.idle_timeout = idle_timeout
        self.actors: dict[str, Actor] = {}
        self.workers: list[Worker] = []
        self.store = SnapshotStore()
        self._snap: dict[str, str] = {}
        self._lock = threading.Lock()
        self.resume_latencies_ms: list[float] = []
        self.suspend_count = 0; self.resume_count = 0

    def create_actor(self, actor_id: str, template: str = "default", state: dict | None = None) -> Actor:
        a = Actor(actor_id, template, dict(state or {}))
        self.actors[actor_id] = a
        self._snap[actor_id] = self.store.put(actor_id, a.state)
        return a

    def _free_worker(self) -> Worker | None:
        for w in self.workers:
            if w.busy_with is None:
                return w
        if len(self.workers) < self.max_workers:
            w = Worker(len(self.workers)); self.workers.append(w); return w
        return None

    def resume(self, actor_id: str, now: float | None = None) -> Actor:
        now = time.time() if now is None else now
        a = self.actors[actor_id]
        if a.status == ActorState.RUNNING:
            a.last_active = now; return a
        if a.status == ActorState.DEAD:
            raise RuntimeError(f"actor {actor_id} is dead (killed)")
        t0 = time.perf_counter()
        with self._lock:
            w = self._free_worker()
            if w is None:  # backpressure: suspend the idlest running actor
                idle = min((x for x in self.actors.values() if x.status == ActorState.RUNNING),
                           key=lambda x: x.last_active)
                self.suspend(idle.actor_id, now=now)
                w = self._free_worker()
            if w is None:
                raise RuntimeError("no worker available")
            a.state = self.store.get(self._snap[actor_id]) if w.cached_snapshot != self._snap[actor_id] else a.state
            w.busy_with = actor_id; w.cached_snapshot = self._snap[actor_id]
            a.worker_id = str(w.worker_id); a.status = ActorState.RUNNING; a.last_active = now
        self.resume_latencies_ms.append((time.perf_counter() - t0) * 1000)
        self.resume_count += 1
        return a

    def suspend(self, actor_id: str, now: float | None = None) -> None:
        a = self.actors[actor_id]
        if a.status != ActorState.RUNNING:
            return
        self._snap[actor_id] = self.store.put(actor_id, a.state)
        for w in self.workers:
            if w.busy_with == actor_id:
                w.busy_with = None  # worker keeps cached_snapshot: fast re-resume
        a.worker_id = None; a.status = ActorState.SUSPENDED
        self.suspend_count += 1

    def reap_idle(self, now: float | None = None) -> list[str]:
        now = time.time() if now is None else now
        out = [a.actor_id for a in self.actors.values()
               if a.status == ActorState.RUNNING and now - a.last_active > self.idle_timeout]
        for aid in out:
            self.suspend(aid, now=now)
        return out

    def kill(self, actor_id: str) -> None:
        a = self.actors[actor_id]
        if a.worker_id is not None:
            for w in self.workers:
                if w.busy_with == actor_id:
                    w.busy_with = None; w.cached_snapshot = None
        a.status = ActorState.DEAD; a.worker_id = None

    def density(self) -> dict:
        running = sum(1 for a in self.actors.values() if a.status == ActorState.RUNNING)
        return {"actors": len(self.actors), "workers": len(self.workers), "running": running,
                "suspended": len(self.actors) - running,
                "density_ratio": (len(self.actors) / len(self.workers)) if self.workers else float(len(self.actors))}
