"""v5 tests: node protocol, coordinator, cluster chaos path, cluster
status from a live cluster. One or more tests per v5 claim in the
README and BENCHMARK category N."""
import json, os, sys, threading, time, urllib.request, urllib.error
sys.path.insert(0, ".")
import pytest

from agentfleet.identity import IdentityAuthority
from agentfleet.node import NodeService, NodeServer
from agentfleet.coordinator import Coordinator, Cluster, ClusterServer
from agentfleet.store import DiskSnapshotStore

SECRET = b"v5-test-secret-0123456789abcdef012345"
OTHER_SECRET = b"v5-other-secret-0123456789abcdef01234"

def _req(url, method="GET", body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("X-AgentFleet-Token", token)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())

def _serve(server):
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return t

def _node(tmp_path, node_id="node-1", secret=SECRET):
    svc = NodeService(secret, node_id, str(tmp_path / node_id))
    srv = NodeServer(svc)
    _serve(srv)
    return svc, srv

def _dispatch_token(scopes=("execute", "heartbeat", "drain"), secret=SECRET):
    auth = IdentityAuthority(secret)
    return auth.issue("coordinator", "cluster-operator", list(scopes),
                      ttl=3600.0)

# ---- node protocol: auth (N1) ----
def test_node_refuses_bad_and_missing_tokens(tmp_path):
    svc, srv = _node(tmp_path)
    try:
        code, out = _req(srv.url + "/tasks", "POST",
                         {"actor_id": "a1", "task": "echo", "payload": {}})
        assert code == 401 and "unauthenticated" in out["error"]
        bad = _dispatch_token(secret=OTHER_SECRET)
        code, out = _req(srv.url + "/tasks", "POST",
                         {"actor_id": "a1", "task": "echo", "payload": {}},
                         token=bad.raw)
        assert code == 403 and "bad signature" in out["error"]
        readonly = _dispatch_token(scopes=("heartbeat",))
        code, out = _req(srv.url + "/tasks", "POST",
                         {"actor_id": "a1", "task": "echo", "payload": {}},
                         token=readonly.raw)
        assert code == 403 and "execute" in out["error"]
        # the refused calls did no work
        assert svc.tasks_completed == 0 and svc.actors == {}
    finally:
        srv.shutdown(); srv.server_close()

def test_node_accepts_task_and_checkpoints_to_its_own_disk(tmp_path):
    svc, srv = _node(tmp_path)
    tok = _dispatch_token()
    try:
        code, out = _req(srv.url + "/actors", "POST",
                         {"actor_id": "a1", "state": {"progress": 1}},
                         token=tok.raw)
        assert code == 201 and out["node"] == "node-1"
        code, out = _req(srv.url + "/tasks", "POST",
                         {"actor_id": "a1", "task": "sum_to",
                          "payload": {"n": 10}}, token=tok.raw)
        assert code == 200 and out["status"] == "ok"
        assert out["output"] == {"n": 10, "sum": 55}
        assert out["tainted"] is True
        assert out["state"]["last_task"] == "sum_to"
        # the checkpoint on the node's own disk verifies and matches
        store = DiskSnapshotStore(str(tmp_path / "node-1" / "snapshots"))
        assert store.get("a1", out["checkpoint"]) == out["state"]
        code, hb = _req(srv.url + "/heartbeat", "POST", {}, token=tok.raw)
        assert code == 200 and hb["tasks_completed"] == 1
        assert hb["actor"] and hb["subject"] == "cluster-operator"
    finally:
        srv.shutdown(); srv.server_close()

def test_node_drain_refuses_new_tasks(tmp_path):
    svc, srv = _node(tmp_path)
    tok = _dispatch_token()
    try:
        code, out = _req(srv.url + "/drain", "POST", {}, token=tok.raw)
        assert code == 200 and out["draining"] is True
        code, out = _req(srv.url + "/tasks", "POST",
                         {"actor_id": "a1", "task": "echo", "payload": {}},
                         token=tok.raw)
        assert code == 409 and "draining" in out["error"]
        assert svc.tasks_completed == 0
    finally:
        srv.shutdown(); srv.server_close()

