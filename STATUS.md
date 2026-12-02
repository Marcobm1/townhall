---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Fence Huo attempts and recover run state
updated: 2026-12-02
updated_by: claude-code
open_source: true
tags: [tooling, ai-agents, multi-agent]
links:
  Architecture: docs/architecture.md
  Release guide: docs/release.md
  Orchestration vision: docs/orchestration-vision.md
  Orchestration action plan: docs/orchestration-plan.md
  History: docs/history.md
  Future ideas: docs/ideas.md
  Huo / Baton: https://github.com/Marcobm1/baton
---

## Done recently
- 2026-12-02: HU-07: colleague turns read only host-supplied granted snapshots over prompt-only transports, gated by live provider signals; reports keep unknown usage distinct from zero ([journal](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
- 2026-12-01: HU-03: orchestration interface on Huo's `/townhall` page, tested for a repository and a work folder ([baton #171](https://github.com/Marcobm1/baton/pull/171), [#173](https://github.com/Marcobm1/baton/pull/173)).
- 2026-12-01: RL-02: release guide with install/demo/export, permission warnings, threat model, secrets, licenses, limitations and rollback; loopback web UI now blocks DNS rebinding ([release guide](docs/release.md)).
- Archived finished tasks: [docs/tasks-done.md](docs/tasks-done.md); older decisions: [docs/decisions.md](docs/decisions.md).

## Next
### Huo execution, repo and non-repo (HU)
- [ ] [HU-06] Fence Huo attempts and recover run state (after: HU-03)
  Address approval at start and publication, durable queue binding, and Stop recovery in the [HU-04 findings](docs/hu-04-audit.md#hu-06--huo-authorization-and-recovery).
  Verify with deterministic clock and restart checks for queued work, interrupted transitions, and duplicate delivery.
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-08] Enforce Huo containment and evidence review (after: HU-06, HU-07)
  Integrate scoped workspaces, safe artifact publication, AI-02 review, and defensible quota reservations. Verify repo and folder runs through the normal service with test providers and disposable inputs.
  Bumping the Town Hall pin breaks `_draft_plan`: colleagues now need a prompt-only transport, `Artifact` text snapshots instead of a path, grants, and `ProviderSignals` ([HU-07](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-04] Independent audit of permissions and recovery (after: HU-03, AI-03, HU-06, HU-07, HU-08)
  Initial review and hermetic checks are in the [HU-04 report](docs/hu-04-audit.md). Recheck the integrated containment, approval, evidence, recovery and budget controls before clearing the write-pilot gate.
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-05] (Marco) Approve and run the first controlled write pilot (after: HU-04)
  One disposable repo and one scratch work folder (document/data task). Check autonomous in-scope work, refused expansion, agreed handoff, verified artefacts or diff/tests/PR, cancellation. No production auto-merge.

### Later: adaptive selection and release (RL)
- [ ] [AD-01] Quota/ranking-aware recommendations and benchmark (after: HU-05)
  Use optional host signals with explained, revisable recommendations; compare single lead, handoffs and review against a single-agent baseline on code and non-code tasks.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-03] (Marco) Decide whether to publish the orchestration release (after: RL-02, AD-01)
  Review usefulness and safety evidence; publish only with explicit approval.

## Blockers
- HU-05 is blocked by [HU-04 findings](docs/hu-04-audit.md). Keep Huo orchestration writes disabled until HU-06 and HU-08 close (HU-07 closed 2026-12-02) and HU-04 rechecks the integrated controls.

## Decisions
- 2026-12-02 (claude-code): HU-07 admits colleague and reviewer turns only on prompt-only transports with host-supplied granted snapshots and provider signals; standalone `workflow-pilot` stops before calling a model ([journal](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
- 2026-12-01 (claude-code): RL-02 keeps the web UI login-free but loopback-only by default: a loopback server rejects non-loopback `Host` headers, and non-loopback binds or unisolated `run` workspaces print warnings ([release guide](docs/release.md#4-permissions-and-warnings)).
- 2026-12-01 (codex): RL-01 stores registered work-folder snapshots and attempt results in SQLite and exposes a fixed copy worker ([journal](docs/orchestration-journal.md#rl-01-standalone-execution-backend)).
- 2026-12-01 (claude-code): AI-03 pilot refuses non-`read_artifact` or out-of-grant plans before installation, never dispatches tasks, and ends with Stop; handoffs commit on colleague agreement only ([journal](docs/orchestration-journal.md#ai-03-read-only-pilot-with-two-model-families)).
- 2026-12-01 (antigravity): HU-02 connects `WorkflowCoordinator` via versioned `HostRunnerAdapter` and duck-typed `HuoBridgeClient`, pausing on conflicts and separating enqueue from completion ([journal](docs/orchestration-journal.md#hu-02-host-runner-adapter-and-result-reconciliation)).
- 2026-12-01 (antigravity): HU-01 reuses Huo's single `TaskStore`/`Runner`, CH-07 thread links and hardened Docker sandbox (`tasks.policy_key`, `host_mandates`/`host_attempts`), enforcing DS-03 checks 3–6 and disabling auto-merge (`Marcobm1/baton` PR #170).
- 2026-12-01 (antigravity): AI-02 enforces host-resolved evidence and reviewer independence fail-closed, and prevents council consensus from accepting a result without task evidence ([journal](docs/orchestration-journal.md#ai-02-evidence-based-reviews-and-council-bridge)).
- 2026-12-01 (antigravity): AI-01 refuses edit-capable providers (`gemini`) on unisolated non-repo workspaces and binds authoritative workflow IDs/epochs outside model JSON ([journal](docs/orchestration-journal.md#ai-01-read-only-lead-adapter)).

## Log
- 2026-12-02 (claude-code): HU-07 finished from Codex's WIP branch: reviewed it, fixed granted inputs being cut mid-JSON by the prompt budget, refused malformed snapshots and unsafe grants, added tests and docs (241 tests pass).
- 2026-12-01 (codex): HU-04 reviewed both repositories and recorded write-pilot blockers and verification gaps in the [audit](docs/hu-04-audit.md).
- 2026-12-01 (claude-code): HU-03 closed after baton PRs #171 and #173; it had stayed open here and was run three times (#172 closed as a duplicate).
- 2026-12-01 (claude-code): RL-02 added `docs/release.md` and `SECURITY.md`, a DNS-rebinding `Host` check in `townhall serve`, CLI warnings for non-loopback binds and unisolated workspaces, and tests; wheel built and smoke-tested.
- 2026-12-01 (codex): RL-01 added the standalone host client with exact owner authorization, transactional copies, scoped evidence and refusal/recovery tests.
- 2026-12-01 (claude-code): AI-03 added `townhall workflow-pilot` (`workflow_pilot.py`), ran 6 real Claude Code/Codex pilots (2 full handoffs, 4 fail-closed stops), fixed lead prompt shapes/TTL/checkpoint wording, saved evidence in `docs/pilots/ai-03/`.
