---
name: Town Hall
status: active
priority: medium
summary: Add on-demand debates between AI models to your own orchestrator or agent harness. Embed Town Hall in Python or run it from the command line.
next: Prepare an offline adoption test from a repository link
updated: 2026-12-30
updated_by: codex
open_source: true
tags: [tooling, ai-agents, multi-agent]
links:
  Playground: https://marcobm1.github.io/townhall/
  Integration guide: docs/integrate.md
  Team roadmap: docs/team-roadmap.md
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
### Agent integration (IN)
- [ ] [IN-07] Prepare an offline adoption test from a repository link (after: IN-06)
  Prepare standalone Python, Node and document tasks with a scoring sheet for [step 4](docs/agent-integration-plan.md#4-measure-adoption-and-decision-quality-before-adding-more-interfaces). Include one mid-debate intervention and verify all three offline with synthetic inputs.
  Recommended: codex, gpt-6.2-sol, high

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

### Deliberation and workflow contracts (DV)
- [ ] [DV-06] Add fast, challenge and audit protocols (after: DV-02)
  Scope and tests in docs/team-roadmap.md (DV-06).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-07] Add creative, decision and tutoring protocols (after: DV-06)
  Scope and tests in docs/team-roadmap.md (DV-07).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-08] Apply owner input at round boundaries (after: DV-03)
  Scope and tests in docs/team-roadmap.md (DV-08).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-09] Link claims and flag stalled rounds (after: DV-08)
  Scope and tests in docs/team-roadmap.md (DV-09).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-10] Validate edited plan revisions (after: DV-04)
  Scope and tests in docs/team-roadmap.md (DV-10).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-11] Classify failures and bound recovery (after: DV-10)
  Scope and tests in docs/team-roadmap.md (DV-11).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-12] Simulate a mandate before dispatch (after: DV-10)
  Scope and tests in docs/team-roadmap.md (DV-12).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-13] Request bounded read-only councils (after: DV-11, HU-05, HU-17)
  Scope and tests in docs/team-roadmap.md (DV-13).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-14] Compare independent solution candidates (after: DV-12, HU-05, HU-17)
  Scope and tests in docs/team-roadmap.md (DV-14).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-15] Audit the entire delivery independently (after: DV-10)
  Scope and tests in docs/team-roadmap.md (DV-15).
  Recommended: codex, gpt-6.2-sol, high
- [ ] [DV-16] Score team outcomes with sample sizes (after: AD-01)
  Scope and tests in docs/team-roadmap.md (DV-16).
  Recommended: codex, gpt-6.2-sol, high

## Blockers
- HU-05 is not a clean pass: objective A must be re-run (HU-17) from an interactive session, not a Huo-launched task. Huo orchestration writes are off again. OpenCode is off in orchestration (no sandbox credentials, Baton GN-128). See the [pilot report](docs/hu-05-pilot-report.md).

## Decisions
- 2026-12-30 (codex): [Live rooms](docs/integrate.md#live-rooms) report prompt inclusion, reserve at most one extra turn per reviewer and restrict optional GitHub snapshots to the loopback UI with explicit sharing consent.
- 2026-12-29 (codex): Publish only static, scripted examples on Pages. Tool detection and live reviews stay local. Explicit selections skip the guest vote by default ([guide](docs/integrate.md#before-a-live-review)).
- 2026-12-04 (claude-code): HU-05 pilot keeps the 25% floor and per-turn quotes (no attempt neared its reservation; readings are whole percents) and Codex replaces OpenCode as reviewer until GN-128 ([report](docs/hu-05-pilot-report.md)).
- 2026-12-02 (claude-code): HU-07 admits colleague and reviewer turns only on prompt-only transports with host-supplied granted snapshots and provider signals; standalone `workflow-pilot` stops before calling a model ([journal](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
- 2026-12-01 (claude-code): RL-02 keeps the web UI login-free but loopback-only by default: a loopback server rejects non-loopback `Host` headers, and non-loopback binds or unisolated `run` workspaces print warnings ([release guide](docs/release.md#4-permissions-and-warnings)).
- 2026-12-01 (codex): RL-01 stores registered work-folder snapshots and attempt results in SQLite and exposes a fixed copy worker ([journal](docs/orchestration-journal.md#rl-01-standalone-execution-backend)).
- 2026-12-01 (claude-code): AI-03 pilot refuses non-`read_artifact` or out-of-grant plans before installation, never dispatches tasks, and ends with Stop; handoffs commit on colleague agreement only ([journal](docs/orchestration-journal.md#ai-03-read-only-pilot-with-two-model-families)).
- 2026-12-01 (antigravity): HU-02 connects `WorkflowCoordinator` via versioned `HostRunnerAdapter` and duck-typed `HuoBridgeClient`, pausing on conflicts and separating enqueue from completion ([journal](docs/orchestration-journal.md#hu-02-host-runner-adapter-and-result-reconciliation)).

## Log
- 2026-12-30 (codex): Added eight [Claude versions](https://marcobm1.github.io/townhall/#plan/claude) and keyboard selection. Verified 48 version and effort combinations in each picker, 342 tests, Ruff and installed Python and Node consumers. No model calls.
- 2026-12-30 (codex): Updated the [demo](https://marcobm1.github.io/townhall/) and local model controls. Verified 112 plans at six widths, three CLI catalogs, Ruff, 341 tests and installed Python and Node consumers. No model calls.
- 2026-12-30 (codex): Published three [room views](https://marcobm1.github.io/townhall/) and added a local model sidebar. Checked 11 rosters at three widths, the OpenCode catalog, Ruff, 336 tests and installed Python and Node consumers. No model calls.
- 2026-12-30 (codex): Published the [new room](https://marcobm1.github.io/townhall/) and added GitHub selection. Verified matching Pages HTML, 48 views, 112 planner combinations, a public snapshot with five simulated turns, Ruff, 330 tests and wheel consumers on Windows. No live model calls.
- 2026-12-29 (codex): Published the [playground](https://marcobm1.github.io/townhall/) and added model selection, previews and stdin. Verified HTTP 200, matching HTML, 112 planner commands, Ruff, 311 tests and installed Python and Node examples on Windows. No live calls.
- 2026-12-29 (codex): Added the [playground](townhall/playground.html), [agent integrations](docs/integrate.md), stricter result display and workspace isolation checks. Verified 32 views, Python and Node from the wheel, Ruff and 280 tests on Windows. No live calls.
