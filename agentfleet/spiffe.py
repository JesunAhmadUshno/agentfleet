"""v6: SPIFFE identity from real SPIRE-issued SVIDs.

Through v5, node identity was an HMAC token from the cluster
authority: the shape of workload identity (attenuated scopes,
expiry, actor and subject) without an issuer. v6 connects the
shape to a real issuer. A SPIRE server and agent run on this
machine (deploy/spire/), the agent attests with a join token, a
registration entry names the node workload, and the agent serves
an X.509 SVID whose URI SAN is the node's SPIFFE ID.

This module is the adapter, and it is deliberately small:

- parse_svid_spiffe_ids() reads a PEM or DER X.509 certificate
  with a minimal stdlib ASN.1 walker and returns the URI SANs.
  The SPIFFE ID a node presents therefore comes from certificate
  bytes a CA signed, never from a string this code invented; the
  integration test parses the actual certificate the SPIRE agent
  issued on this machine (saved as a test fixture, public cert
  only, no key material) and asserts the ID.
- fetch_svid() obtains a fresh SVID from a running SPIRE agent.
  The production path is the SPIFFE Workload API over gRPC,
  which the stdlib cannot speak; the adapter uses the agent's own
  CLI fetch against the agent socket (the same socket the
  Workload API serves), writes the SVID to a directory, and parses
  it with the same code path as the fixture test. That is an
  honest stdlib-shaped bridge, labelled as such.
- svid_node_identity() turns a parsed SVID into the identity
  record the cluster handshake carries: the SPIFFE ID as the node
  identity, the certificate fingerprint, and the issuer path. The
  v5 token layer stays on top: SPIFFE answers "which workload is
  this", the token still answers "what may it do, until when, for
  whom".

What this does not claim: join-token attestation is the weakest
SPIRE attestor (a bootstrap secret); production uses platform
attestors (cloud instance identity, Kubernetes service accounts).
The trust domain here is a local test domain on one machine.
mTLS between nodes, using the SVID as the TLS credential, is the
production form and remains mapped in SPEC.md, not shipped here.
"""
from __future__ import annotations
import base64, hashlib, os, subprocess, tempfile, time

# ---- minimal ASN.1 DER walking (enough for X.509 SAN extraction) ----
def _read_tlv(buf: bytes, pos: int) -> tuple[int, int, int]:
    """At buf[pos]: returns (tag, value_start, value_len)."""
    start = pos
    tag = buf[pos]
    pos += 1
    if tag & 0x1F == 0x1F:                      # multi-byte tag number
        while buf[pos] & 0x80:
            pos += 1
        pos += 1
    first = buf[pos]
    pos += 1
    if first & 0x80:
        n = first & 0x7F
        length = int.from_bytes(buf[pos:pos + n], "big")
        pos += n
    else:
        length = first
    return tag, pos, length

def _children(buf: bytes, start: int, end: int):
    """Yield (tag, elem_start, value_start, value_len) per element."""
    pos = start
    while pos < end:
        tag, vstart, vlen = _read_tlv(buf, pos)
        yield tag, pos, vstart, vlen
        pos = vstart + vlen

_SAN_OID_VALUE = bytes([0x55, 0x1D, 0x11])       # OID 2.5.29.17 body

def _pem_to_der(cert) -> bytes:
    if isinstance(cert, str):
        cert = cert.encode()
    if b"-----BEGIN CERTIFICATE-----" in cert:
        body = cert.split(b"-----BEGIN CERTIFICATE-----")[1]
        body = body.split(b"-----END CERTIFICATE-----")[0]
        return base64.b64decode(b"".join(body.split()))
    return cert

def parse_svid_spiffe_ids(cert) -> list[str]:
    """Extract URI subject-alt-names from an X.509 certificate.
    Accepts DER bytes or PEM (bytes or str). Raises ValueError on
    anything that does not parse as a certificate."""
    der = _pem_to_der(cert)
    tag, vstart, vlen = _read_tlv(der, 0)
    if tag != 0x30:
        raise ValueError("not a DER SEQUENCE: not a certificate")
    parts = list(_children(der, vstart, vstart + vlen))
    if not parts:
        raise ValueError("empty certificate")
    _, tbs_start, tbs_vstart, tbs_vlen = parts[0]
    tbs = der[tbs_start:tbs_vstart + tbs_vlen]
    _, tbs_body, tbs_body_len = _read_tlv(tbs, 0)
    ext_block = None
    for ctag, _, cvstart, cvlen in _children(tbs, tbs_body, tbs_body + tbs_body_len):
        if ctag == 0xA3:                        # [3] EXPLICIT extensions
            _, ivstart, ivlen = _read_tlv(tbs, cvstart)
            ext_block = tbs[ivstart:ivstart + ivlen]
            break
    if ext_block is None:
        return []
    ids: list[str] = []
    for _, estart, evstart, evlen in _children(ext_block, 0, len(ext_block)):
        ext = ext_block[estart:evstart + evlen]
        if _SAN_OID_VALUE not in ext:
            continue
        rel = evstart - estart                  # value offset inside the slice
        for otag, _, ovstart, ovlen in _children(ext, rel, rel + evlen):
            if otag != 0x04:                    # OCTET STRING value
                continue
            san = ext[ovstart:ovstart + ovlen]
            _, svstart, svlen = _read_tlv(san, 0)
            for gtag, _, gvstart, gvlen in _children(san, svstart, svstart + svlen):
                if gtag == 0x86:                # [6] uniformResourceIdentifier
                    ids.append(san[gvstart:gvstart + gvlen].decode("utf-8", "replace"))
    return ids

