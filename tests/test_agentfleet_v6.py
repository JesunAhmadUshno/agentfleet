"""v6 tests: Raft-replicated control plane (election safety,
majority commit, the committed/uncommitted durability split),
coordinator integration, SPIFFE identity from a real SPIRE-issued
SVID, and tamper-evident trace segment sealing. One or more tests
per v6 claim in the README and BENCHMARK category O."""
import json, os, sys, time
sys.path.insert(0, ".")
import pytest

from agentfleet.raft import RaftSim, RaftCluster, ControlPlaneClient
from agentfleet.coordinator import Coordinator, Cluster
from agentfleet.spiffe import (parse_svid_spiffe_ids, svid_node_identity,
                               cert_fingerprint, fetch_svid)
from agentfleet.observability import TraceStore, Span
from agentfleet.store import (SQLiteTraceStore, TraceSealer,
                              seal_records, verify_seals, SEAL_EVENT)

SECRET = b"agentfleet-v6-test-secret-0123456789abcdef"

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "svid-node-1.pem")
EXPECTED_SPIFFE_ID = "spiffe://agentfleet.local/agentfleet/node/node-1"

# ---- Raft: election safety (O1) ----
def test_raft_elects_one_leader_and_never_two_per_term():
    sim = RaftSim(3, seed=11)
    sim.run_for(3.0)
    leader = sim.leader()
    assert leader is not None
    for term, leaders in sim.leaders_by_term.items():
        assert len(leaders) == 1, f"term {term} had leaders {leaders}"

def test_raft_election_after_leader_death_keeps_one_leader_per_term():
    sim = RaftSim(3, seed=23)
    sim.run_for(2.0)
    first = sim.leader()
    assert first is not None
    sim.kill(first.node_id)
    sim.run_for(3.0)
    second = sim.leader()
    assert second is not None and second.node_id != first.node_id
    assert second.term > first.term
    for term, leaders in sim.leaders_by_term.items():
        assert len(leaders) == 1

# ---- Raft: majority commit and follower reads (O2) ----
def test_raft_commits_on_majority_and_followers_apply():
    sim = RaftSim(3, seed=5)
    sim.run_for(2.0)
    leader = sim.leader()
    assert leader is not None
    idx = leader.append_entry({"kind": "placement", "key": "placement:a1",
                               "value": "node-1"})
    sim.pump()
    sim.run_for(1.0)
    assert leader.commit_index >= idx
    for node in sim.nodes.values():
        state = node.committed_state()
        assert state["kv"].get("placement:a1") == "node-1"

def test_raft_write_rejected_on_follower_core():
    sim = RaftSim(3, seed=5)
    sim.run_for(2.0)
    follower = next(n for n in sim.nodes.values() if n.role != "leader")
    with pytest.raises(RuntimeError):
        follower.append_entry({"kind": "kv", "key": "x", "value": 1})

# ---- Raft: the durability split (O3) ----
def test_raft_committed_entry_survives_leader_death():
    sim = RaftSim(3, seed=31)
    sim.run_for(2.0)
    leader = sim.leader()
    leader.append_entry({"kind": "halt", "key": "halt",
                         "value": {"reason": "test"}})
    sim.pump()
    sim.run_for(1.0)
    assert leader.committed_state()["kv"].get("halt") == {"reason": "test"}
    sim.kill(leader.node_id)
    sim.run_for(3.0)
    new_leader = sim.leader()
    assert new_leader is not None
    assert new_leader.committed_state()["kv"].get("halt") == {"reason": "test"}

def test_raft_uncommitted_entry_is_never_reported_committed():
    sim = RaftSim(3, seed=41)
    sim.run_for(2.0)
    leader = sim.leader()
    assert leader is not None
    committed_before = leader.commit_index
    others = [n for n in sim.nodes.values() if n.node_id != leader.node_id]
    for other in others:
        sim.partition(leader.node_id, other.node_id)
    leader.append_entry({"kind": "kv", "key": "partitioned", "value": "x"})
    sim.pump()
    sim.run_for(1.0)
    # the isolated leader cannot reach a majority: nothing new commits,
    # and no replica, including the leader, reports the entry committed
    assert leader.commit_index == committed_before
    for node in sim.nodes.values():
        assert "partitioned" not in node.committed_state()["kv"]
        assert all(e.get("key") != "partitioned"
                   for e in node.committed_state()["entries"])
    sim.heal()

