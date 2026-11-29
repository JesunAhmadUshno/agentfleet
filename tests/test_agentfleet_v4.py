"""v4 tests: process runner, disk store, HTTP service, key rotation.
One or more tests per v4 claim in the README and BENCHMARK category M."""
import json, os, sys, threading, urllib.request, urllib.error
sys.path.insert(0, ".")
import pytest

from agentfleet.identity import IdentityAuthority
from agentfleet.runner import ProcessRunner, scrub_environment, TASKS
from agentfleet.store import (DiskSnapshotStore, SQLiteTraceStore,
                              IntegrityError, persist_fleet, restore_fleet)
from agentfleet.scheduler import Scheduler, ActorState
from agentfleet.supervisor import Supervisor, SupervisorConfig
from agentfleet.observability import TraceStore, Span, KillSwitch
from agentfleet.reputation import ReputationStore
from agentfleet.replay import replay
from agentfleet.service import FleetService, ServiceServer

SECRET = b"v4-test-secret-0123456789abcdef0123"

# ---- runner (M1, M2) ----
def test_runner_echo_and_sum():
    r = ProcessRunner(timeout=5.0)
    out = r.run("echo", {"a": 1})
    assert out.status == "ok" and out.output == {"echo": {"a": 1}}
    assert out.tainted is True  # runner output is data until verified downstream
    out = r.run("sum_to", {"n": 10})
    assert out.status == "ok" and out.output == {"n": 10, "sum": 55}

def test_runner_unknown_task_denied():
    out = ProcessRunner().run("not-a-task", {})
    assert out.status == "denied" and "not in the task catalogue" in out.error

def test_runner_scrubs_secret_environment():
    os.environ["AGENTFLEET_TEST_API_KEY"] = "should-not-leak"
    try:
        assert "AGENTFLEET_TEST_API_KEY" not in scrub_environment()
        out = ProcessRunner(timeout=5.0).run("env_probe", {})
        assert out.status == "ok"
        assert "AGENTFLEET_TEST_API_KEY" not in out.output["env_keys"]
        assert not any("SECRET" in k or k.endswith("_KEY") for k in out.output["env_keys"])
    finally:
        del os.environ["AGENTFLEET_TEST_API_KEY"]

def test_runner_timeout_kills_runaway_and_fleet_survives():
    sched = Scheduler(max_workers=2)
    sched.create_actor("worker-1", "default", {"progress": 3})
    sched.resume("worker-1")
    r = ProcessRunner(timeout=5.0)
    out = r.run("spin", {}, timeout=0.5)
    assert out.status == "timeout" and "killed" in out.error
    # the fleet is untouched by the runaway child
    assert sched.actors["worker-1"].status == ActorState.RUNNING
    assert sched.actors["worker-1"].state == {"progress": 3}
    out = r.run("echo", {"after": "timeout"})
    assert out.status == "ok"

def test_runner_crash_contained_and_supervisor_restarts():
    sched = Scheduler(max_workers=2)
    traces = TraceStore(SECRET)
    auth = IdentityAuthority(SECRET)
    sup = Supervisor(sched, traces, KillSwitch(sched, auth, traces),
                     SupervisorConfig(heartbeat_timeout=60))
    sched.create_actor("fragile", "default", {"checkpointed": True})
    sched.resume("fragile")
    sup.checkpoint("fragile")
    out = ProcessRunner(timeout=5.0).run("crash", {})
    assert out.status == "crashed"
    # caller marks the actor failed via the crash path; supervisor restarts it
    sup.crash("fragile")
    actions = sup.tick()
    assert actions["restarted"] == ["fragile"]
    assert sched.actors["fragile"].state == {"checkpointed": True}
    assert sched.actors["fragile"].status == ActorState.RUNNING

def test_runner_task_exception_is_error_not_crash():
    out = ProcessRunner(timeout=5.0).run("raise", {"message": "boom"})
    assert out.status == "error" and "boom" in out.error

def test_runner_memory_limit_contains_allocation():
    r = ProcessRunner(timeout=10.0, memory_mb=128)
    out = r.run("alloc", {"mb": 512})
    assert out.status in ("error", "crashed")  # limit hit inside the child
    out = r.run("alloc", {"mb": 8})
    assert out.status == "ok" and out.output == {"allocated_mb": 8}

class _FakeConn:
    def __init__(self):
        self.sent = []
    def send(self, msg):
        self.sent.append(msg)
    def close(self):
        pass

