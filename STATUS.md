---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Connect OpenCode quota to Huo pilot admission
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
- 2026-12-02: HU-11 rechecked folder recovery, deletion evidence and both Docker profiles; OpenCode quota admission still blocks HU-05 ([report](docs/hu-11-recheck.md)).
- 2026-12-02: HU-09: all-or-nothing folder publication with a journal and undo, and deletion verified only with positive proof ([baton #203](https://github.com/Marcobm1/baton/pull/203)).
- 2026-12-02: HU-08: Huo workers run on a copy of their granted files, results need checked evidence and an AI-02 review, quota keeps a floor ([baton #187](https://github.com/Marcobm1/baton/pull/187)).
- Archived finished tasks: [docs/tasks-done.md](docs/tasks-done.md); older decisions: [docs/decisions.md](docs/decisions.md).

## Next
### Huo execution, repo and non-repo (HU)
- [x] [HU-11] 2026-12-02 Rechecked the repaired write-pilot controls (after: HU-09, HU-10). [Findings](docs/hu-11-recheck.md).
- [ ] [HU-12] Connect OpenCode quota to Huo pilot admission (after: HU-11)
  Wire the OpenCode Go window into the application quota lookup. Test real app admission with known, missing and insufficient quota, shared reservations and a distinct eligible worker and reviewer. Keep writes locked.
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-sol, medium
- [ ] [HU-13] Recheck integrated pilot admission and quota assumptions (after: HU-12)
  Repeat the HU-11 app probe and Docker checks on the intended locked profile. Record the provider pair, effective non-secret settings, and evidence for the per-turn quote and floor before deciding HU-05.
  Recommended: codex, gpt-6.2-astra, high
- [ ] [HU-05] (Marco) Approve and run the first controlled write pilot (after: HU-13)
  One disposable repo and one scratch work folder (document/data task). Check autonomous in-scope work, refused expansion, agreed handoff, verified artefacts or diff/tests/PR, cancellation. No production auto-merge.

### Later: adaptive selection and release (RL)
- [ ] [AD-01] Quota/ranking-aware recommendations and benchmark (after: HU-05)
  Use optional host signals with explained, revisable recommendations; compare single lead, handoffs and review against a single-agent baseline on code and non-code tasks.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-03] (Marco) Decide whether to publish the orchestration release (after: RL-02, AD-01)
  Review usefulness and safety evidence; publish only with explicit approval.

## Blockers
- HU-05 remains blocked on OpenCode quota admission and verification of the pilot budget (HU-12, HU-13). Keep Huo orchestration writes disabled. See the [HU-11 recheck](docs/hu-11-recheck.md).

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
- 2026-12-02 (codex): HU-11 passed both live egress probes and confirmed OpenCode quota is lost at host admission; HU-05 stays blocked ([report](docs/hu-11-recheck.md)).
- 2026-12-02 (claude-code): HU-09 closed after baton #203 (merged by hand after a doc conflict, so Baton did not tick it here).
- 2026-12-02 (codex): HU-04 rechecked the merged host and kept the pilot blocked on publication recovery, deletion evidence and provider limits. See the [report](docs/hu-04-audit.md).
- 2026-12-02 (claude-code): HU-08 closed after baton #187 (ticked by hand: a "Continue" follow-up, before baton GN-97 kept map links); HU-04's recheck is next.
- 2026-12-02 (claude-code): HU-06 closed after baton #186; ticked by hand because the run was a "Continue" follow-up without its map link (baton GN-97).
- 2026-12-02 (claude-code): HU-07 finished from Codex's WIP branch: reviewed it, fixed granted inputs being cut mid-JSON by the prompt budget, refused malformed snapshots and unsafe grants, added tests and docs (241 tests pass).
