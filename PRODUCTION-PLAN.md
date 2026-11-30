# AgentFleet Production Plan

Version: plan for releases v8 to v12.
Written: 2026-11-30.
Base state: AgentFleet 7.0.0, commit b285c16.
Purpose: take AgentFleet from a solid reference implementation to a state where a narrow production claim survives outside scrutiny.

## 1. Purpose and the claim rule

- This plan exists for one reason: every production claim must carry its evidence.
- No claim ships without the run that proves it.
- No run counts unless its checks were fixed before the run.
- The audit score never appears without the Jev readiness level beside it.
- The current pair, stated together everywhere: audit 220/220 on the defined benchmark, Jev readiness 1.11 of 3 on first call, re-scored 1.00 of 3.
- Jev overclaim risk at v7: 0.52, Review band.
- Jev biggest gaps at v7: deployment hardening and scale-and-ops.
- A target in this plan is a gate, never a result.
- A result is a number from a recorded run, with the run artefacts kept.
- If a gate fails, the claim does not ship and the failure is recorded.

## 2. Verified environment

All host facts below were checked live on 2026-11-30 at about 01:44 EST.
Method: SSH live checks for remote hosts, local exec for this VM.
Nothing in this table is assumed.

### This VM (muse)

- OS: Linux 7.0.0-44.
- /dev/kvm: absent.
- CPU virtualisation flag count: 0.
- CPU: 4 vCPU.
- RAM: 7.7 GiB.
- Python: 3.12.3.
- Docker: not installed.
- systemd user bus: unavailable.
- Role in this plan: control, CI, and coordination only.
- This VM never hosts a microVM and never carries a scale claim.

### BlackBoxV2

- Access: tailnet 100.83.221.65, SSH user jesunushno, key auth works.
- OS: Ubuntu, Linux 7.0.0-43-generic.
- /dev/kvm: present.
- KVM open test by the jesunushno user: passed, printed KVM OPEN OK.
- CPU: 8 threads.
- RAM: 14 GiB total, 8 GiB available at check time.
- Disk free: 113 GiB.
- Python: 3.14.4.
- Docker: 29.9.2 installed.
- User groups include docker and sudo.
- Uptime at check: 10 days.
- Fleet record: always-on.
- Role in this plan: microVM host, cluster node, SPIRE server candidate.

### BlackBoxV3

- Access: tailnet 100.111.94.8, SSH user jesunushno works.
- OS: Ubuntu, Linux 7.0.0-42-generic.
- /dev/kvm: present.
- CPU: 6 cores.
- RAM: 7.1 GiB.
- Disk free: 627 GiB.
- Python: 3.14.4.
- Docker: not found.
- Uptime at check: 20 days.
- Fleet record: WiFi only.
- Role in this plan: second cluster node, archive storage host candidate.
- Reason for the archive role: largest free disk in the fleet.

### BlackBox (Windows laptop)

- CPU: Core Ultra 7 255HX.
- GPU: RTX 5050.
- RAM: 15 GB.
- Fleet record: sleeps often.
- Role in this plan: none in the critical path.

### Dell R610

- Location: remote hub.
- RAM: 94 GiB.
- OS: Ubuntu.
- Fleet record: servers normally stopped.
- Not checked live in this round.
- Role in this plan: optional batch host only, never a dependency.

### Rejected and optional options

- Kaggle: rejected.
- Reason 1: kernels are ephemeral, so no soak and no stable cluster.
- Reason 2: no kernel-to-kernel networking, so no multi-host evidence.
- Reason 3: no KVM, so no microVM evidence.
- Reason 4: evidence from an ephemeral notebook is weak under scrutiny.
- Rented server: optional only, for a public always-on demo.
- Any spend is a hard stop and needs Jesun's explicit tap, under the FREE-ONLY rule.
- A normal VPS has no nested KVM, so it does not unlock microVM work.

## 3. Current state at v7

