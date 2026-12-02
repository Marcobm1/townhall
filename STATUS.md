---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Repair folder publication and deletion evidence
updated: 2026-12-02
updated_by: codex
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
- 2026-12-02: HU-08: Huo workers run on a copy of their granted files, results need checked evidence and an AI-02 review, quota keeps a floor ([baton #187](https://github.com/Marcobm1/baton/pull/187)).
- 2026-12-02: HU-06: Huo fences orchestration attempts (approval at start and publication, durable queue binding, Stop recovery) ([baton #186](https://github.com/Marcobm1/baton/pull/186)).
- 2026-12-02: HU-07: colleague turns read only host-supplied granted snapshots over prompt-only transports, gated by live provider signals; reports keep unknown usage distinct from zero ([journal](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
- Archived finished tasks: [docs/tasks-done.md](docs/tasks-done.md); older decisions: [docs/decisions.md](docs/decisions.md).

## Next
### Huo execution, repo and non-repo (HU)
- [ ] [HU-09] Repair folder publication and deletion evidence (after: HU-04)
  Make multi-file publication recoverable and distinguish confirmed deletion from unavailable storage. Test a mid-publication I/O failure, restart, retry and unavailable folder or commit through the host service.
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-10] Enforce pilot provider network and budget limits (after: HU-04)
  Verify restricted destinations, turn caps and quota headroom for workers and colleagues sharing a provider. Record the pilot profile and evidence with writes locked.
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-11] Recheck the repaired write-pilot controls (after: HU-09, HU-10)
  Independently repeat the HU-04 checks on the integrated revision and verify the pilot configuration. Record the gate decision.
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-05] (Marco) Approve and run the first controlled write pilot (after: HU-11)
  One disposable repo and one scratch work folder (document/data task). Check autonomous in-scope work, refused expansion, agreed handoff, verified artefacts or diff/tests/PR, cancellation. No production auto-merge.

### Later: adaptive selection and release (RL)
- [ ] [AD-01] Quota/ranking-aware recommendations and benchmark (after: HU-05)
  Use optional host signals with explained, revisable recommendations; compare single lead, handoffs and review against a single-agent baseline on code and non-code tasks.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-03] (Marco) Decide whether to publish the orchestration release (after: RL-02, AD-01)
  Review usefulness and safety evidence; publish only with explicit approval.

## Blockers
- HU-05 remains blocked on HU-09 through HU-11. Keep Huo orchestration writes disabled. See the [audit findings](docs/hu-04-audit.md#findings-that-block-hu-05).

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
- 2026-12-02 (codex): HU-04 rechecked the merged host and kept the pilot blocked on publication recovery, deletion evidence and provider limits. See the [report](docs/hu-04-audit.md).
- 2026-12-02 (claude-code): HU-08 closed after baton #187 (ticked by hand: a "Continue" follow-up, before baton GN-97 kept map links); HU-04's recheck is next.
- 2026-12-02 (claude-code): HU-06 closed after baton #186; ticked by hand because the run was a "Continue" follow-up without its map link (baton GN-97).
- 2026-12-02 (claude-code): HU-07 finished from Codex's WIP branch: reviewed it, fixed granted inputs being cut mid-JSON by the prompt budget, refused malformed snapshots and unsafe grants, added tests and docs (241 tests pass).
- 2026-12-01 (codex): HU-04 reviewed both repositories and recorded write-pilot blockers and verification gaps in the [audit](docs/hu-04-audit.md).
- 2026-12-01 (claude-code): HU-03 closed after baton PRs #171 and #173; it had stayed open here and was run three times (#172 closed as a duplicate).