def test_runner_child_logic_in_process():
    # The child entry point, exercised directly: limits, env scrub,
    # dispatch, and error reporting are the same code the fork runs.
    from agentfleet.runner import _child
    conn = _FakeConn()
    _child(conn, "sum_to", {"n": 4}, cpu_seconds=60, memory_mb=10_000_000,
           _exit=lambda code: None)
    assert conn.sent == [{"status": "ok", "output": {"n": 4, "sum": 10}}]
    conn = _FakeConn()
    _child(conn, "raise", {"message": "inner"}, cpu_seconds=60,
           memory_mb=10_000_000, _exit=lambda code: None)
    assert conn.sent[0]["status"] == "error" and "inner" in conn.sent[0]["error"]
    os.environ["CHILD_PROBE_SECRET_KEY"] = "x"
    try:
        conn = _FakeConn()
        _child(conn, "env_probe", {}, cpu_seconds=60, memory_mb=10_000_000,
               _exit=lambda code: None)
        assert "CHILD_PROBE_SECRET_KEY" not in conn.sent[0]["output"]["env_keys"]
    finally:
        os.environ.pop("CHILD_PROBE_SECRET_KEY", None)
    # the rest of the catalogue, and the rlimit failure branch
    for name, payload, key in [("echo", {"z": 1}, "echo"),
                               ("sleep", {"seconds": 0.01}, "slept"),
                               ("alloc", {"mb": 1}, "allocated_mb")]:
        conn = _FakeConn()
        _child(conn, name, payload, cpu_seconds=60, memory_mb=10_000_000,
               _exit=lambda code: None)
        assert conn.sent[0]["status"] == "ok" and key in conn.sent[0]["output"]
    conn = _FakeConn()
    _child(conn, "echo", {}, cpu_seconds=-5, memory_mb=10_000_000,
           _exit=lambda code: None)  # invalid limit: caught, task still runs
    assert conn.sent[0]["status"] == "ok"
    conn = _FakeConn()
    _child(conn, "no-such-task", {}, cpu_seconds=60, memory_mb=10_000_000,
           _exit=lambda code: None)
    assert conn.sent[0]["status"] == "error"

# ---- disk snapshot store (M3) ----
def test_disk_snapshot_roundtrip_and_content_addressing(tmp_path):
    store = DiskSnapshotStore(str(tmp_path))
    h1 = store.put("actor-1", {"x": [1, 2, 3]})
    h2 = store.put("actor-1", {"x": [1, 2, 3]})
    assert h1 == h2 and store.count() == 1  # same content, same address, one file
    assert store.get("actor-1", h1) == {"x": [1, 2, 3]}
    assert store.size_bytes() > 0
    assert not any(n.startswith(".tmp-") for n in os.listdir(str(tmp_path)))

def test_disk_snapshot_corruption_detected(tmp_path):
    store = DiskSnapshotStore(str(tmp_path))
    h = store.put("actor-1", {"x": 1})
    path = os.path.join(str(tmp_path), f"{h}.snap")
    with open(path, "wb") as f:
        f.write(b'{"x": 999}')
    with pytest.raises(IntegrityError):
        store.get("actor-1", h)
    with pytest.raises(IntegrityError):
        store.get("actor-1", "0" * 64)  # missing file is also an integrity failure

# ---- sqlite trace store (M4) ----
def _span(i, event="WORK"):
    return Span("t1", f"s{i}", None, "agent-1", event, {"i": i}, ts=1000.0 + i)

def test_sqlite_trace_append_only_and_chain_across_reopen(tmp_path):
    path = str(tmp_path / "trace.db")
    store = SQLiteTraceStore(path)
    store.append(_span(1)); store.append(_span(2))
    assert store.verify_chain() and len(store) == 2
    import sqlite3
    raw = sqlite3.connect(path)
    with pytest.raises(sqlite3.Error):
        raw.execute("UPDATE records SET event='FORGED'")
    with pytest.raises(sqlite3.Error):
        raw.execute("DELETE FROM records")
    raw.close()
    store.close()
    reopened = SQLiteTraceStore(path)
    assert len(reopened) == 2 and reopened.verify_chain()
    reopened.append(_span(3))  # chain continues from the stored head
    assert len(reopened) == 3 and reopened.verify_chain()
    recs = reopened.records()
    assert recs[2]["prev"] == recs[1]["hash"]
    reopened.close()