def cert_fingerprint(cert_pem) -> str:
    return hashlib.sha256(_pem_to_der(cert_pem)).hexdigest()

def svid_node_identity(cert_pem, node_id: str) -> dict:
    """The handshake identity record for a node, built only from
    certificate bytes: SPIFFE ID, fingerprint, and the node id the
    cluster knows it by. Raises if the certificate carries no
    SPIFFE ID at all."""
    ids = parse_svid_spiffe_ids(cert_pem)
    if not ids:
        raise ValueError("certificate carries no URI SAN: no SPIFFE ID")
    return {"node_id": node_id, "spiffe_id": ids[0], "all_san_uris": ids,
            "cert_sha256": cert_fingerprint(cert_pem),
            "identity_source": "x509-svid"}

def fetch_svid_set(agent_socket: str, spire_agent_binary: str,
                   out_dir: str | None = None,
                   expect_ids: list[str] | None = None,
                   timeout_s: float = 30.0) -> list[dict]:
    """Fetch every SVID the agent serves for this workload and parse
    each one with this module's own parser (v7). The agent serves one
    SVID per registered entry whose selectors match the caller; on
    this machine every cluster workload shares the unix uid selector,
    so one fetch returns the whole set (coordinator, nodes, and any
    other registered identity), each with its private key file and
    the shared trust bundle.

    Entry sync inside the agent is asynchronous: entries registered
    seconds ago may not be served yet. When expect_ids is given,
    the fetch retries until every expected SPIFFE ID is present or
    the timeout passes; the returned records state what was actually
    served, and a missing expected ID is visible by its absence,
    never invented.

    Honest scope, stated because it matters: the set is fetched by
    one process on one host, and the private keys land in one
    directory on that host. Production form is one agent per host
    serving only that host's workloads. The TLS layer (mtls.py) is
    where peer identity is actually enforced; possession of the set
    is a single-host test property, not the production shape."""
    out_dir = out_dir or tempfile.mkdtemp(prefix="agentfleet-svids-")
    os.makedirs(out_dir, exist_ok=True)
    deadline = time.time() + timeout_s
    while True:
        proc = subprocess.run(
            [spire_agent_binary, "api", "fetch", "x509",
             "-socketPath", agent_socket, "-write", out_dir],
            capture_output=True, text=True, timeout=30)
        if proc.returncode != 0:
            raise RuntimeError(
                f"SVID set fetch failed: {proc.stdout} {proc.stderr}".strip())
        records: list[dict] = []
        n = 0
        while True:
            cert_path = os.path.join(out_dir, f"svid.{n}.pem")
            if not os.path.exists(cert_path):
                break
            with open(cert_path, "rb") as f:
                pem = f.read()
            try:
                record = svid_node_identity(pem, node_id="")
            except ValueError:
                n += 1
                continue
            record["cert_path"] = cert_path
            key_path = os.path.join(out_dir, f"svid.{n}.key")
            record["key_path"] = key_path if os.path.exists(key_path) else None
            record["fetched_at"] = time.time()
            records.append(record)
            n += 1
        bundle_path = os.path.join(out_dir, "bundle.0.pem")
        for record in records:
            record["bundle_path"] = bundle_path if os.path.exists(bundle_path) else None
        if expect_ids:
            have = {r["spiffe_id"] for r in records}
            if set(expect_ids) <= have or time.time() >= deadline:
                return records
            time.sleep(1.0)
            continue
        return records

def pick_svid(records: list[dict], spiffe_id: str) -> dict:
    """Select one identity's record from a fetched set. Raises
    KeyError naming the IDs that were served when the wanted ID is
    not among them."""
    for record in records:
        if record["spiffe_id"] == spiffe_id:
            return record
    raise KeyError(f"no SVID served for {spiffe_id}; served: "
                   f"{sorted(r['spiffe_id'] for r in records)}")

def fetch_svid(agent_socket: str, spire_agent_binary: str,
               out_dir: str | None = None) -> dict:
    """Fetch a live SVID from a running SPIRE agent via its CLI and
    parse the result with this module's own parser. Returns the
    identity record plus the certificate path. Raises RuntimeError
    with the CLI output when the fetch fails; nothing is invented
    on failure."""
    out_dir = out_dir or tempfile.mkdtemp(prefix="agentfleet-svid-")
    os.makedirs(out_dir, exist_ok=True)
    proc = subprocess.run(
        [spire_agent_binary, "api", "fetch", "x509",
         "-socketPath", agent_socket, "-write", out_dir],
        capture_output=True, text=True, timeout=30)
    cert_path = os.path.join(out_dir, "svid.0.pem")
    if proc.returncode != 0 or not os.path.exists(cert_path):
        raise RuntimeError(f"SVID fetch failed: {proc.stdout} {proc.stderr}".strip())
    with open(cert_path, "rb") as f:
        pem = f.read()
    record = svid_node_identity(pem, node_id="")
    record["cert_path"] = cert_path
    record["fetched_at"] = time.time()
    return record
