# SPIRE for AgentFleet nodes (v6)

This directory holds the SPIRE configuration and setup route that
the v6 evidence run used on the build machine. It is the real
thing: an official SPIRE server and agent, a real registration
entry, and a real X.509 SVID. The AgentFleet adapter that consumes
the SVID is `agentfleet/spiffe.py`.

## What ran (2026-11-29, evidence in the repo AUDIT.md)

- SPIRE v1.16.0, official GitHub release asset
  `spire-1.16.0-linux-amd64-musl.tar.gz` (70,187,551 bytes),
  SHA256 `7bcf5e167151a1fc58293768462b44e155ba8784214582aefa6adf18c633d1d5`,
  verified against the release's published sum file before use.
  First download attempt arrived truncated through the proxy
  (16,200,007 bytes) and was discarded; the verified copy came
  from a direct resumable download.
- Server: `server.conf.template`, trust domain
  `agentfleet.local`, sqlite datastore, join-token node attestor.
- Agent: `agent.conf.template`, attested with a one-time join
  token for agent ID `spiffe://agentfleet.local/node-1`.
- Entry: parent `spiffe://agentfleet.local/node-1`, workload
  `spiffe://agentfleet.local/agentfleet/node/node-1`, selector
  `unix:uid:0`.
- Fetch: `spire-agent api fetch x509` returned a real SVID with
  URI SAN `spiffe://agentfleet.local/agentfleet/node/node-1`,
  issued by the server CA (O = AgentFleet Test), one-hour TTL.
  The certificate (public cert only, no key) is saved in the repo
  at `tests/fixtures/svid-node-1.pem`; the adapter test parses the
  SPIFFE ID out of those exact bytes.

## Reproduce

```sh
sh deploy/spire/setup-spire.sh /tmp/spire-dist
BIN=/tmp/spire-dist/spire-1.16.0/bin
# write server.conf from the template, then:
$BIN/spire-server run -config server.conf
$BIN/spire-server token generate -spiffeID spiffe://agentfleet.local/node-1
# write agent.conf from the template with that token, then:
$BIN/spire-agent run -config agent.conf
$BIN/spire-server entry create \
  -parentID spiffe://agentfleet.local/node-1 \
  -spiffeID spiffe://agentfleet.local/agentfleet/node/node-1 \
  -selector unix:uid:0
$BIN/spire-agent api fetch x509 -socketPath /tmp/afspire/agent.sock
```

## Two traps this run hit, kept on record

- Unix socket paths cap at about 108 bytes. The agent socket
  cannot live deep inside a workspace path; it lives in
  `/tmp/afspire/` here.
- The agent refuses a config that sets both `insecure_bootstrap`
  and `trust_bundle_path`. Pick one. The first boot script in
  this run also had a healthcheck that matched the word "healthy"
  inside "not healthy" and reported a dead agent as up; the
  corrected check matches the exact healthy line. Both flaws were
  in our harness, not in SPIRE, and both are recorded in AUDIT.md.

## Honest scope

Join-token attestation is a bootstrap mechanism, the weakest
SPIRE attestor; production uses platform attestation. The trust
domain is local and single-machine. Nodes here present the SVID
identity in the cluster handshake record while the v5 token layer
still authorises actions; mTLS between nodes with the SVID as
the TLS credential is the production form (SPEC.md mapping).