# ---- whole-fleet persistence (M5) ----
def test_fleet_restart_from_disk_recovers_everything(tmp_path):
    store_dir = str(tmp_path / "store")
    sched = Scheduler(max_workers=4)
    sched.create_actor("a1", "researcher", {"notes": ["x"], "n": 7})
    sched.create_actor("a2", "grader", {"done": False})
    rep = ReputationStore()
    rep.record("agent-0", "accepted"); rep.record("agent-0", "rejected")
    traces = SQLiteTraceStore(os.path.join(store_dir, "trace.db"))
    traces.append(_span(1)); traces.append(_span(2, "CHECKPOINT"))
    manifest = persist_fleet(store_dir, sched, rep)
    assert manifest["actors"]["a1"]["status"] == "suspended"
    traces.close()

    sched2, rep2 = restore_fleet(store_dir)
    assert sched2.actors["a1"].state == {"notes": ["x"], "n": 7}
    assert sched2.actors["a2"].state == {"done": False}
    assert rep2.get("agent-0").accepted == 1 and rep2.get("agent-0").rejected == 1
    traces2 = SQLiteTraceStore(os.path.join(store_dir, "trace.db"))
    recs = traces2.records()
    assert len(recs) == 2 and traces2.verify_chain()
    state = replay(recs)  # replay still verifies on the recovered records
    assert state["events_seen"] == 2
    traces2.close()

def test_persist_without_reputation_and_dead_actor_restore(tmp_path):
    store_dir = str(tmp_path / "store")
    sched = Scheduler(max_workers=2)
    sched.create_actor("alive", "default", {"v": 1})
    sched.create_actor("gone", "default", {"v": 2})
    sched.kill("gone")
    manifest = persist_fleet(store_dir, sched)  # reputation omitted
    assert manifest["reputation"] == {}
    sched2, rep2 = restore_fleet(store_dir)
    assert sched2.actors["alive"].state == {"v": 1}
    assert sched2.actors["gone"].status == ActorState.DEAD
    assert rep2.snapshot() == {}

def test_restore_rejects_corrupted_snapshot(tmp_path):
    store_dir = str(tmp_path / "store")
    sched = Scheduler(max_workers=2)
    sched.create_actor("a1", "default", {"v": 1})
    persist_fleet(store_dir, sched)
    snap_dir = os.path.join(store_dir, "snapshots")
    name = os.listdir(snap_dir)[0]
    with open(os.path.join(snap_dir, name), "wb") as f:
        f.write(b"tampered")
    with pytest.raises(IntegrityError):
        restore_fleet(store_dir)

# ---- key rotation (M8) ----
def test_key_rotation_three_phases():
    auth = IdentityAuthority(SECRET)
    old = auth.issue("agent", "jesun", ["read"], now=1000.0, ttl=100000.0)
    ev = auth.rotate(b"v4-rotated-secret-0123456789abcdef", grace_seconds=60.0, now=1000.0)
    assert ev["from_key"] == "k1" and ev["to_key"] == "k2"
    assert auth.rotation_events == [ev]
    # phase 1: old token verifies during the grace window
    assert auth.verify(old.raw, "read", now=1030.0)["wid"] == old.workload_id
    # phase 2: new tokens verify throughout
    new = auth.issue("agent", "jesun", ["read"], now=1030.0, ttl=100000.0)
    assert auth.verify(new.raw, "read", now=1030.0)["kid"] == "k2"
    assert auth.verify(new.raw, "read", now=5000.0)["kid"] == "k2"
    # phase 3: old token fails after the grace window closes
    with pytest.raises(PermissionError, match="grace window closed"):
        auth.verify(old.raw, "read", now=1061.0)

def test_key_rotation_rejects_unknown_key_and_short_secret():
    auth = IdentityAuthority(SECRET)
    other = IdentityAuthority(b"another-secret-0123456789abcdef0123")
    other._kid = 99  # a key id this authority never issued
    foreign = other.issue("agent", "mallory", ["read"])
    with pytest.raises(PermissionError, match="unknown signing key"):
        auth.verify(foreign.raw, "read")
    with pytest.raises(ValueError):
        auth.rotate(b"short", grace_seconds=10.0)

def test_service_traces_rotation():
    svc = FleetService(SECRET)
    ev = svc.rotate_key(b"v4-rotated-secret-0123456789abcdef", grace_seconds=30.0)
    events = [r["event"] for r in svc.traces.records()]
    assert "KEY_ROTATION" in events and ev["to_key"] == "k2"

