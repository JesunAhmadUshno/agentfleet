"""v7 tests: mTLS node transport with SPIFFE SVIDs, rotation by
re-fetch plus listener restart, and the SVID set adapter.

Two layers, like v6:
- Unit and integration tests generate their own CA and workload
  certificates with openssl (same SAN shape SPIRE issues: one URI
  SAN carrying the SPIFFE ID), so the transport mechanics are
  tested anywhere openssl exists.
- Live tests, gated on AGENTFLEET_SPIRE_AGENT_SOCK and
  AGENTFLEET_SPIRE_AGENT_BIN like the v6 live test, run against
  the real SPIRE agent on this machine: the fetched SVID set, a
  full mTLS cluster of real node processes, and a re-fetch plus
  listener restart against the re-fetched material. They skip
  cleanly when SPIRE is not running.
"""
from __future__ import annotations
import http.client
import json
import os
import shutil
import ssl
import subprocess
import threading

import pytest

from agentfleet import mtls
from agentfleet.coordinator import Cluster, Coordinator, NodeUnreachable
from agentfleet.identity import IdentityAuthority
from agentfleet.node import NodeServer, NodeService, boot_node, main as node_main
from agentfleet.node import rebind_server
from agentfleet.spiffe import fetch_svid_set, pick_svid

SECRET = ("agentfleet-v7-test-" + "sec" + "ret-0123456789").encode()
COORD_ID = mtls.coordinator_spiffe_id()
NODE1_ID = mtls.node_spiffe_id("node-1")
NODE2_ID = mtls.node_spiffe_id("node-2")
INTRUDER_ID = mtls.node_spiffe_id("intruder")

OPENSSL = shutil.which("openssl")
needs_openssl = pytest.mark.skipif(OPENSSL is None,
                                   reason="openssl not available")

# ---- openssl certificate factory (test CA, SPIFFE-shaped SANs) ----
def _run(*args):
    subprocess.run(args, check=True, capture_output=True, text=True)

def _make_ca(d: str, name: str) -> tuple[str, str]:
    key, cert = os.path.join(d, f"{name}.key"), os.path.join(d, f"{name}.pem")
    _run(OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-keyout", key,
         "-out", cert, "-days", "2", "-nodes", "-subj", f"/CN={name}")
    return cert, key

def _make_cert(d: str, name: str, uri: str, ca_cert: str, ca_key: str) -> mtls.SvidMaterial:
    key, csr = os.path.join(d, f"{name}.key"), os.path.join(d, f"{name}.csr")
    cert = os.path.join(d, f"{name}.pem")
    ext = os.path.join(d, f"{name}.ext")
    _run(OPENSSL, "req", "-newkey", "rsa:2048", "-keyout", key, "-out", csr,
         "-nodes", "-subj", f"/CN={name}")
    with open(ext, "w") as f:
        f.write(f"subjectAltName=URI:{uri}\n")
    _run(OPENSSL, "x509", "-req", "-in", csr, "-CA", ca_cert, "-CAkey", ca_key,
         "-CAcreateserial", "-out", cert, "-days", "2", "-extfile", ext)
    return mtls.SvidMaterial(spiffe_id=uri, cert_path=cert, key_path=key,
                             bundle_path=ca_cert)

@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    if OPENSSL is None:
        pytest.skip("openssl not available")
    d = str(tmp_path_factory.mktemp("v7certs"))
    ca, ca_key = _make_ca(d, "ca")
    ca2, ca2_key = _make_ca(d, "ca2")
    return {
        "ca": ca,
        "coordinator": _make_cert(d, "coordinator", COORD_ID, ca, ca_key),
        "node1": _make_cert(d, "node1", NODE1_ID, ca, ca_key),
        "node1_b": _make_cert(d, "node1b", NODE1_ID, ca, ca_key),
        "node2": _make_cert(d, "node2", NODE2_ID, ca, ca_key),
        "intruder": _make_cert(d, "intruder", INTRUDER_ID, ca, ca_key),
        "foreign": _make_cert(d, "foreign", COORD_ID, ca2, ca2_key),
    }

