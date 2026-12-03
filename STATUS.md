---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Quota/ranking-aware recommendations and benchmark
updated: 2026-12-03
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
- 2026-12-03: HU-16 wrote the HU-05 pilot runbook: paste-ready objectives, hand-checkable totals, checks and quota tables ([runbook](docs/hu-05-runbook.md)).
- 2026-12-03: HU-13 confirmed HU-12's admission fix and both egress profiles; admission still trusts stale quota readings, so HU-05 stays blocked ([report](docs/hu-13-recheck.md)).
- 2026-12-02: HU-11 rechecked folder recovery, deletion evidence and both Docker profiles; OpenCode quota admission still blocks HU-05 ([report](docs/hu-11-recheck.md)).
- Archived finished tasks: [docs/tasks-done.md](docs/tasks-done.md); older decisions: [docs/decisions.md](docs/decisions.md).

## Next
### Huo execution, repo and non-repo (HU)
- [ ] [HU-15] (Marco) Restore the OpenCode Go usage refresh on the host (after: HU-13)
  The stored Go reading is 179 h old: open Huo's Quotas page, read the OpenCode Go error and fix the key or subscription until the reading is minutes old.
- [x] [HU-16] 2026-12-03 Write the HU-05 pilot runbook (after: HU-14). [Runbook](docs/hu-05-runbook.md).
- [ ] [HU-05] (Marco) Approve and run the first controlled write pilot (after: HU-14, HU-15). Follow the [runbook](docs/hu-05-runbook.md).
  One disposable repo and one scratch work folder (document/data task). Check autonomous in-scope work, refused expansion, agreed handoff, verified artefacts or diff/tests/PR, cancellation. No production auto-merge.

### Later: adaptive selection and release (RL)
- [ ] [AD-01] Quota/ranking-aware recommendations and benchmark (after: HU-05)
  Use optional host signals with explained, revisable recommendations; compare single lead, handoffs and review against a single-agent baseline on code and non-code tasks.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-03] (Marco) Decide whether to publish the orchestration release (after: RL-02, AD-01)
  Review usefulness and safety evidence; publish only with explicit approval.

## Blockers
- HU-05 remains blocked on HU-15 (Marco): the host's OpenCode Go reading was a week old at HU-13, and since HU-14 admission refuses readings over 15 minutes old. The per-turn quote and floor are unmeasured estimates. Keep Huo orchestration writes disabled. See the [HU-13 recheck](docs/hu-13-recheck.md).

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
- 2026-12-03 (claude-code): HU-05 pilot, mandate refused "run_check ./" (invalid named check); the plan prompt explains each scope and scopes the mandate would refuse are now refused when the plan is drafted.
- 2026-12-03 (claude-code): HU-05 pilot, second plan refused for a bare-string artifact; the plan prompt now spells out the artifact shape and says not to request commit/open_pr (the policy always refuses them at the mandate).
- 2026-12-03 (claude-code): HU-05 pilot found the plan prompt never named the valid operations, so the lead wrote "read" and the plan was refused; the prompt and the error now list them (still strict).
- 2026-12-03 (claude-code): HU-16 wrote `docs/hu-05-runbook.md` (docs only); a managed job never pushes or opens a PR, so the runbook leaves the PR as a manual step.
- 2026-12-03 (claude-code): added HU-16 (HU-05 pilot runbook, docs only).
- 2026-12-03 (claude-code): HU-13 rechecked admission on Baton ef70b2d and both egress profiles; added HU-14 (stale quota readings) and HU-15 (Go refresh) before HU-05 ([report](docs/hu-13-recheck.md)).
- 2026-12-02 (codex): HU-11 passed both live egress probes and confirmed OpenCode quota is lost at host admission; HU-05 stays blocked ([report](docs/hu-11-recheck.md)).
- 2026-12-02 (claude-code): HU-09 closed after baton #203 (merged by hand after a doc conflict, so Baton did not tick it here).
- 2026-12-02 (codex): HU-04 rechecked the merged host and kept the pilot blocked on publication recovery, deletion evidence and provider limits. See the [report](docs/hu-04-audit.md).
