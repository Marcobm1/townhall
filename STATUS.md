---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Run HU-05 objective A again after Baton runs named checks
updated: 2026-12-10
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
- 2026-12-08: Baton GN-184 added `.baton/preflight.json` with the quick checks CI runs.
- 2026-12-04: HU-05 pilot run: B, C and Stop passed and every control held; A blocked on host-run checks ([report](docs/hu-05-pilot-report.md)).
- 2026-12-03: HU-16 wrote the HU-05 pilot runbook: paste-ready objectives, hand-checkable totals, checks and quota tables ([runbook](docs/hu-05-runbook.md)).
- Archived finished tasks: [docs/tasks-done.md](docs/tasks-done.md); older decisions: [docs/decisions.md](docs/decisions.md).

## Next
### Huo execution, repo and non-repo (HU)
- [ ] [HU-15] (Marco) Restore the OpenCode Go usage refresh on the host (after: HU-13)
  The stored Go reading is 179 h old: open Huo's Quotas page, read the OpenCode Go error and fix the key or subscription until the reading is minutes old.
- [ ] [HU-17] Run HU-05 objective A again after Baton runs named checks
  The 2026-12-04 pilot passed B, C and Stop, but A could not finish: "python -m pytest -q passes" had only the worker's
  word ([report](docs/hu-05-pilot-report.md)). Once Baton GN-129 runs named checks and attaches their output as evidence,
  repeat objective A exactly as in the runbook (writes on only with Marco's OK, then off) and update the report's first row.
  2026-12-07: Marco approved the re-run, and Baton GN-130 set up `unit-tests` for `Marcobm1/pilot-sandbox`. It waits for a reviewer
  from a second provider: Codex once its week resets (2026-12-10), or OpenCode after Baton GN-137.
  2026-12-10: not run from a Baton task: restarting Huo to switch writes on kills the task (it is Huo's child),
  and approving needs Huo's signed-in session ([report](docs/hu-05-pilot-report.md#hu-17-re-run-attempt-2026-12-10)).
  Run it from Marco's own Claude Code/Desktop session with Huo signed in in the browser (or Marco clicks).
  Check: report's first row updated, writes off again afterwards.
  Recommended: claude-code, opus, high
- [ ] [HU-05] (Marco) Approve and run the first controlled write pilot (after: HU-14, HU-15). Follow the [runbook](docs/hu-05-runbook.md).
  One disposable repo and one scratch work folder (document/data task). Check autonomous in-scope work, refused expansion, agreed handoff, verified artefacts or diff/tests/PR, cancellation. No production auto-merge.
  Ran 2026-12-04 (claude-code at Marco's request): B, C, Stop passed; A failed on unverifiable tests ([report](docs/hu-05-pilot-report.md)).

### Later: adaptive selection and release (RL)
- [ ] [AD-01] Quota/ranking-aware recommendations and benchmark (after: HU-05, HU-17)
  Use optional host signals with explained, revisable recommendations; compare single lead, handoffs and review against a single-agent baseline on code and non-code tasks.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-03] (Marco) Decide whether to publish the orchestration release (after: RL-02, AD-01)
  Review usefulness and safety evidence; publish only with explicit approval.

## Blockers
- HU-05 is not a clean pass: objective A must be re-run (HU-17) from an interactive session, not a Huo-launched task. Huo orchestration writes are off again. OpenCode is off in orchestration (no sandbox credentials, Baton GN-128). See the [pilot report](docs/hu-05-pilot-report.md).

## Decisions
- 2026-12-04 (claude-code): HU-05 pilot keeps the 25% floor and per-turn quotes (no attempt neared its reservation; readings are whole percents) and Codex replaces OpenCode as reviewer until GN-128 ([report](docs/hu-05-pilot-report.md)).
- 2026-12-02 (claude-code): HU-07 admits colleague and reviewer turns only on prompt-only transports with host-supplied granted snapshots and provider signals; standalone `workflow-pilot` stops before calling a model ([journal](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
- 2026-12-01 (claude-code): RL-02 keeps the web UI login-free but loopback-only by default: a loopback server rejects non-loopback `Host` headers, and non-loopback binds or unisolated `run` workspaces print warnings ([release guide](docs/release.md#4-permissions-and-warnings)).
- 2026-12-01 (codex): RL-01 stores registered work-folder snapshots and attempt results in SQLite and exposes a fixed copy worker ([journal](docs/orchestration-journal.md#rl-01-standalone-execution-backend)).
- 2026-12-01 (claude-code): AI-03 pilot refuses non-`read_artifact` or out-of-grant plans before installation, never dispatches tasks, and ends with Stop; handoffs commit on colleague agreement only ([journal](docs/orchestration-journal.md#ai-03-read-only-pilot-with-two-model-families)).
- 2026-12-01 (antigravity): HU-02 connects `WorkflowCoordinator` via versioned `HostRunnerAdapter` and duck-typed `HuoBridgeClient`, pausing on conflicts and separating enqueue from completion ([journal](docs/orchestration-journal.md#hu-02-host-runner-adapter-and-result-reconciliation)).
- 2026-12-01 (antigravity): HU-01 reuses Huo's single `TaskStore`/`Runner`, CH-07 thread links and hardened Docker sandbox (`tasks.policy_key`, `host_mandates`/`host_attempts`), enforcing DS-03 checks 3–6 and disabling auto-merge (`Marcobm1/baton` PR #170).
- 2026-12-01 (antigravity): AI-02 enforces host-resolved evidence and reviewer independence fail-closed, and prevents council consensus from accepting a result without task evidence ([journal](docs/orchestration-journal.md#ai-02-evidence-based-reviews-and-council-bridge)).

## Log
- 2026-12-10 (claude-code): HU-17 stopped before starting: a Huo-launched task cannot switch writes on (restart kills it) or sign in; documented in the [report](docs/hu-05-pilot-report.md#hu-17-re-run-attempt-2026-12-10).
- 2026-12-08 (claude-code): Baton GN-184: added `.baton/preflight.json` (ruff, pytest, `baton check STATUS.md`); all pass on main, ~50 s.
- 2026-12-07 (claude-code): HU-17 note: re-run approved by Marco; named checks ready (Baton GN-130); waits for a second-provider reviewer.
- 2026-12-04 (claude-code): ran the HU-05 pilot; B, C and Stop passed, A blocked on host-run checks; ten findings fixed in townhall #37–39 and Baton #239, #241, #242; added HU-17 ([report](docs/hu-05-pilot-report.md)).
- 2026-12-03 (claude-code): HU-05 pilot, mandate refused "run_check ./" (invalid named check); the plan prompt explains each scope and scopes the mandate would refuse are now refused when the plan is drafted.
- 2026-12-03 (claude-code): HU-05 pilot, second plan refused for a bare-string artifact; the plan prompt now spells out the artifact shape and says not to request commit/open_pr (the policy always refuses them at the mandate).
