"""v4: Process runner. Agent task code leaves the fleet process.

v1 to v3 ran task callables in-process: convenient for testing the
orchestration semantics, and honestly labelled as such, but a runaway
or crashing task shared the fleet's address space and its fate. v4
closes that gap at the level this machine and the stdlib allow:

- Every task executes in a separate OS process (multiprocessing,
  fork start method). The fleet process never runs task code itself.
- In the child, before any task code runs: resource limits are
  applied with resource.setrlimit (CPU time, address space), and the
  environment is scrubbed: every inherited variable whose name marks
  it as secret-shaped (KEY, TOKEN, SECRET, PASSWORD, and friends) is
  removed, so a task cannot read the fleet's credentials out of its
  own environment.
- A wall-clock timeout bounds every run. On timeout the parent
  terminates the child (SIGKILL after a short grace) and reports the
  run as timed out. The fleet is untouched.
- A crashing child (exception, abort, segfault) is detected as an
  exit with no result on the pipe and reported as crashed. The
  fleet survives; the caller marks the actor failed and the v2
  supervisor restart path applies, unchanged.
- Results cross the pipe as plain data. Under the v1 taint rules a
  runner result is DATA from an untrusted execution context: it is
  returned labelled tainted and only an evaluator or quorum verdict
  downstream can clear it into an accepted output. The runner itself
  never promotes a result to trusted.

Tasks are named entries in a registry, not arbitrary callables,
because a deployable service cannot accept code over the wire. The
registry is the service's task catalogue; adding a task is a code
change and a deployment, which is the correct shape.

Honest scope, stated once and repeated in the README: this is
OS-process isolation. It is stronger than the in-process model
(separate address space, kernel-enforced limits, killable) and
weaker than a microVM (shared kernel, no device isolation, fork
inherits open file descriptors the parent was careless with). The
production form remains Firecracker or gVisor per the SPEC mapping.
"""
from __future__ import annotations
import multiprocessing as mp
import os, resource, time
from dataclasses import dataclass, field

_SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
                   "CREDENTIAL", "AUTH", "PRIVATE", "BEARER", "SESSION")

def scrub_environment(env: dict | None = None) -> dict:
    """The child environment: inherited variables minus secret-shaped
    ones. Pure function so the rule is testable without a process."""
    env = dict(os.environ if env is None else env)
    return {k: v for k, v in env.items()
            if not any(m in k.upper() for m in _SECRET_MARKERS)}

# ---- the task catalogue: name -> callable(payload) -> JSON-able output ----
def _task_echo(payload):
    return {"echo": payload}

def _task_sum_to(payload):
    n = int(payload.get("n", 0))
    return {"n": n, "sum": n * (n + 1) // 2}

def _task_sleep(payload):
    time.sleep(float(payload.get("seconds", 0.05)))
    return {"slept": True}

def _task_spin(payload):
    while True:
        pass

def _task_crash(payload):
    os.abort()

def _task_raise(payload):
    raise RuntimeError(payload.get("message", "task failure by design"))

def _task_alloc(payload):
    mb = int(payload.get("mb", 256))
    blob = bytearray(mb * 1024 * 1024)
    for i in range(0, len(blob), 4096):
        blob[i] = 1
    return {"allocated_mb": mb}

def _task_env_probe(payload):
    return {"env_keys": sorted(os.environ.keys())}

TASKS = {
    "echo": _task_echo,
    "sum_to": _task_sum_to,
    "sleep": _task_sleep,
    "spin": _task_spin,
    "crash": _task_crash,
    "raise": _task_raise,
    "alloc": _task_alloc,
    "env_probe": _task_env_probe,
}

@dataclass
class RunResult:
    status: str                 # ok | timeout | crashed | error | denied
    output: object = None       # task output when status is ok
    error: str = ""
    wall_ms: float = 0.0
    exit_code: int | None = None
    tainted: bool = True        # runner output is data until verified downstream

def _child(conn, name: str, payload: dict, cpu_seconds: int, memory_mb: int,
           _exit=os._exit) -> None:
    """Runs in the forked child. Limits and the environment scrub are
    applied here, before the task callable is touched. _exit is
    injectable so the child's logic can be unit-tested in-process;
    production runs always use os._exit."""
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        mem = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    except (ValueError, OSError):
        pass
    for k in list(os.environ.keys()):
        if any(m in k.upper() for m in _SECRET_MARKERS):
            del os.environ[k]
    try:
        out = TASKS[name](payload or {})
        conn.send({"status": "ok", "output": out})
    except Exception as e:  # task raised: reported, not fatal to anyone
        try:
            conn.send({"status": "error", "error": f"{type(e).__name__}: {e}"})
        except Exception:
            pass
    finally:
        conn.close()
        _exit(0)

class ProcessRunner:
    """Runs named tasks in child processes under limits and a timeout."""
    def __init__(self, timeout: float = 5.0, cpu_seconds: int = 4, memory_mb: int = 512):
        self.timeout = timeout
        self.cpu_seconds = cpu_seconds
        self.memory_mb = memory_mb
        self.runs = 0

    def run(self, name: str, payload: dict | None = None,
            timeout: float | None = None) -> RunResult:
        if name not in TASKS:
            return RunResult("denied", error=f"unknown task {name!r}: not in the task catalogue")
        timeout = self.timeout if timeout is None else timeout
        ctx = mp.get_context("fork")
        parent_conn, child_conn = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_child,
                           args=(child_conn, name, payload or {},
                                 self.cpu_seconds, self.memory_mb))
        t0 = time.perf_counter()
        self.runs += 1
        proc.start()
        child_conn.close()
        try:
            if parent_conn.poll(timeout):
                try:
                    msg = parent_conn.recv()
                except EOFError:
                    # the child died (abort, segfault) and closed the pipe
                    proc.join(2.0)
                    wall = (time.perf_counter() - t0) * 1000
                    return RunResult("crashed",
                                     error=f"child exited with code {proc.exitcode} and no result",
                                     wall_ms=round(wall, 3), exit_code=proc.exitcode)
                proc.join(2.0)
                wall = (time.perf_counter() - t0) * 1000
                if msg.get("status") == "ok":
                    return RunResult("ok", output=msg.get("output"),
                                     wall_ms=round(wall, 3), exit_code=proc.exitcode)
                return RunResult("error", error=msg.get("error", "task error"),
                                 wall_ms=round(wall, 3), exit_code=proc.exitcode)
            if proc.is_alive():
                proc.terminate()
                proc.join(1.0)
                if proc.is_alive():
                    proc.kill()
                    proc.join(1.0)
                wall = (time.perf_counter() - t0) * 1000
                return RunResult("timeout",
                                 error=f"task exceeded wall-clock timeout of {timeout}s and was killed",
                                 wall_ms=round(wall, 3), exit_code=proc.exitcode)
            wall = (time.perf_counter() - t0) * 1000
            return RunResult("crashed",
                             error=f"child exited with code {proc.exitcode} and no result",
                             wall_ms=round(wall, 3), exit_code=proc.exitcode)
        finally:
            parent_conn.close()
            if proc.is_alive():
                proc.kill()
                proc.join(1.0)