# ---- Raft: process replicas, redirect, leader kill (O3, O4) ----
def test_raft_cluster_processes_commit_redirect_and_survive_leader_kill(tmp_path):
    rc = RaftCluster(str(tmp_path / "raft"), n=3)
    rc.start()
    try:
        leader_id = rc.wait_leader(timeout=20)
        assert leader_id is not None
        out = rc.client.write({"kind": "placement", "key": "placement:a1",
                               "value": "node-2"})
        assert out["committed"] is True
        # a write addressed to a follower follows the redirect and commits
        follower_url = next(u for nid, u in rc.urls.items() if nid != leader_id)
        follower_client = ControlPlaneClient({leader_id: rc.urls[leader_id],
                                              "follower": follower_url})
        out2 = follower_client.write({"kind": "kv", "key": "via-follower",
                                      "value": 7})
        assert out2["committed"] is True
        state = rc.client.read()
        assert state["kv"].get("placement:a1") == "node-2"
        assert state["kv"].get("via-follower") == 7
        # kill the leader process: committed entries survive, a new
        # leader is elected, and the entries are readable from it
        rc.kill(leader_id, sig=9)
        new_leader = rc.wait_leader(timeout=20)
        assert new_leader is not None and new_leader != leader_id
        state2 = rc.client.read()
        assert state2["kv"].get("placement:a1") == "node-2"
        assert state2["kv"].get("via-follower") == 7
    finally:
        rc.stop()

# ---- Coordinator integration (O4) ----
def test_coordinator_commits_placements_and_halt_through_control_plane(tmp_path):
    rc = RaftCluster(str(tmp_path / "raft"), n=3)
    rc.start()
    cluster = Cluster(str(tmp_path / "cluster"), n_nodes=2, secret=SECRET)
    try:
        assert rc.wait_leader(timeout=20) is not None
        cluster.start()
        coord = cluster.coordinator
        coord.attach_control_plane(rc.client)
        out = coord.place_actor("actor-1", {"n": 1})
        assert out["node"] in ("node-1", "node-2")
        state = rc.client.read()
        assert state["kv"].get("placement:actor-1") == out["node"]
        rot = coord.record_rotation({"kid": "k2", "rotated_at": 123.0})
        assert rot["committed"] is True
        halted = coord.halt("v6 test halt", by="operator")
        assert halted["halted"] is True
        assert halted["control"]["committed"] is True
        state2 = rc.client.read()
        assert state2["kv"].get("halt", {}).get("reason") == "v6 test halt"
        assert coord.status()["control_plane"] is True
        assert coord.control_failures == 0
    finally:
        cluster.stop()
        rc.stop()

def test_coordinator_without_control_plane_behaves_as_v5(tmp_path):
    coord = Coordinator(SECRET, str(tmp_path / "coord"))
    try:
        out = coord._control_write("placement", "placement:x", "node-1")
        assert out == {"committed": True, "skipped": True}
        assert coord.status()["control_plane"] is False
    finally:
        coord.close()

# ---- SPIFFE: identity from a real SVID (O6) ----
def test_spiffe_fixture_is_a_real_svid_and_parses():
    with open(FIXTURE, "rb") as f:
        pem = f.read()
    ids = parse_svid_spiffe_ids(pem)
    assert ids == [EXPECTED_SPIFFE_ID]
    record = svid_node_identity(pem, "node-1")
    assert record["spiffe_id"] == EXPECTED_SPIFFE_ID
    assert record["cert_sha256"] == cert_fingerprint(pem)
    assert record["identity_source"] == "x509-svid"

def test_spiffe_parser_rejects_garbage():
    with pytest.raises(ValueError):
        parse_svid_spiffe_ids(b"this is not a certificate")
    with pytest.raises(ValueError):
        svid_node_identity(b"-----BEGIN CERTIFICATE-----\nAAAA\n"
                           b"-----END CERTIFICATE-----", "node-1")

@pytest.mark.skipif(
    not (os.environ.get("AGENTFLEET_SPIRE_AGENT_SOCK")
         and os.environ.get("AGENTFLEET_SPIRE_AGENT_BIN")),
    reason="live SPIRE agent not configured in this environment")