- Tests: 150 passed with SPIRE live.
- Coverage: 96 percent.
- Audit: 220/220 on the defined benchmark.
- Correction on record: the v6 audit was first reported as 190/190; its components sum to 200.
- Corrected audit progression: 100, 120, 140, 160, 180, 200, 220.
- Jev readiness: 1.11 of 3 on first call, re-scored 1.00 of 3.
- Jev wording for this level: solid reference implementation, not a production system.
- Open items at v7: microVM, true WORM storage, multi-host evidence, cross-organisation federation standard, single-host SVID key custody.
- Note on microVM: it was host-blocked on this VM only.
- BlackBoxV2 and BlackBoxV3 both have KVM, so that block is now removable.
- Note on the federation standard: it does not exist yet, in this project or outside it.

## 4. The claim ladder

Each step allows exactly the wording written here, and nothing wider.
Every wording names the workload, the scale, and the limit.

### Allowed today (v7)

- "A reference implementation of the four problems in Katelyn Lesse's essay, with measured evidence."
- "150 tests, 96 percent coverage, audit 220/220 on a benchmark whose checks were fixed before scoring."
- "Jev readiness 1.00 of 3 on re-score: a solid reference implementation, not a production system."
- "The cluster runs as real processes on one host, with real SPIRE SVIDs and mTLS between nodes."
- Not allowed today: production ready, production grade, distributed, immutable trace, microVM isolation.

### After v8

- Adds: "Reproducible from a clean checkout by a recorded CI run, with a checksummed release and a written rollback path."
- Still not allowed: any production wording, any multi-host wording.

### After v9

- Adds: "Runs as a cluster across three named hosts over Tailscale, with per-host SVID key custody and mTLS between hosts."
- Adds: "Survives a node kill, a host network loss, and a Raft leader loss across hosts, with the measured recovery numbers published."
- Still not allowed: production wording, microVM wording, WORM wording.

### After v10

- Adds: "Task code runs inside Firecracker microVMs on BlackBoxV2, with credentials held outside the VM and injected by the egress proxy."
- Adds the measured boot time and VM density from the v10 runs, and no larger numbers.
- Still not allowed: production wording, WORM wording.

### After v11

- Adds, Tier B only: "Trace archives are WORM-style: append-only on a separate host, under separate credentials, with hash anchors held on a second host."
- The word WORM without the suffix "-style" stays banned unless Tier A ships.
- Adds, Tier A only, if it ships: "Trace archives sit in object-lock storage" with the retention setting named.
- Still not allowed: unqualified production wording.

### After v12

- Allowed only if the v12 Jev gate passes: "Production-ready for the frozen workload named in the v8 claim freeze, at the scale measured in the v12 soak, on the hosts named in the evidence."
- The Jev readiness level and the overclaim risk print beside this sentence wherever it appears.
- If the gate fails, the v11 wording stays the widest claim.

## 5. Version plan

### v8: Hardening on this VM

Objective:
- Freeze the claim, make the build reproducible, and make failures rehearsed.
- Host assignment: this VM only.

Build list:
- Claim freeze document in the repo: the workload, the SLO, and the threat model, written down and versioned.
- Reproducible CI: one script that starts from a clean checkout and runs install, tests, coverage, and benchmarks.
- Release packaging: versioned artefact, checksums, changelog, and a rollback note.
- Observability pack: health endpoint checks, metrics, trace export, alert rules, and an operator runbook.
- Failure pack, each case scripted: disk full, corrupt checkpoint, clock skew, revoked certificate, partial network failure.
- Benchmark Category Q (production hardening) defined in BENCHMARK.md before any scoring run.

Evidence to produce:
- CI run log from a clean checkout, kept in the repo record.
- Release artefact with its checksum file.
- Failure pack results, one line per case: injected fault, observed behaviour, recovery result.
- Category Q check list, committed before the scoring run.

Acceptance gate (fixed before the run):
- Clean-checkout CI run passes end to end.
- All tests pass, 0 failures.
- Coverage stays at or above 96 percent, the v7 baseline.
- Every failure pack case ends in a safe state: no silent data loss, no task accepted on bad state.
- Category Q is committed before its first scoring run, with the commit order visible in git history.