def test_node_health_needs_no_auth(tmp_path):
    svc, srv = _node(tmp_path)
    try:
        code, out = _req(srv.url + "/health")
        assert code == 200 and out["status"] == "ok" and out["node_id"] == "node-1"
        code, out = _req(srv.url + "/nope")
        assert code == 404
    finally:
        srv.shutdown(); srv.server_close()

# ---- coordinator: registry, placement, execution (N2) ----
def _coordinator(tmp_path, n=2):
    coord = Coordinator(SECRET, str(tmp_path / "coord"),
                        heartbeat_interval=0.1, loss_timeout=0.3)
    servers = []
    for i in range(1, n + 1):
        svc, srv = _node(tmp_path, node_id=f"node-{i}")
        coord.register_node(f"node-{i}", srv.url)
        servers.append(srv)
    return coord, servers

def test_coordinator_places_by_load_and_runs_tasks(tmp_path):
    coord, servers = _coordinator(tmp_path, n=2)
    try:
        placed = [coord.place_actor(f"a{i}", {"i": i})["node"] for i in range(4)]
        assert placed == ["node-1", "node-2", "node-1", "node-2"]
        out = coord.run_task("a0", "sum_to", {"n": 5})
        assert out["status"] == "ok" and out["output"]["sum"] == 15
        # coordinator checkpoint of record advanced with the task
        assert coord.actor_state["a0"]["last_task"] == "sum_to"
        st = coord.status()
        assert st["tasks_completed"] == 1 and st["actors"] == 4
        assert st["actors_per_node"] == {"node-1": 2, "node-2": 2}
        assert st["chain_valid"] is True
    finally:
        for s in servers:
            s.shutdown(); s.server_close()
        coord.close()

def test_coordinator_goal_runs_across_nodes(tmp_path):
    coord, servers = _coordinator(tmp_path, n=2)
    try:
        specs = [{"actor_id": f"g{i}", "task": "sum_to",
                  "payload": {"n": i + 1}} for i in range(4)]
        out = coord.run_goal("goal-1", specs)
        assert out["all_accepted"] is True
        nodes_used = {r["node"] for r in out["results"].values()}
        assert nodes_used == {"node-1", "node-2"}
    finally:
        for s in servers:
            s.shutdown(); s.server_close()
        coord.close()

# ---- coordinator: node loss and re-placement (N3) ----
def test_coordinator_replaces_dead_node_actors_without_state_loss(tmp_path):
    coord, servers = _coordinator(tmp_path, n=2)
    try:
        for i in range(4):
            coord.place_actor(f"a{i}", {"i": i})
        coord.run_task("a0", "sum_to", {"n": 3})
        coord.run_task("a2", "sum_to", {"n": 4})
        before = {aid: dict(coord.actor_state[aid]) for aid in coord.placements}
        victim = coord.placements["a0"]
        victim_srv = servers[int(victim.split("-")[1]) - 1]
        victim_srv.shutdown(); victim_srv.server_close()  # the node is gone
        # a task for an actor on the dead node triggers detection,
        # re-placement of everything the node hosted, and one retry
        out = coord.run_task("a0", "sum_to", {"n": 100})
        assert out["status"] == "ok" and out["node"] != victim
        assert coord.inflight_retries == 1
        assert coord.nodes[victim]["alive"] is False
        assert coord.replacements == 2  # both actors the victim hosted
        # a later tick finds nothing left to lose on the dead node
        actions = coord.tick()
        assert actions["lost"] == [] and actions["state_loss"] == 0
        for aid, state in before.items():
            if aid == "a0":
                continue  # a0 advanced legitimately: its retried task ran
            for k, v in state.items():
                assert coord.actor_state[aid][k] == v
        # a0 kept its checkpointed keys through re-placement, then advanced
        assert coord.actor_state["a0"]["i"] == 0
        assert coord.actor_state["a0"]["last_output"] == {"n": 100, "sum": 5050}
        st = coord.status()
        assert st["actors_per_node"][victim] == 0
        assert sum(st["actors_per_node"].values()) == 4
    finally:
        for s in servers:
            try:
                s.shutdown(); s.server_close()
            except Exception:
                pass
        coord.close()

