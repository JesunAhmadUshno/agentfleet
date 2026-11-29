"""demo4.py: v4 deployment hardening, end to end, offline.

1. Boot the HTTP service on an ephemeral port, backed by a disk store.
2. Register an actor and record reputation outcomes.
3. Run a goal over the API: the task executes in the process runner.
4. Kill the service. Nothing is kept in memory across the restart.
5. Restart from the same store directory: actor state and reputation
   are restored from disk, the trace chain continues and verifies,
   and replay over the recovered records runs clean.

Run: python3 demo4.py
"""
from __future__ import annotations
import json, os, sys, tempfile, threading, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agentfleet.service import FleetService, ServiceServer
from agentfleet.store import restore_fleet, SQLiteTraceStore
from agentfleet.replay import replay

SECRET = b"demo4-secret-0123456789abcdef0123456789"

def call(url, path, token=None, body=None):
    req = urllib.request.Request(url + path,
                                 data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST")
    if token:
        req.add_header("X-AgentFleet-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

def boot(store_dir):
    service = FleetService(SECRET, store_dir=store_dir)
    server = ServiceServer(service, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return service, server

def main() -> int:
    store_dir = tempfile.mkdtemp(prefix="agentfleet-demo4-")
    print(f"store dir: {store_dir}")

    # 1-3. boot, register, run a goal over the API
    service, server = boot(store_dir)
    token = service.issue_operator_token("jesun", ["spawn", "read", "write", "run", "halt"]).raw
    code, out = call(server.url, "/actors", token,
                     {"actor_id": "researcher-1", "template": "researcher",
                      "state": {"notes": ["started"], "progress": 1}})
    assert code == 201, out
    service.reputation.record("grader-1", "accepted", "general")
    service.reputation.record("grader-1", "accepted", "general")
    code, out = call(server.url, "/goals", token,
                     {"goal": "add numbers in a child process",
                      "tasks": [{"task_id": "t1", "task": "sum_to", "payload": {"n": 100}}]})
    assert code == 200 and out["all_accepted"], out
    assert out["results"]["t1"]["output"] == {"n": 100, "sum": 5050}, out
    print("goal over HTTP: accepted, sum_to(100) = 5050, computed in a child process")
    code, out = call(server.url, "/trace", token)
    trace_count_boot1 = out["count"]
    assert out["chain_valid"], out
    print(f"trace after boot 1: {trace_count_boot1} records, chain valid")

    # 4. kill the service, persist, close
    server.shutdown(); server.server_close()
    service.persist(); service.close()
    print("service killed; state persisted to disk")

    # 5. restart from disk: actors, reputation, trace, replay
    scheduler, reputation = restore_fleet(store_dir)
    a = scheduler.actors["researcher-1"]
    assert a.state == {"notes": ["started"], "progress": 1}, a.state
    assert reputation.get("grader-1").accepted == 2
    print(f"actor researcher-1 restored from disk with state intact: {a.state}")
    print("reputation restored from disk: grader-1 has 2 accepted outcomes")
    traces = SQLiteTraceStore(os.path.join(store_dir, "trace.db"))
    records = traces.records()
    assert len(records) == trace_count_boot1, (len(records), trace_count_boot1)
    assert traces.verify_chain()
    state = replay(records)
    print(f"trace reopened: {len(records)} records, chain valid, "
          f"replay folded {state['events_seen']} events, halted={state['halted']}")
    traces.close()
    print("demo4 OK: service boot, API goal, process runner, disk restart, replay verified")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