def test_spiffe_live_fetch_from_running_agent():
    # v7 note (2026-11-29): the v6 run's agent served exactly one
    # workload SVID, so "the first SVID served" was node-1. The v7
    # run's agent serves 12 SVIDs (coordinator, 10 nodes, intruder)
    # and the first served is arbitrary (it was the intruder's).
    # The test now fetches the set and picks the expected ID out of
    # it, which is the assertion the v6 test always meant: the
    # adapter parses the real node-1 SVID from a live agent.
    from agentfleet.spiffe import fetch_svid_set, pick_svid
    records = fetch_svid_set(os.environ["AGENTFLEET_SPIRE_AGENT_SOCK"],
                             os.environ["AGENTFLEET_SPIRE_AGENT_BIN"],
                             expect_ids={EXPECTED_SPIFFE_ID})
    record = pick_svid(records, EXPECTED_SPIFFE_ID)
    assert record["spiffe_id"] == EXPECTED_SPIFFE_ID

# ---- Trace sealing: tamper-evident, not WORM (O8) ----
def _records(n=250):
    store = TraceStore(b"seal-test-secret")
    for i in range(n):
        store.append(Span("t", f"s{i}", None, "agent", "EVENT", {"i": i}))
    return store.records()

def test_seal_records_and_verify_clean():
    records = _records(250)
    seals = seal_records(records, segment_size=100)
    assert len(seals) == 2
    assert seals[1]["prev_seal_hash"] == seals[0]["seal_hash"]
    out = verify_seals(records, seals, segment_size=100)
    assert out["ok"] is True and out["segments"] == 2

def test_seal_detects_and_locates_an_edit():
    records = _records(250)
    seals = seal_records(records, segment_size=100)
    tampered = [dict(r) for r in records]
    tampered[150] = dict(tampered[150], attrs={"i": 999999})
    tampered[150]["hash"] = "f" * 64
    out = verify_seals(tampered, seals, segment_size=100)
    assert out["ok"] is False
    assert out["bad_segment"] == 1

def test_sealer_anchors_into_sqlite_trace_and_verifies(tmp_path):
    store = SQLiteTraceStore(str(tmp_path / "trace.db"))
    try:
        for i in range(120):
            store.append(Span("t", f"s{i}", None, "agent", "EVENT", {"i": i}))
        sealer = TraceSealer(store, str(tmp_path / "seals"), segment_size=50)
        new = sealer.seal_complete_segments()
        assert len(new) == 2
        assert os.path.exists(str(tmp_path / "seals" / "segment-0000.json"))
        anchors = [r for r in store.records() if r["event"] == SEAL_EVENT]
        assert len(anchors) == 2
        assert anchors[0]["hash"] == new[0]["anchor_hash"]
        out = sealer.verify()
        assert out["ok"] is True
        # a second seal pass with no new complete segment seals nothing
        assert sealer.seal_complete_segments() == []
    finally:
        store.close()

def test_sealer_detects_edit_in_copied_records(tmp_path):
    store = SQLiteTraceStore(str(tmp_path / "trace.db"))
    try:
        for i in range(60):
            store.append(Span("t", f"s{i}", None, "agent", "EVENT", {"i": i}))
        sealer = TraceSealer(store, str(tmp_path / "seals"), segment_size=50)
        seals = sealer.seal_complete_segments()
        assert len(seals) == 1
        records = [dict(r) for r in store.records()]
        records[10] = dict(records[10], attrs={"i": -1})
        records[10]["hash"] = "0" * 64
        out = verify_seals(records, seals, segment_size=50)
        assert out["ok"] is False and out["bad_segment"] == 0
    finally:
        store.close()

# ---- branch coverage: replica HTTP layer, client failure paths ----
import threading, urllib.request, urllib.error
from agentfleet.raft import (RaftReplica, RaftServer, RaftNode,
                             ControlPlaneClient, main as raft_main)
from agentfleet.raft import _free_port

def _inprocess_replicas():
    ids = ["r1", "r2", "r3"]
    ports = {nid: _free_port() for nid in ids}
    urls = {nid: f"http://127.0.0.1:{ports[nid]}" for nid in ids}
    replicas, servers = {}, {}
    for nid in ids:
        rep = RaftReplica(nid, urls)
        rep.node.election_min, rep.node.election_max = 0.5, 1.0
        rep.node.heartbeat_interval = 0.05
        replicas[nid] = rep
        servers[nid] = RaftServer(rep, port=ports[nid])
        threading.Thread(target=servers[nid].serve_forever, daemon=True).start()
        threading.Thread(target=rep._tick_loop, daemon=True).start()
    return replicas, servers, urls