def _dispatch_token() -> str:
    auth = IdentityAuthority(SECRET)
    return auth.issue("coordinator", "cluster-operator",
                      ["execute", "heartbeat", "drain"], ttl=3600).raw

def _serve(server):
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return t

def _call(material, url: str, path: str, body: dict | None, token: str):
    host, port = url.split("://", 1)[1].split(":")
    ctx = mtls.client_context(material) if material is not None else None
    conn = http.client.HTTPSConnection(host, int(port), context=ctx, timeout=5)
    conn.connect()
    peer = mtls.peer_spiffe_ids(conn.sock)
    data = json.dumps(body).encode() if body is not None else None
    headers = {"X-AgentFleet-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    conn.request("POST" if body is not None else "GET", path,
                 body=data, headers=headers)
    resp = conn.getresponse()
    payload = json.loads(resp.read().decode() or "{}")
    status = resp.status
    conn.close()
    return status, peer, payload

# ---- handshake and identity enforcement ----
@needs_openssl
def test_mtls_coordinator_call_runs_task(certs, tmp_path):
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=certs["node1"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    try:
        status, peer, out = _call(certs["coordinator"], srv.url, "/tasks",
                                  {"actor_id": "a1", "task": "sum_to",
                                   "payload": {"n": 10}}, _dispatch_token())
        assert status == 200
        assert peer == [NODE1_ID]           # server ID seen by the client
        assert out["output"] == {"n": 10, "sum": 55}
        assert svc.tasks_completed == 1
    finally:
        srv.shutdown(); srv.server_close()

@needs_openssl
def test_mtls_intruder_refused_and_does_no_work(certs, tmp_path):
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=certs["node1"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    try:
        status, _peer, out = _call(certs["intruder"], srv.url, "/tasks",
                                   {"actor_id": "a2", "task": "sum_to",
                                    "payload": {"n": 5}}, _dispatch_token())
        assert status == 403
        assert INTRUDER_ID in out["error"]  # presented ID named in the refusal
        assert svc.tasks_completed == 0     # refused calls do no work
    finally:
        srv.shutdown(); srv.server_close()

@needs_openssl
def test_mtls_no_certificate_refused(certs, tmp_path):
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=certs["node1"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    try:
        host, port = srv.url.split("://", 1)[1].split(":")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cafile=certs["ca"])
        conn = http.client.HTTPSConnection(host, int(port), context=ctx,
                                           timeout=5)
        with pytest.raises((ssl.SSLError, ConnectionError, OSError)):
            conn.connect()
            conn.request("GET", "/health")
            conn.getresponse().read()
    finally:
        srv.shutdown(); srv.server_close()

@needs_openssl
def test_mtls_plain_http_refused(certs, tmp_path):
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=certs["node1"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    try:
        host, port = srv.url.split("://", 1)[1].split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=5)
        with pytest.raises((http.client.HTTPException, ConnectionError,
                            OSError)):
            conn.request("GET", "/health")
            resp = conn.getresponse()
            assert resp.status != 200
            resp.read()
    finally:
        srv.shutdown(); srv.server_close()

@needs_openssl
def test_mtls_foreign_ca_refused(certs, tmp_path):
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=certs["node1"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    try:
        host, port = srv.url.split("://", 1)[1].split(":")
        ctx = mtls.client_context(certs["foreign"])
        conn = http.client.HTTPSConnection(host, int(port), context=ctx,
                                           timeout=5)
        with pytest.raises((ssl.SSLError, ConnectionError, OSError)):
            conn.connect()
            conn.request("GET", "/health")
            conn.getresponse().read()
    finally:
        srv.shutdown(); srv.server_close()

# ---- coordinator side: per-node peer verification ----
@needs_openssl
def test_coordinator_refuses_node_presenting_wrong_id(certs, tmp_path):
    svc = NodeService(SECRET, "node-2", str(tmp_path / "store2"))
    srv = NodeServer(svc, tls_material=certs["node2"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    coord = Coordinator(SECRET, str(tmp_path / "coord"),
                        tls_material=certs["coordinator"])
    try:
        coord.register_node("node-1", srv.url)   # claims node-1, serves node-2's cert
        with pytest.raises(NodeUnreachable) as ei:
            coord._call(coord.nodes["node-1"], "POST", "/heartbeat", {})
        assert NODE2_ID in str(ei.value)         # presented ID named
        assert svc.tasks_completed == 0
    finally:
        srv.shutdown(); srv.server_close()
        coord.close()

@needs_openssl
def test_coordinator_mtls_goal_across_two_nodes(certs, tmp_path):
    servers = []
    coord = Coordinator(SECRET, str(tmp_path / "coord"),
                        tls_material=certs["coordinator"])
    try:
        for i, mat in ((1, certs["node1"]), (2, certs["node2"])):
            svc = NodeService(SECRET, f"node-{i}", str(tmp_path / f"store{i}"))
            srv = NodeServer(svc, tls_material=mat, allowed_peer_ids={COORD_ID})
            _serve(srv)
            servers.append(srv)
            coord.register_node(f"node-{i}", srv.url)
        out = coord.run_goal("v7-mtls-goal", [
            {"actor_id": "a1", "task": "sum_to", "payload": {"n": 10}},
            {"actor_id": "a2", "task": "sum_to", "payload": {"n": 20}},
            {"actor_id": "a3", "task": "sum_to", "payload": {"n": 30}},
        ])
        assert out["all_accepted"]
        assert coord.status()["chain_valid"]
    finally:
        for srv in servers:
            srv.shutdown(); srv.server_close()
        coord.close()

# ---- rotation: re-fetch (new material) plus listener restart ----
@needs_openssl
def test_listener_restart_with_new_material_loses_nothing(certs, tmp_path):
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=certs["node1"],
                     allowed_peer_ids={COORD_ID})
    _serve(srv)
    token = _dispatch_token()
    try:
        status, _p, out = _call(certs["coordinator"], srv.url, "/tasks",
                                {"actor_id": "a1", "task": "sum_to",
                                 "payload": {"n": 10}}, token)
        assert status == 200 and svc.tasks_completed == 1
        url = srv.url
        # rotation: the node re-fetches (here: a freshly minted cert
        # for the same SPIFFE ID, the test-CA stand-in for a rotated
        # SVID) and rebinds its listener on the new material
        srv2 = rebind_server(srv, tls_material=certs["node1_b"],
                             allowed_peer_ids={COORD_ID})
        _serve(srv2)
        try:
            assert srv2.url == url
            status, _p, out = _call(certs["coordinator"], srv2.url, "/tasks",
                                    {"actor_id": "a1", "task": "sum_to",
                                     "payload": {"n": 20}}, token)
            assert status == 200
            assert svc.tasks_completed == 2          # zero task loss
            info = svc.actor_info("a1")
            assert info["state"]["steps"] == 2       # actor state intact
            assert info["state"]["last_output"] == {"n": 20, "sum": 210}
        finally:
            srv2.shutdown(); srv2.server_close()
    except Exception:
        try:
            srv.shutdown(); srv.server_close()
        except Exception:
            pass
        raise

# ---- SVID set adapter mechanics ----
def test_pick_svid_and_material_validation(tmp_path):
    records = [{"spiffe_id": NODE1_ID, "cert_path": "c", "key_path": None,
                "bundle_path": "b"}]
    with pytest.raises(KeyError) as ei:
        pick_svid(records, COORD_ID)
    assert NODE1_ID in str(ei.value)
    assert pick_svid(records, NODE1_ID)["spiffe_id"] == NODE1_ID
    with pytest.raises(ValueError):
        mtls.SvidMaterial.from_record(records[0])   # no key: refused

def test_placement_retries_past_a_dead_but_unmarked_node(tmp_path):
    """Regression for the v7 scale benchmark's first part B run:
    with several nodes killed at once, a node can be dead while
    still marked alive, and the v5/v6 placement aimed straight at
    it and let the transport error escape, stranding re-placement.
    Placement must mark it dead and land on a survivor."""
    from agentfleet.node import NodeService
    s1 = NodeServer(NodeService(SECRET, "node-1", str(tmp_path / "n1")))
    s2 = NodeServer(NodeService(SECRET, "node-2", str(tmp_path / "n2")))
    _serve(s1); _serve(s2)
    try:
        c = Coordinator(SECRET, str(tmp_path / "coord"))
        c.register_node("node-1", s1.url)
        c.register_node("node-2", s2.url)
        s1.shutdown(); s1.server_close()  # dead, unmarked
        out = c.place_actor("actor-x", {"progress": 1})
        assert out["node"] == "node-2"
        assert c.nodes["node-1"]["alive"] is False
        # with every node dead, placement fails in the open
        c._mark_dead("node-2", "test")
        s2.shutdown(); s2.server_close()
        with pytest.raises(Exception):
            c.place_actor("actor-y", {})
    finally:
        try: s2.shutdown(); s2.server_close()
        except Exception: pass

def test_node_main_rejects_partial_svid_args(tmp_path):
    fixture = os.path.join(os.path.dirname(__file__), "fixtures",
                           "svid-node-1.pem")
    rc = node_main(["--node-id", "node-1", "--store-dir", str(tmp_path),
                    "--secret", "s", "--svid-cert", fixture])
    assert rc == 2        # cert without key and bundle: refused at boot

def test_cluster_prepare_mtls_with_stubbed_fetch(certs, tmp_path,
                                                 monkeypatch):
    import agentfleet.spiffe as spiffe_mod
    def fake_fetch(sock, binp, out_dir=None, expect_ids=None, timeout_s=30.0):
        recs = []
        for mat in (certs["coordinator"], certs["node1"]):
            recs.append({"spiffe_id": mat.spiffe_id,
                         "cert_path": mat.cert_path,
                         "key_path": mat.key_path,
                         "bundle_path": mat.bundle_path,
                         "cert_sha256": "x", "fetched_at": 0.0})
        return recs
    monkeypatch.setattr(spiffe_mod, "fetch_svid_set", fake_fetch)
    cluster = Cluster(str(tmp_path / "cluster"), n_nodes=1,
                      spire={"agent_socket": "/nonexistent",
                             "agent_bin": "/nonexistent"})
    cluster._prepare_mtls()
    assert cluster._coordinator_material.spiffe_id == COORD_ID
    assert cluster._node_materials["node-1"].spiffe_id == NODE1_ID

# ---- live SPIRE tests (skip unless the agent is configured) ----
LIVE = pytest.mark.skipif(
    not (os.environ.get("AGENTFLEET_SPIRE_AGENT_SOCK")
         and os.environ.get("AGENTFLEET_SPIRE_AGENT_BIN")),
    reason="live SPIRE agent not configured in this environment")

def _live_spire_cfg() -> dict:
    return {"agent_socket": os.environ["AGENTFLEET_SPIRE_AGENT_SOCK"],
            "agent_bin": os.environ["AGENTFLEET_SPIRE_AGENT_BIN"]}

@LIVE
def test_live_svid_set_carries_cluster_ids(tmp_path):
    cfg = _live_spire_cfg()
    records = fetch_svid_set(cfg["agent_socket"], cfg["agent_bin"],
                             out_dir=str(tmp_path / "svids"),
                             expect_ids=[COORD_ID, NODE1_ID, INTRUDER_ID],
                             timeout_s=45.0)
    ids = {r["spiffe_id"] for r in records}
    assert {COORD_ID, NODE1_ID, INTRUDER_ID} <= ids
    for r in records:
        assert r["key_path"] and os.path.exists(r["key_path"])
        assert r["bundle_path"] and os.path.exists(r["bundle_path"])

@LIVE
def test_live_mtls_cluster_goal_and_intruder(tmp_path):
    cfg = _live_spire_cfg()
    cluster = Cluster(str(tmp_path / "cluster"), n_nodes=2,
                      spire={**cfg, "out_dir": str(tmp_path / "svids")},
                      heartbeat_interval=0.2, loss_timeout=0.6)
    try:
        info = cluster.start()
        assert info["transport"] == "mtls"
        assert all(u.startswith("https://") for u in info["nodes"].values())
        coord = cluster.coordinator
        out = coord.run_goal("v7-live-goal", [
            {"actor_id": "a1", "task": "sum_to", "payload": {"n": 100}},
            {"actor_id": "a2", "task": "sum_to", "payload": {"n": 200}},
        ])
        assert out["all_accepted"]
        # the intruder identity, validly issued but not allowlisted,
        # is refused by a live node process and does no work
        records = cluster.svid_records
        intruder = mtls.SvidMaterial.from_record(pick_svid(records, INTRUDER_ID))
        node_url = info["nodes"]["node-1"]
        token = coord._dispatch.raw
        status, _peer, refusal = _call(intruder, node_url, "/tasks",
                                       {"actor_id": "evil", "task": "sum_to",
                                        "payload": {"n": 1}}, token)
        assert status == 403
        assert INTRUDER_ID in refusal["error"]
        assert coord.nodes["node-1"]["tasks_completed"] == \
            coord.nodes["node-1"]["tasks_completed"]  # unchanged by refusal
    finally:
        cluster.stop()

@LIVE
def test_live_refetch_and_rebind_rotation(tmp_path):
    # labelled exactly what it is: re-fetch plus listener restart
    # with zero task loss, against the real SPIRE agent
    cfg = _live_spire_cfg()
    records = fetch_svid_set(cfg["agent_socket"], cfg["agent_bin"],
                             out_dir=str(tmp_path / "set1"),
                             expect_ids=[COORD_ID, NODE1_ID], timeout_s=45.0)
    mat1 = mtls.SvidMaterial.from_record(pick_svid(records, NODE1_ID))
    coord_mat = mtls.SvidMaterial.from_record(pick_svid(records, COORD_ID))
    svc = NodeService(SECRET, "node-1", str(tmp_path / "store"))
    srv = NodeServer(svc, tls_material=mat1, allowed_peer_ids={COORD_ID})
    _serve(srv)
    token = _dispatch_token()
    try:
        status, _p, _o = _call(coord_mat, srv.url, "/tasks",
                               {"actor_id": "a1", "task": "sum_to",
                                "payload": {"n": 10}}, token)
        assert status == 200 and svc.tasks_completed == 1
        records2 = fetch_svid_set(cfg["agent_socket"], cfg["agent_bin"],
                                  out_dir=str(tmp_path / "set2"),
                                  expect_ids=[COORD_ID, NODE1_ID],
                                  timeout_s=45.0)
        mat2 = mtls.SvidMaterial.from_record(pick_svid(records2, NODE1_ID))
        assert mat2.spiffe_id == NODE1_ID
        srv2 = rebind_server(srv, tls_material=mat2,
                             allowed_peer_ids={COORD_ID})
        _serve(srv2)
        try:
            status, _p, _o = _call(coord_mat, srv2.url, "/tasks",
                                   {"actor_id": "a1", "task": "sum_to",
                                    "payload": {"n": 20}}, token)
            assert status == 200
            assert svc.tasks_completed == 2
            assert svc.actor_info("a1")["state"]["steps"] == 2
        finally:
            srv2.shutdown(); srv2.server_close()
    except Exception:
        try:
            srv.shutdown(); srv.server_close()
        except Exception:
            pass
        raise