Jev gate:
- One batched Jev call over the v8 evidence pack.
- Gate: no claim in the pack scores in the Escalate band.
- The readiness score is recorded whatever it is.

Claim unlocked:
- The v8 line in the claim ladder, and nothing wider.

### v9: Multi-host cluster

Objective:
- Move the cluster from one host to three hosts, and retire the single-host custody caveat.
- Host assignment: BlackBoxV2, BlackBoxV3, and this VM, over Tailscale.

Build list:
- Cluster deployment across the three hosts, one node per host at minimum.
- SPIRE server on BlackBoxV2.
- One SPIRE agent per host, so each host holds only its own SVID key material.
- mTLS between hosts, with the SPIFFE allowlist enforced as in v7.
- Cross-host chaos suite: node process kill, host network loss by taking Tailscale down on one node, Raft leader loss.
- WireGuard latency measurement between each host pair, published with the results.

Evidence to produce:
- Per-host SVID list, showing which host issued and holds each identity.
- Chaos run records per case, with detection time, re-placement count, state loss, and goal result.
- Latency table for the three host pairs, from the same runs.

Acceptance gate (fixed before the run):
- State loss: 0 in every chaos case.
- Committed placements lost on leader loss: 0.
- Every goal in the chaos suite completes, or the failure is recorded and the gate fails.
- A node presenting an SVID issued for another host is refused, with 0 work done.
- Key custody check: no host holds another host's SVID private key.

Jev gate:
- One batched Jev call over the v9 evidence pack, including the custody check.
- Gate: the single-host custody caveat is retired only if Jev scores the custody evidence in the Act band.

Claim unlocked:
- The v9 lines in the claim ladder.

### v10: microVM isolation

Objective:
- Run task code inside Firecracker microVMs, with the brain and hands split enforced by the VM boundary.
- Host assignment: BlackBoxV2 only.

Build list:
- Firecracker binary, checksum-verified against the official release sums, as done for SPIRE in v6.
- Kernel and rootfs build recorded step by step in the repo.
- Task runner that boots a microVM per task, or per task batch if the density run supports it.
- Credentials stay on the host side; the egress proxy injects them as in the v1 design.
- Escape and blast-radius test suite: code inside the VM attempts host file access, credential access, and network access outside the allowlist.
- Boot time and VM density measurement runs.

Evidence to produce:
- Checksum record for the Firecracker binary.
- Kernel and rootfs build record.
- Escape test results, one line per attempt.
- Boot time and density numbers from the recorded runs.

Acceptance gate (fixed before the run):
- Escape attempts succeeded: 0.
- Credentials found inside the VM: 0.
- Network calls outside the allowlist that succeeded: 0.
- Every task result from the VM path matches the process-runner result for the same task set.
- Boot time and density are published as measured, whatever they are.

Jev gate:
- One batched Jev call over the v10 evidence pack.
- Gate: the isolation claim ships only if Jev scores the escape evidence in the Act band.

Claim unlocked:
- The v10 lines in the claim ladder.

### v11: Trace immutability, two tiers

Objective:
- Give the trace an archive that an attacker on one host cannot rewrite quietly.
- Host assignment: BlackBoxV3 for Tier B; external object storage for Tier A, if it ships.

Tier A (true WORM):
- S3-compatible object-lock storage for trace archives.
- Ships only if a free route exists.
- If no free route exists, Tier A parks behind Jesun's spend tap, under the FREE-ONLY rule.
- Parked is a recorded state, not a failure and not a claim.

Tier B (WORM-style):
- Append-only archive on BlackBoxV3, under credentials separate from the cluster hosts.
- Filesystem immutability flags set on archived segments.
- Hash anchors for each segment copied to a second host.
- Labelled WORM-style in every document, page, and post. Never labelled WORM.

Build list:
- Segment archiver: closed trace segments move to the archive with their hash anchors.
- Anchor copier: anchors land on a second host at archive time.
- Restore drill script: archive restored and verified against anchors.
- Tamper drill script: one archived segment altered on purpose; the drill must detect and locate it.