def _wait_leader(replicas, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        for rep in replicas.values():
            if rep.node.role == "leader":
                return rep
        time.sleep(0.05)
    return None

def test_raft_replica_http_layer_end_to_end():
    replicas, servers, urls = _inprocess_replicas()
    try:
        leader = _wait_leader(replicas)
        assert leader is not None
        out = leader.write({"kind": "kv", "key": "http", "value": 42})
        assert out["committed"] is True
        follower = next(r for r in replicas.values() if r.node.role != "leader")
        # a follower write reports not committed and names the leader
        fout = follower.write({"kind": "kv", "key": "nope", "value": 0},
                              timeout=1.0)
        assert fout["committed"] is False and fout.get("leader_url")
        # HTTP surface: health, status, read on the follower
        import json as _json
        def get(url):
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status, _json.loads(resp.read().decode())
        code, health = get(urls[follower.node_id] + "/health")
        assert code == 200 and health["status"] == "ok"
        code, st = get(urls[follower.node_id] + "/status")
        assert st["node"] == follower.node_id
        code, rd = get(urls[follower.node_id] + "/read")
        assert rd["kv"].get("http") == 42
        code, msg = _req_post(urls[follower.node_id] + "/raft/msg",
                              {"type": "bogus"})
        assert code == 200 and msg["ok"] is True
        # 404 and bad-JSON branches
        try:
            get(urls[follower.node_id] + "/nope")
            raise AssertionError("expected 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
        req = urllib.request.Request(urls[follower.node_id] + "/write",
                                     data=b"not json", method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        try:
            _req_post(urls[follower.node_id] + "/nope", {})
            raise AssertionError("expected 404")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        for rep in replicas.values():
            rep._stop.set()
        for srv in servers.values():
            srv.shutdown(); srv.server_close()

def _req_post(url, body):
    import json as _json
    data = _json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, _json.loads(resp.read().decode())

def test_raft_client_with_no_live_replicas():
    client = ControlPlaneClient({"rX": "http://127.0.0.1:1"})
    out = client.write({"kind": "kv", "key": "x", "value": 1}, timeout=1.0)
    assert out["committed"] is False
    assert client.leader_url() is None
    statuses = client.statuses()
    assert "error" in statuses["rX"]
    with pytest.raises(RuntimeError):
        client.read()

def test_raft_main_entrypoint_with_serve_stubbed(tmp_path, monkeypatch):
    monkeypatch.setattr(RaftServer, "serve_forever", lambda self: None)
    rc = raft_main(["--id", "r9", "--port", "0",
                    "--peers", "r9=http://127.0.0.1:9",
                    "--ready-dir", str(tmp_path)])
    assert rc == 0
    ready = json.loads((tmp_path / "ready.json").read_text())
    assert ready["node"] == "r9" and ready["url"].startswith("http://127.0.0.1:")

def test_spiffe_fetch_failure_is_an_error_not_an_invention(tmp_path):
    with pytest.raises(RuntimeError):
        fetch_svid("/tmp/no-such-agent.sock", "/bin/false",
                   out_dir=str(tmp_path))

def test_verify_seals_detects_chain_and_seal_tampering():
    records = _records(250)
    seals = seal_records(records, segment_size=100)
    broken = [dict(s) for s in seals]
    broken[1]["prev_seal_hash"] = "0" * 64
    out = verify_seals(records, broken, segment_size=100)
    assert out["ok"] is False and out["bad_segment"] == 1
    forged = [dict(s) for s in seals]
    forged[0]["seal_hash"] = "1" * 64
    out2 = verify_seals(records, forged, segment_size=100)
    assert out2["ok"] is False and out2["bad_segment"] == 0
    out3 = verify_seals(records[:120], seals, segment_size=100)
    assert out3["ok"] is False

def test_coordinator_fails_closed_when_control_plane_is_down(tmp_path):
    coord = Coordinator(SECRET, str(tmp_path / "coord"))
    try:
        coord.nodes["node-1"] = {"node_id": "node-1",
                                  "url": "http://127.0.0.1:1", "alive": True,
                                  "last_seen": time.time(), "actors": set(),
                                  "tasks_completed": 0, "tasks_failed": 0}
        coord.attach_control_plane(
            ControlPlaneClient({"rX": "http://127.0.0.1:1"}))
        with pytest.raises(RuntimeError):
            coord.place_actor("actor-x", {"n": 1})
        assert coord.control_failures >= 1
        halted = coord.halt("plane down halt", by="operator")
        assert halted["halted"] is True
        assert halted["control"]["committed"] is False
        rot_failed = False
        try:
            coord.record_rotation({"kid": "k9"})
        except RuntimeError:
            rot_failed = True
        assert rot_failed
    finally:
        coord.close()

def test_raft_partition_heals_and_new_writes_commit():
    sim = RaftSim(3, seed=53)
    sim.run_for(2.0)
    leader = sim.leader()
    assert leader is not None
    others = [n for n in sim.nodes.values() if n.node_id != leader.node_id]
    for other in others:
        sim.partition(leader.node_id, other.node_id)
    sim.run_for(2.0)                     # the majority side elects its own
    sim.heal()
    sim.run_for(3.0)
    current = sim.leader()
    assert current is not None
    idx = current.append_entry({"kind": "kv", "key": "after-heal", "value": 1})
    sim.pump()
    sim.run_for(1.0)
    assert current.commit_index >= idx
    for term, leaders in sim.leaders_by_term.items():
        assert len(leaders) == 1

# ---- Raft core branch tests: direct message driving ----
from agentfleet.raft import RaftNode

def _node(nid="r1", peers=("r2", "r3"), seed=3):
    sent = []
    node = RaftNode(nid, list(peers), lambda p, m: sent.append((p, m)),
                    seed=seed, election_min=10.0, election_max=11.0)
    return node, sent

def test_raft_node_message_branches():
    node, sent = _node()
    node.term = 5
    # stale-term vote request is denied
    node.on_request_vote({"from": "r2", "term": 3, "last_index": -1,
                          "last_term": 0}, now=1.0)
    assert sent[-1][1]["granted"] is False
    # a vote reply from a higher term steps the node down
    node.role = "candidate"
    node.on_vote_reply({"from": "r2", "term": 9, "granted": True}, now=1.0)
    assert node.term == 9 and node.role == "follower"
    # a vote reply in the wrong role is ignored
    node.on_vote_reply({"from": "r2", "term": 9, "granted": True}, now=1.0)
    # append from a stale term is refused
    node.on_append({"from": "r2", "term": 3, "prev_index": -1,
                    "prev_term": 0, "entries": [], "leader_commit": -1},
                   now=1.0)
    assert sent[-1][1]["success"] is False
    # append whose prev does not match is refused
    node.on_append({"from": "r2", "term": 9, "prev_index": 4,
                    "prev_term": 9, "entries": [], "leader_commit": -1},
                   now=1.0)
    assert sent[-1][1]["success"] is False
    # conflicting entries truncate the follower log
    node.log = [{"term": 1, "entry": {"key": "a"}},
                {"term": 1, "entry": {"key": "b"}}]
    node.on_append({"from": "r2", "term": 9, "prev_index": 0,
                    "prev_term": 1,
                    "entries": [{"term": 9, "entry": {"key": "c"}}],
                    "leader_commit": 1}, now=1.0)
    assert [e["entry"]["key"] for e in node.log] == ["a", "c"]
    assert node.commit_index == 1 and node.kv.get("c") is None
    # append_reply: higher term steps a leader down; failure decrements
    node.role = "leader"
    node.on_append_reply({"from": "r2", "term": 12, "success": True,
                          "match": 0}, now=1.0)
    assert node.role == "follower" and node.term == 12
    node.role = "leader"
    node.term = 12
    node.next_index = {"r2": 3}
    node.on_append_reply({"from": "r2", "term": 12, "success": False,
                          "match": -1}, now=1.0)
    assert node.next_index["r2"] == 2
    # commit attempt as a non-leader is a no-op; dead nodes ignore all
    node.role = "follower"
    node._try_commit()
    node.dead = True
    node.tick(now=100.0)
    node.handle({"type": "append", "from": "r2", "term": 99,
                 "prev_index": -1, "prev_term": 0, "entries": [],
                 "leader_commit": -1}, now=100.0)
    assert node.term == 12

def test_raft_single_node_cluster_elects_itself():
    sent = []
    node = RaftNode("solo", [], lambda p, m: sent.append((p, m)), seed=1,
                    election_min=0.1, election_max=0.2)
    node.tick(now=1.0)
    assert node.role == "leader"
    idx = node.append_entry({"kind": "kv", "key": "solo", "value": 1})
    assert node.commit_index == idx
    assert node.committed_state()["kv"] == {"solo": 1}

def test_raft_replica_send_to_unknown_peer_and_write_timeout():
    from agentfleet.raft import RaftReplica
    rep = RaftReplica("r1", {"r1": "http://127.0.0.1:1"})
    rep._send("ghost", {"type": "append"})      # unknown peer: dropped
    rep2 = RaftReplica("r1", {"r1": "http://127.0.0.1:1",
                              "r2": "http://127.0.0.1:1",
                              "r3": "http://127.0.0.1:1"})
    rep2.node.role = "leader"
    rep2.node.term = 1
    out = rep2.write({"kind": "kv", "key": "stuck", "value": 1},
                     timeout=0.3)
    assert out["committed"] is False and out.get("timeout") is True

def test_spiffe_str_input_and_extensionless_cert():
    with open(FIXTURE) as f:
        pem_text = f.read()
    assert parse_svid_spiffe_ids(pem_text) == [EXPECTED_SPIFFE_ID]
    # a DER SEQUENCE wrapping one empty SEQUENCE: parses as a
    # certificate shape with no extensions, so no IDs, not an error
    assert parse_svid_spiffe_ids(bytes([0x30, 0x02, 0x30, 0x00])) == []

def test_raft_client_write_via_follower_only_follows_redirect():
    replicas, servers, urls = _inprocess_replicas()
    try:
        leader = _wait_leader(replicas)
        assert leader is not None
        follower = next(r for r in replicas.values()
                        if r.node_id != leader.node_id)
        only_follower = ControlPlaneClient({"only": urls[follower.node_id]})
        out = {"committed": False}
        for _ in range(3):              # a leader change mid-write is retried
            out = only_follower.write({"kind": "kv", "key": "redirected",
                                       "value": 9})
            if out["committed"]:
                break
            leader = _wait_leader(replicas)
            follower = next(r for r in replicas.values()
                            if r.node_id != leader.node_id)
            only_follower = ControlPlaneClient(
                {"only": urls[follower.node_id]})
        assert out["committed"] is True
        assert leader.node.kv.get("redirected") == 9
        assert servers[leader.node_id].url.startswith("http://127.0.0.1:")
        # a client that only knows the follower's URL cannot resolve
        # the leader's name to a URL it does not hold: None, honestly
        assert only_follower.leader_url() is None
        full = ControlPlaneClient(urls)
        assert full.leader_url() == urls[leader.node_id]
    finally:
        for rep in replicas.values():
            rep._stop.set()
        for srv in servers.values():
            srv.shutdown(); srv.server_close()

def test_raft_cluster_discovery_on_dead_urls(tmp_path):
    rc = RaftCluster(str(tmp_path / "raft"), n=3)
    rc.urls = {"rX": "http://127.0.0.1:1"}
    assert rc.leader_id() is None
    assert rc.wait_leader(timeout=0.3) is None

def test_coordinator_call_to_erroring_node_names_the_error(tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    class Bad(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_POST(self):
            body = b"plain failure, not json"
            self.send_response(500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Bad)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    coord = Coordinator(SECRET, str(tmp_path / "coord"))
    try:
        coord.register_node("node-1", f"http://127.0.0.1:{srv.server_address[1]}")
        with pytest.raises(Exception) as ei:
            coord.place_actor("actor-err", {"n": 1})
        assert "answered 500" in str(ei.value)
    finally:
        srv.shutdown(); srv.server_close()
        coord.close()

def test_store_write_failure_paths_clean_up(tmp_path, monkeypatch):
    from agentfleet.store import DiskSnapshotStore, persist_fleet
    from agentfleet.scheduler import Scheduler
    def boom(*a, **k):
        raise OSError("simulated replace failure")
    snaps = DiskSnapshotStore(str(tmp_path / "snaps"))
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        snaps.put("a1", {"x": 1})
    sched = Scheduler(max_workers=2)
    sched.create_actor("a1", state={"x": 1})
    with pytest.raises(OSError):
        persist_fleet(str(tmp_path / "fleet"), sched)
    monkeypatch.undo()
    store = SQLiteTraceStore(str(tmp_path / "trace.db"))
    try:
        for i in range(60):
            store.append(Span("t", f"s{i}", None, "agent", "EVENT", {"i": i}))
        sealer = TraceSealer(store, str(tmp_path / "seals"), segment_size=50)
        monkeypatch.setattr(os, "replace", boom)
        with pytest.raises(OSError):
            sealer.seal_complete_segments()
    finally:
        store.close()
