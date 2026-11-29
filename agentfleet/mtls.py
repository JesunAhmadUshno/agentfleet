"""v7: mTLS transport between cluster nodes, with SPIRE SVIDs as
the TLS credentials.

Through v6, node and coordinator shared one cluster secret and the
node API ran over plain HTTP on localhost: the token layer decided
what a caller may do, but the transport itself authenticated
nobody. v6 proved a real SPIRE server and agent can issue X.509
SVIDs on this machine. v7 puts those SVIDs on the wire:

- Every node serves its API over TLS (stdlib ssl) with its own
  SVID as the server certificate, and REQUIRES a client
  certificate (ssl.CERT_REQUIRED) chained to the SPIRE trust
  bundle. A connection with no certificate, a certificate from a
  different CA, or plain HTTP fails the handshake before any
  application byte is read.
- Both sides then verify the peer's SPIFFE ID, parsed from the
  presented certificate's URI SAN, against an allowlist: a node
  accepts only the coordinator's SPIFFE ID; the coordinator
  accepts, per call, exactly the SPIFFE ID of the node it meant to
  call. A valid certificate carrying an unexpected SPIFFE ID is
  refused after the handshake with the presented ID named. The
  certificate proves which workload this is; the v5 token layer
  still decides what it may do.
- Rotation: SPIRE SVIDs here carry a one-hour TTL. A node can
  re-fetch its SVID from the agent and rebind its listener on the
  new certificate without losing actor state (the state lives in
  the NodeService, not the listener). What v7 tests is re-fetch
  plus listener restart with zero task loss, labelled exactly
  that; a hot swap of the listening socket's certificate with no
  listener restart is not claimed.

Identity naming: the trust domain is agentfleet.local; the
coordinator is spiffe://agentfleet.local/agentfleet/coordinator
and node <id> is spiffe://agentfleet.local/agentfleet/node/<id>.

Honest scope: all workloads run on one host under one uid, so the
SPIRE agent serves the whole SVID set to any local caller with
matching selectors, and the private keys sit in one fetch
directory on that host. The per-connection enforcement above is
real; the key custody is a single-host test property. Production
form is one SPIRE agent per host, each serving only its own
host's workloads. The shared-secret plain-HTTP mode remains
available for environments without SPIRE and is labelled the
weaker mode in every document that mentions it.
"""
from __future__ import annotations
import ssl
from dataclasses import dataclass

TRUST_DOMAIN = "agentfleet.local"

def coordinator_spiffe_id() -> str:
    return f"spiffe://{TRUST_DOMAIN}/agentfleet/coordinator"

def node_spiffe_id(node_id: str) -> str:
    return f"spiffe://{TRUST_DOMAIN}/agentfleet/node/{node_id}"

@dataclass
class SvidMaterial:
    """One workload's TLS credential set: certificate, private key,
    trust bundle, and the SPIFFE ID parsed from the certificate."""
    spiffe_id: str
    cert_path: str
    key_path: str
    bundle_path: str

    @classmethod
    def from_record(cls, record: dict) -> "SvidMaterial":
        if not record.get("key_path") or not record.get("bundle_path"):
            raise ValueError(f"SVID record for {record.get('spiffe_id')} "
                             "lacks a key or bundle path")
        return cls(spiffe_id=record["spiffe_id"],
                   cert_path=record["cert_path"],
                   key_path=record["key_path"],
                   bundle_path=record["bundle_path"])

def server_context(material: SvidMaterial) -> ssl.SSLContext:
    """TLS server context: present the SVID, require a client
    certificate chained to the trust bundle."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(material.cert_path, material.key_path)
    ctx.load_verify_locations(cafile=material.bundle_path)
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = False
    return ctx

def client_context(material: SvidMaterial) -> ssl.SSLContext:
    """TLS client context: present the SVID, require and verify the
    server's certificate against the trust bundle. Hostname checking
    stays off because the name being verified is a SPIFFE ID in the
    URI SAN, checked by peer_spiffe_ids after connect, not a DNS
    name."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=material.bundle_path)
    ctx.load_cert_chain(material.cert_path, material.key_path)
    return ctx

def peer_spiffe_ids(sock) -> list[str]:
    """The URI SANs of the peer certificate on a connected TLS
    socket: the SPIFFE IDs the peer actually presented, read from
    the handshake's certificate, not from any header."""
    cert = sock.getpeercert()
    if not cert:
        return []
    return [value for kind, value in cert.get("subjectAltName", ())
            if kind == "URI"]