Evidence to produce:
- Archive configuration record, with credentials separation stated.
- Restore drill timing and verification result.
- Tamper drill timing, plus the exact segment and offset located.
- For Tier A, if it ships: the object-lock retention setting, recorded.

Acceptance gate (fixed before the run):
- Restore drill: restored trace verifies against anchors, 0 mismatches.
- Tamper drill: the altered segment is detected and located, in every drill run.
- Tier B wording check: the string WORM appears without "-style" only inside sentences that ban it or inside the Tier A section.

Jev gate:
- One batched Jev call over the v11 evidence pack.
- Gate: Jev scores the Tier B wording as honest labelling, or the wording is rewritten and re-scored.

Claim unlocked:
- The v11 lines in the claim ladder.

### v12: Soak and outside check

Objective:
- Prove the system over time, under drills, and then let the outside grader decide the widest claim.
- Host assignment: BlackBoxV2, BlackBoxV3, and this VM.

Build list:
- 7-day soak across hosts: scheduled goals, certificate rotations, key rotations, node drains, and restarts, all on a written schedule.
- Incident drill during the soak: kill switch, halt, refusal of a late resume, and trace replay.
- Error budget report: goal success rate, failure count by cause, state loss count.
- Latency report: p95 for task acceptance and for recovery, from soak data.
- Full evidence pack assembled for Jev: v8 to v12 records in one place.

Evidence to produce:
- Soak log covering the full 7 days, with every incident and its resolution.
- Incident drill record, step by step.
- Error budget and p95 report, computed from the soak log.
- Jev grading record for the full pack.

Acceptance gate (fixed before the run):
- State loss across the whole soak: 0.
- Kill switch drill: after the halt, 0 tasks run, and a late approval does not resurrect the halted run.
- The production claim ships only if both Jev conditions hold: readiness at or above 2.5 of 3, and overclaim risk below 0.30.
- If either Jev condition fails, no production claim ships, and the failing number is published beside the v11 claim.

Jev gate:
- The v12 Jev call is the gate.
- Model version, token counts, question ids, and gate routes are logged, as in every round since v1.
- Jev never authorises the claim on its own; Jesun sees the numbers and the exact claim wording before anything public changes.

Claim unlocked:
- The v12 line in the claim ladder, only on a passed gate.
- On a passed gate, one update pass updates all public surfaces together: README, the live page, both PDFs, and the LinkedIn article.
- Every public change follows the exact-text preview rule: Jesun sees the exact wording first.

## 6. What stays unclaimed even after v12

- Cross-organisation federation as a standard: it does not exist, so no claim about it ships.
- This project's federation stays labelled as its own design, as it has been since v3.
- Any scale beyond the numbers measured in recorded runs.
- Any performance figure from a host that is not in the evidence.
- Any host not named in the evidence for the claim in question.
- Any workload outside the v8 claim freeze.
- Tier A WORM, if it stays parked: parked means unclaimed.

## 7. Risks and dependencies

- BlackBoxV2 and BlackBoxV3 availability: heavy runs need both hosts on.
- Jesun gets notice before any heavy run, in the same style as the standing BlackBox GPU rule, so he can keep the hosts on.
- BlackBoxV2 RAM: 8 GiB was available at check time, so v10 density targets must respect that ceiling.
- BlackBoxV3 is on WiFi only, so v9 latency numbers will include WiFi behaviour, and the plan publishes them as measured.
- BlackBox (Windows laptop) sleeps often, so it holds no role in the critical path.
- The Dell R610 is normally stopped, so it is never a dependency.
- FREE-ONLY: Tier A storage and any rented server are spends, and each needs Jesun's explicit tap before it starts.
- Public claims: any change to public claim wording follows the exact-text preview rule, with Jesun's tap on the final text.
- This VM has no KVM and no Docker, so no v10 work and no container evidence is ever claimed from it.
- Python versions differ across hosts (3.12.3 here, 3.14.4 on both BlackBox hosts), so the v9 deployment must pin and record the version used on each host.
