# Security model

Root of trust: the identity authority and the trace store. Both live
outside every sandbox and outside every agent. A compromised agent
cannot reach either one's internals through any API in this repo:
agents hold append-only trace handles, placeholder credentials only,
and tokens that can only attenuate.

Reporting: open an issue marked SECURITY. Do not include real
credentials in a report. This is a reference implementation: the
production substitutions (SPIFFE/SPIRE SVIDs, microVM runners, WORM
trace storage) are listed in the spec's production mapping table.