# ---- cluster status from a live cluster (N6) ----
def test_cluster_status_endpoint_from_live_cluster(tmp_path):
    root = str(tmp_path / "cluster")
    cluster = Cluster(root, n_nodes=2, secret=SECRET,
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        info = cluster.start()
        code, out = _req(info["url"] + "/health")
        assert code == 200 and out["nodes_alive"] == 2
        code, out = _req(info["url"] + "/cluster")
        assert code == 401
        tok = info["operator_token"]
        code, out = _req(info["url"] + "/goals", "POST",
                         {"goal": "live-goal",
                          "tasks": [{"actor_id": "w1", "task": "sum_to",
                                     "payload": {"n": 100}},
                                    {"actor_id": "w2", "task": "sum_to",
                                     "payload": {"n": 200}}]},
                         token=tok)
        assert code == 200 and out["all_accepted"] is True
        assert out["results"]["w1"]["output"]["sum"] == 5050
        code, st = _req(info["url"] + "/cluster", token=tok)
        assert code == 200
        assert len(st["nodes"]) == 2 and st["tasks_completed"] == 2
        assert st["halts"] == 0 and st["halted"] is False
        assert st["subject"] == "operator"
        code, out = _req(info["url"] + "/halt", "POST",
                         {"reason": "test halt"}, token=tok)
        assert code == 200 and out["halted"] is True
        code, st = _req(info["url"] + "/cluster", token=tok)
        assert st["halts"] == 1 and st["halted"] is True
    finally:
        cluster.stop()

def test_node_service_branches_and_http_edges(tmp_path):
    from agentfleet.node import boot_node
    svc, srv = boot_node("node-x", str(tmp_path / "nx"), SECRET)
    _serve(srv)
    tok = _dispatch_token()
    try:
        # direct service branches: auto-place on task, failed task
        # accounting, remove_actor
        out = svc.run_task("solo", "echo", {"x": 1})
        assert out["status"] == "ok" and "solo" in svc.actors
        out = svc.run_task("solo", "raise", {"message": "nope"})
        assert out["status"] == "error" and svc.tasks_failed == 1
        svc.remove_actor("solo")
        assert svc.actor_info("solo") is None
        with pytest.raises(PermissionError):
            svc.verify(None, "execute")
        # HTTP edges: actor read 200 and 404, Bearer auth, bad JSON,
        # missing field
        code, out = _req(srv.url + "/actors", "POST",
                         {"actor_id": "h1", "state": {"a": 1}}, token=tok.raw)
        assert code == 201
        req = urllib.request.Request(srv.url + "/actors/h1", method="GET")
        req.add_header("Authorization", f"Bearer {tok.raw}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            out = json.loads(resp.read().decode())
        assert out["state"] == {"a": 1}
        code, out = _req(srv.url + "/actors/ghost", token=tok.raw)
        assert code == 404 and "no such actor" in out["error"]
        code, out = _req(srv.url + "/actors", "POST", {"state": {}},
                         token=tok.raw)
        assert code == 400 and "missing field" in out["error"]
        req = urllib.request.Request(srv.url + "/tasks", data=b"{not json",
                                     method="POST")
        req.add_header("X-AgentFleet-Token", tok.raw)
        req.add_header("Content-Type", "application/json")
        try:
            urllib.request.urlopen(req, timeout=10)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        # ready file was written by boot_node and parses
        ready = json.loads((tmp_path / "nx" / "ready.json").read_text())
        assert ready["node_id"] == "node-x" and ready["url"] == srv.url
    finally:
        srv.shutdown(); srv.server_close()

def test_coordinator_halt_and_no_node_branches(tmp_path):
    coord, servers = _coordinator(tmp_path, n=1)
    try:
        with pytest.raises(PermissionError):
            coord.authenticate(None, "read")
        coord.place_actor("solo", {"i": 0})
        out = coord.halt("test halt", "tester")
        assert out["halted"] is True and coord.halts == 1
        with pytest.raises(RuntimeError):
            coord.run_task("solo", "echo", {})
    finally:
        for s in servers:
            s.shutdown(); s.server_close()
        coord.close()
    # placement with every node dead raises, naming the problem
    coord2, servers2 = _coordinator(tmp_path / "second", n=1)
    try:
        coord2.nodes["node-1"]["alive"] = False
        with pytest.raises(RuntimeError):
            coord2.place_actor("orphan", {})
    finally:
        for s in servers2:
            s.shutdown(); s.server_close()
        coord2.close()

def test_cluster_api_error_branches(tmp_path):
    root = str(tmp_path / "cluster3")
    cluster = Cluster(root, n_nodes=1, secret=SECRET)
    try:
        info = cluster.start()
        code, out = _req(info["url"] + "/bogus", token=info["operator_token"])
        assert code == 404
        req = urllib.request.Request(info["url"] + "/goals",
                                     data=b"[bad", method="POST")
        req.add_header("X-AgentFleet-Token", info["operator_token"])
        req.add_header("Content-Type", "application/json")
        try:
            urllib.request.urlopen(req, timeout=10)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        assert cluster.node_pid("node-1") > 0
    finally:
        cluster.stop()

def test_node_main_entrypoint_with_serve_loop_stubbed(tmp_path, monkeypatch):
    from unittest import mock
    import agentfleet.node as node_mod
    monkeypatch.delenv("AGENTFLEET_SECRET", raising=False)
    # no secret anywhere: main refuses with exit code 2
    assert node_mod.main(["--node-id", "n0", "--store-dir",
                          str(tmp_path / "n0")]) == 2
    # with a secret: boot, serve loop stubbed to return at once, clean
    # exit (shutdown stubbed too: the real shutdown waits for the
    # serve loop's event, which the stubbed loop never sets)
    with mock.patch.object(node_mod.NodeServer, "serve_forever",
                           lambda self: None), \
         mock.patch.object(node_mod.NodeServer, "shutdown",
                           lambda self: None), \
         mock.patch.object(node_mod.signal, "signal", lambda *a, **k: None):
        rc = node_mod.main(["--node-id", "n1", "--store-dir",
                            str(tmp_path / "n1"), "--secret", SECRET.decode(),
                            "--port", "0"])
    assert rc == 0
    ready = json.loads((tmp_path / "n1" / "ready.json").read_text())
    assert ready["node_id"] == "n1"

def test_coordinator_failed_task_and_api_halt_branches(tmp_path):
    coord, servers = _coordinator(tmp_path, n=1)
    try:
        out = coord.run_task("f1", "raise", {"message": "bad task"})
        assert out["status"] == "error" and coord.tasks_failed == 1
        assert coord.reputation.get("f1").raised == 1
        # tick while a node is merely slow (heartbeat refused by a dead
        # listener but inside the loss timeout) loses nothing
        coord.nodes["node-1"]["last_seen"] = time.time()
        actions = coord.tick()
        assert actions["lost"] == []
    finally:
        for s in servers:
            s.shutdown(); s.server_close()
        coord.close()

def test_cluster_killed_node_process_is_replaced(tmp_path):
    root = str(tmp_path / "cluster2")
    cluster = Cluster(root, n_nodes=3, secret=SECRET,
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        cluster.start()
        coord = cluster.coordinator
        for i in range(6):
            coord.place_actor(f"c{i}", {"i": i})
        coord.run_task("c0", "sum_to", {"n": 7})
        victim = coord.placements["c0"]
        cluster.kill_node(victim, sig=9)
        deadline = time.time() + 15
        lost = []
        while time.time() < deadline:
            actions = coord.tick()
            if actions["lost"]:
                lost = actions["lost"]
                break
            time.sleep(0.1)
        assert victim in lost
        assert coord.status()["actors_per_node"][victim] == 0
        out = coord.run_task("c0", "sum_to", {"n": 7})
        assert out["status"] == "ok" and out["node"] != victim
        assert coord.actor_state["c0"]["last_output"]["sum"] == 28
    finally:
        cluster.stop()