# ---- HTTP service (M6, M7) ----
def _call(url, path, token=None, body=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, data=data,
                                 method=method or ("POST" if body is not None else "GET"))
    if token:
        req.add_header("X-AgentFleet-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

@pytest.fixture()
def live_service(tmp_path):
    svc = FleetService(SECRET, store_dir=str(tmp_path / "store"))
    server = ServiceServer(svc, port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield svc, server
    server.shutdown(); server.server_close(); svc.close()

def test_service_goal_end_to_end_and_halt(live_service):
    svc, server = live_service
    token = svc.issue_operator_token("jesun", ["spawn", "read", "write", "run", "halt"]).raw
    code, out = _call(server.url, "/health")
    assert code == 200 and out["status"] == "ok"
    code, out = _call(server.url, "/actors", token,
                      {"actor_id": "w1", "template": "worker", "state": {"n": 1}})
    assert code == 201 and out["actor"] and out["subject"] == "jesun"
    code, out = _call(server.url, "/actors/w1", token)
    assert code == 200 and out["state"] == {"n": 1}
    code, out = _call(server.url, "/goals", token,
                      {"goal": "sum over http",
                       "tasks": [{"task_id": "t1", "task": "sum_to", "payload": {"n": 50}},
                                 {"task_id": "t2", "task": "echo", "payload": {"x": 2},
                                  "depends_on": ["t1"]}]})
    assert code == 200 and out["all_accepted"], out
    assert out["results"]["t1"]["output"] == {"n": 50, "sum": 1275}
    code, out = _call(server.url, "/trace", token)
    assert code == 200 and out["chain_valid"] and out["count"] > 0
    code, out = _call(server.url, "/halt", token, {"reason": "smoke test done"})
    assert code == 200 and out["halted"] is True and out["trace_valid"] is True
    code, out = _call(server.url, "/goals", token,
                      {"goal": "too late", "tasks": [{"task_id": "t9", "task": "echo"}]})
    # the halt revoked every grant, including this token's root grant:
    # the kill switch cuts credentials, so the denial surfaces at
    # authentication, before the halted check is ever reached.
    assert code == 403 and "no longer live" in out["error"]

def test_service_auth_denials_have_named_reasons(live_service):
    svc, server = live_service
    code, out = _call(server.url, "/trace")  # no token at all
    assert code == 401 and "unauthenticated" in out["error"]
    code, out = _call(server.url, "/trace", token="garbage.token")
    assert code == 403 and "denied" in out["error"]
    reader = svc.issue_operator_token("reader", ["read"]).raw
    code, out = _call(server.url, "/goals", reader,
                      {"goal": "over scope", "tasks": []})
    assert code == 403 and "scope 'run' not held" in out["error"]
    code, out = _call(server.url, "/nope", reader)
    assert code == 404
    code, out = _call(server.url, "/actors/ghost", reader)
    assert code == 404 and "no such actor" in out["error"]

def test_service_actor_list_bearer_auth_and_persist(live_service, tmp_path):
    svc, server = live_service
    token = svc.issue_operator_token("jesun", ["spawn", "read", "write", "run", "halt"]).raw
    _call(server.url, "/actors", token, {"actor_id": "l1", "state": {}})
    _call(server.url, "/actors", token, {"actor_id": "l2", "state": {}})
    req = urllib.request.Request(server.url + "/actors", method="GET")
    req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=10) as r:
        out = json.loads(r.read())
    assert {a["actor_id"] for a in out["actors"]} == {"l1", "l2"}
    manifest = svc.persist()
    assert set(manifest["actors"]) == {"l1", "l2"}
    assert svc.actor_state("nope") is None

def test_service_run_goal_after_halt_raises():
    svc = FleetService(SECRET)
    token = svc.issue_operator_token("jesun", ["spawn", "read", "write", "run", "halt"])
    payload = svc.authenticate(token.raw, "run")
    svc.halt(payload, "test halt")
    with pytest.raises(RuntimeError, match="halted"):
        svc.run_goal(token.raw, payload, "too late",
                     [{"task_id": "t", "task": "echo"}])
    svc.close()

def test_service_single_task_and_bad_body(live_service):
    svc, server = live_service
    token = svc.issue_operator_token("jesun", ["spawn", "read", "write", "run", "halt"]).raw
    code, out = _call(server.url, "/tasks", token,
                      {"goal": "one", "task": {"task_id": "only", "task": "sum_to",
                                               "payload": {"n": 3}}})
    assert code == 200 and out["results"]["only"]["output"] == {"n": 3, "sum": 6}
    req = urllib.request.Request(server.url + "/goals", data=b"{not json", method="POST")
    req.add_header("X-AgentFleet-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            code, out = r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        code, out = e.code, json.loads(e.read())
    assert code == 400 and "not valid JSON" in out["error"]
