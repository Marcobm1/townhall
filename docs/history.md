# Town Hall — archived history

Detail moved out of `STATUS.md` on 2026-11-30 so the dashboard stays short
(one line per item; see `AGENTS.md`). Newest first.

## Archived log (2026-12-30)

- 2026-12-30 (claude-code): Added [provider marks](docs/room-design.md#provider-marks) and fixed the hidden conclusion, 320 px toolbar and report labels. Verified 286 layout and behavior checks, Ruff and 343 tests. No model calls.
- 2026-12-30 (codex): Added eight [Claude versions](https://marcobm1.github.io/townhall/#plan/claude) and keyboard selection. Verified 48 version and effort combinations in each picker, 342 tests, Ruff and installed Python and Node consumers. No model calls.
- 2026-12-30 (codex): Updated the [demo](https://marcobm1.github.io/townhall/) and local model controls. Verified 112 plans at six widths, three CLI catalogs, Ruff, 341 tests and installed Python and Node consumers. No model calls.
- 2026-12-30 (codex): Published three [room views](https://marcobm1.github.io/townhall/) and added a local model sidebar. Checked 11 rosters at three widths, the OpenCode catalog, Ruff, 336 tests and installed Python and Node consumers. No model calls.
- 2026-12-30 (codex): Published the [new room](https://marcobm1.github.io/townhall/) and added GitHub selection. Verified matching Pages HTML, 48 views, 112 planner combinations, a public snapshot with five simulated turns, Ruff, 330 tests and wheel consumers on Windows. No live model calls.
- 2026-12-29 (codex): Published the [playground](https://marcobm1.github.io/townhall/) and added model selection, previews and stdin. Verified HTTP 200, matching HTML, 112 planner commands, Ruff, 311 tests and installed Python and Node examples on Windows. No live calls.
- 2026-12-29 (codex): Added the [playground](../townhall/playground.html), [agent integrations](integrate.md), stricter result display and workspace isolation checks. Verified 32 views, Python and Node from the wheel, Ruff and 280 tests on Windows. No live calls.

## Archived during HU-11 (2026-12-02)

- Done, 2026-12-02: HU-06 fenced Huo orchestration attempts at start and publication, bound queue delivery durably and recovered Stop ([baton #186](https://github.com/Marcobm1/baton/pull/186)).
- Log, 2026-12-01 (codex): HU-04 reviewed both repositories and recorded write-pilot blockers and verification gaps in the [audit](hu-04-audit.md).

## Done (2026-11-27)
- 2026-11-27: Resilience & Windows hardening — excluded core participant models from `guest_pool`, added automatic Borda fallback (up to 2 alternates, dropping unreachable guests from later debate rounds) when a consensus guest fails in Round 1 (e.g. OpenCode Go regional restriction), added safe ~22 KB prompt budgeting to stay below Windows `CreateProcessW`'s 32,767-char CLI arg limit, added immediate process-tree cancellation via `TurnRequest.cancel_event`, isolated empty-workspace runs in a clean temp directory, and added `--skip-git-repo-check` for Codex without a git workspace (`tests/test_engine.py`, `tests/test_cli_adapters.py`).
- 2026-11-27: Phase 4 — Mounted `ai-townhall` inside Huo (`Marcobm1/baton` PR #86, commit `8e2ec25`) at `/townhall` and `/townhall/{id}` with allowlisted workspaces, Neon/Astra/Opus + OpenCode Go defaults, live SSE streaming, recurring schedules in `_quota_tick()`, Telegram completion notices, **Convert to task →**, and **Open in Chat**.
- 2026-11-27: Phase 3 — Added recurring schedule persistence (`schedules` table in `TownHallStore`) and `TownHallScheduler` (with `HH:MM-HH:MM` allowed hours, non-overlapping ticks, and `on_finished` hook), plus the zero-dependency standalone web UI & SSE server (`townhall/server.py`, `townhall serve`, `townhall schedule`), CSRF + XSS protections, and integration tests (`tests/test_scheduler_web.py`).
- 2026-11-27: Phase 2 — Implemented read-only one-shot CLI adapters (`ClaudeCLIAdapter`, `CodexCLIAdapter`, `GeminiCLIAdapter`, `OpenCodeCLIAdapter` with deny-first `townhall-ro` rules) + stdlib `OpenAIHTTPAdapter`, `sanitize_env()` secret stripping, automatic detached `disposable_worktree()` git guard wired into `TownHallEngine`, `townhall run` & `townhall adapters` CLI commands, and cross-platform tests (`tests/test_cli_adapters.py`).
- 2026-11-27: Phase 1 — Initialized open-source repository `Marcobm1/townhall` with architecture docs (`docs/architecture.md`), zero-dependency core engine (`townhall/engine.py`, `townhall/consensus.py`, `townhall/prompts.py`, `townhall/adapter.py`, `townhall/models.py`), SQLite WAL store + Markdown exporter (`townhall/store.py`), CLI (`townhall/cli.py`), hardened CI, and unit/integration tests.

## Decisions (full text)
- 2026-11-27: Engine resilience after first real Windows debate: deduplicate core models out of `guest_pool`, auto-fallback to next Borda candidates when a consensus guest fails in Round 1, budget combined debate/synthesis prompts to ~22 KB (under Windows's 32,767-char `CreateProcessW` limit), kill CLI subprocess trees immediately on `cancel_event`, isolate `workspace=""` in a clean temp dir, and pass `--skip-git-repo-check` to Codex outside git repos.
- 2026-11-27: Phase 3 standalone web server (`townhall/server.py`) stays standard-library only (`http.server.ThreadingHTTPServer`), binds to `127.0.0.1` by default, enforces per-server CSRF tokens on all POST endpoints, escapes all HTML output, and streams live progress via SSE.
- 2026-11-27: Phase 2 CLI adapters remain 100% standard-library only (even `OpenAIHTTPAdapter` uses `urllib.request`) and `TownHallEngine.run()` automatically wraps git workspaces in a detached `disposable_worktree()` (`isolate_workspace=True`) so no participant—including `agy`—can mutate the owner's working tree or create stray branches.
- 2026-11-27 (Marco): Build Town Hall as a standalone open-source Python library (`Marcobm1/townhall`) first, then mount it inside Huo (`/townhall`).
- 2026-11-27: Keep the `townhall/` core standard-library only (zero runtime dependencies) so it embeds cleanly into Huo or any other host without version conflicts.
- 2026-11-27: Default to 1 cross-critique round in `council` mode (configurable to 2) to balance quality against 5-hour quota windows, with a blind parallel Round 1 to avoid anchoring/sycophancy and a user-chosen moderator for the final synthesis.
- 2026-11-27: Support both structured `council` debates (with consensus selection of a 4th OpenCode guest model via majority → Borda count → deterministic tie-break) and time-boxed `open_floor` conversations that always conclude with a summary and conclusion when the clock or turn limit expires.

## Log (full text)
- 2026-11-27 (antigravity): Phase 4 complete (`Marcobm1/baton` PR #86).
- 2026-11-27 (antigravity): Hardened `TownHallEngine`, `prompts.py`, and `cli_adapters.py` after first live Windows run: core-model guest-pool dedup, automatic Borda guest fallback, ~22 KB Windows-safe prompt budgeting, immediate subprocess tree cancellation, clean empty temp `cwd`, and Codex `--skip-git-repo-check` (`tests/test_engine.py`, `tests/test_cli_adapters.py`).
- 2026-11-27 (antigravity): Marked Phase 4 complete after merging `Marcobm1/baton` PR #86 (`8e2ec25`) integrating `/townhall` into Huo.
- 2026-11-27 (antigravity): Completed Phase 3 (`townhall/scheduler.py`, `townhall/server.py`, `schedules` table in `townhall/store.py`, `townhall serve` & `townhall schedule` CLI commands, `tests/test_scheduler_web.py`, `README.md`, `docs/architecture.md`).
- 2026-11-27 (antigravity): Completed Phase 2 (`townhall/cli_adapters.py`, `townhall/sandbox.py`, `TownHallEngine` worktree isolation, `townhall run` & `townhall adapters`, `tests/test_cli_adapters.py`, `README.md`, `docs/architecture.md`).
- 2026-11-27 (antigravity): Recorded optional future "AI Village" free-roam timed mode with persistent memory and cost controls in `docs/ideas.md`.
- 2026-11-27 (antigravity): Bootstrapped `Marcobm1/townhall` with architecture design (`docs/architecture.md`), Phase 1 stdlib-only deliberation engine, Borda consensus picker, SQLite WAL store, Markdown exporter, CLI, CI workflow, and test suite.

## Archived status log (2026-11-30)
- 2026-11-30 (claude-code): AGENTS.md: the finishing agent also closes tasks its work made done or obsolete (Baton GN-68); map review ticked GN-06.
- 2026-11-30 (claude-code): Revised the orchestration roadmap (26 to 21 tasks): Huo reuse in DS-01, GW merged into HU, AI-01 earlier, AD/RL trimmed, shorter descriptions.
- 2026-11-30 (chatgpt): Incorporated the four owner decisions and added two general-work tasks; updated approval, handoff and acceptance criteria.
- 2026-11-30 (chatgpt): Added the orchestration task DAG, dependencies and verification criteria; preserved existing tasks and priority.
- 2026-11-30 (chatgpt): Documented the owner-approved orchestration direction, proposed boundaries and ecosystem roadmap; no implementation or priority change.
- 2026-11-30 (claude-code): AGENTS.md gets Baton's task-map and keep-it-short rules; this file shortened to one line per item, detail in `docs/history.md`.
- 2026-11-27 (antigravity): Hardened the engine, prompts and CLI adapters after the first live Windows run.
- 2026-11-27 (antigravity): Recorded the optional "AI Village" free-roam mode in `docs/ideas.md`.
- 2026-11-27 (antigravity): Bootstrapped the repository: architecture, Phase 1 engine, store, CLI, CI and tests.

## Archived from STATUS.md on 2026-12-01 (baton status compact)

### Done recently
- 2026-12-01: AI-03: read-only pilot with Claude Code and Codex; agreed handoffs in both directions without a human click, four prompt/contract bugs fixed ([journal](docs/orchestration-journal.md#ai-03-read-only-pilot-with-two-model-families)).
- 2026-12-01: HU-02: versioned `HostRunnerAdapter` and duck-typed `HuoBridgeClient` with result/evidence reconciliation, restart/Stop safety and standalone preservation ([journal](docs/orchestration-journal.md#hu-02-host-runner-adapter-and-result-reconciliation)).
- 2026-12-01: HU-01: policy-aware execution bridge on Huo's queue and Docker sandbox enforcing DS-03 checks 3–6 in `Marcobm1/baton` ([PR #170](https://github.com/Marcobm1/baton/pull/170), [journal](docs/orchestration-journal.md#hu-01-policy-aware-execution-bridge-on-huo)).
- 2026-12-01: AI-02: evidence-based independent reviewer, anti-false-success checks, plan review and Town Hall council bridge with persisted sessions and disagreements ([journal](docs/orchestration-journal.md#ai-02-evidence-based-reviews-and-council-bridge)).
- 2026-12-01: AI-01: read-only lead adapter over CLI/HTTP adapters with strict JSON validation, workspace isolation guard and recorded rationales ([journal](orchestration-journal.md#ai-01-read-only-lead-adapter)).
- 2026-12-01: CO-05: deterministic offline demo (repo + work folder), CLI `workflow-demo`, JSON/Markdown trace export and regression tests ([journal](orchestration-journal.md#co-05-offline-demo-and-exported-trace)).
- 2026-12-01: CO-04: initial lead recommendation/confirmation, epoch-fenced agreed handoffs, owner override and bounded in-mandate replanning ([journal](docs/orchestration-journal.md#co-04-lead-recommendation-handoff-and-bounded-replanning)).
- 2026-11-27: Resilience and Windows hardening after the first live debate: guest fallback, prompt budget, immediate cancel ([detail](docs/history.md)).
- 2026-11-27: Phase 4: mounted inside Huo at `/townhall` (`Marcobm1/baton` PR #86).
- 2026-11-27: Phase 3: schedules and the standalone web UI with SSE (`townhall serve`, `townhall schedule`).
- 2026-11-27: Phase 2: read-only CLI adapters and the disposable worktree guard.
- 2026-11-27: Phase 1: architecture, core engine, Borda guest picker, SQLite store and CLI ([architecture](architecture.md)).

### Log
- 2026-12-01 (antigravity): HU-01 completed in `Marcobm1/baton` (PR #170, `2c0a98a`): `PolicyExecutionBridge` on Huo's queue and Docker sandbox enforcing DS-03 checks 3–6, dedup, cancellation and CH-07 thread fence.
- 2026-12-01 (antigravity): AI-02 added EvidenceReviewer, authorized evidence readers, anti-false-success checks and Town Hall council bridge with persisted sessions and recorded disagreements.
- 2026-12-01 (antigravity): AI-01 added ReadOnlyLeadAdapter reusing read-only CLI/HTTP adapters with strict JSON validation, workspace isolation guard and recorded rationales.
- 2026-12-01 (antigravity): CO-05 added deterministic repo and work-folder offline demo, CLI `workflow-demo`, JSON/Markdown trace export and regression tests; deliberation tests unchanged.
- 2026-12-01 (antigravity): CO-04 added lead recommendation/confirmation, epoch-fenced agreed handoffs, owner override and bounded in-mandate replanning; removed accidental (Marco) on AI-01 and reopened RL-03.
- 2026-12-01 (codex): Synced Baton's STATUS.md size rule (GN-73) and compacted the dashboard; baton check passed without warnings.
- 2026-12-01 (codex): CO-03 enforced offline mandate scope, approval, retries and budgets, with synthetic DS-03 regression tests.
- 2026-12-01 (codex): CO-02 added bounded scheduling, fake review and Stop, with offline tests for branch failures, concurrent writers and restart without duplicate jobs.
- 2026-12-01 (codex): GN-05 added doctor and release notes; verified the sdist, wheel metadata and a clean offline wheel install.
- 2026-12-01 (codex): CO-01 added validated workflow plans, mandate history and an append-only journal with restart, migration and budget tests.
- 2026-11-30 (claude-code): DS-03 wrote the threat model, grant, limit, eligibility and gate policy, with offline doctests for allowed work, expansion, revocation and missing signals.
- 2026-11-30 (codex): DS-02 specified workflow and host transitions and checked offline examples for evidence, lost replies, handoff and invalid graphs.
- 2026-11-30 (codex): DS-01 traced Town Hall and Huo components and documented CH-07 ownership, permission gaps and evidence requirements.
- 2026-11-30 (claude-code): GN-01…GN-04 titles shortened under the map's 200-character limit; detail stays in `docs/history.md`.

## Archived from STATUS.md on 2026-12-02 (baton status compact)

### Done recently
- 2026-12-02: HU-07: colleague turns read only host-supplied granted snapshots over prompt-only transports, gated by live provider signals; reports keep unknown usage distinct from zero ([journal](docs/orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)).
- 2026-12-01: HU-03: orchestration interface on Huo's `/townhall` page, tested for a repository and a work folder ([baton #171](https://github.com/Marcobm1/baton/pull/171), [#173](https://github.com/Marcobm1/baton/pull/173)).
- 2026-12-01: RL-02: release guide with install/demo/export, permission warnings, threat model, secrets, licenses, limitations and rollback; loopback web UI now blocks DNS rebinding ([release guide](docs/release.md)).
- 2026-12-01: RL-01: standalone host copies approved work-folder artifacts with per-attempt isolation and SHA-256 evidence ([journal](docs/orchestration-journal.md#rl-01-standalone-execution-backend)).

### Log
- 2026-12-01 (claude-code): HU-03 closed after baton PRs #171 and #173; it had stayed open here and was run three times (#172 closed as a duplicate).
- 2026-12-01 (claude-code): RL-02 added `docs/release.md` and `SECURITY.md`, a DNS-rebinding `Host` check in `townhall serve`, CLI warnings for non-loopback binds and unisolated workspaces, and tests; wheel built and smoke-tested.
- 2026-12-01 (codex): RL-01 added the standalone host client with exact owner authorization, transactional copies, scoped evidence and refusal/recovery tests.
- 2026-12-01 (claude-code): AI-03 added `townhall workflow-pilot` (`workflow_pilot.py`), ran 6 real Claude Code/Codex pilots (2 full handoffs, 4 fail-closed stops), fixed lead prompt shapes/TTL/checkpoint wording, saved evidence in `docs/pilots/ai-03/`.
- 2026-12-01 (antigravity): HU-02 added `townhall/workflow_host.py` (`HostRunnerAdapter`, `HuoBridgeClient`, versioned `HostObservation`/`HostEvidencePayload`), generalized `WorkflowCoordinator` reconciliation, and verified restart/Stop/evidence/standalone tests.

## Archived from STATUS.md on 2026-12-03 (baton status compact)

### Done recently
- 2026-12-02: HU-08: Huo workers run on a copy of their granted files, results need checked evidence and an AI-02 review, quota keeps a floor ([baton #187](https://github.com/Marcobm1/baton/pull/187)).

### Log
- 2026-12-02 (claude-code): HU-06 closed after baton #186; ticked by hand because the run was a "Continue" follow-up without its map link (baton GN-97).
- 2026-12-02 (claude-code): HU-07 finished from Codex's WIP branch: reviewed it, fixed granted inputs being cut mid-JSON by the prompt budget, refused malformed snapshots and unsafe grants, added tests and docs (241 tests pass).

## Archived from STATUS.md on 2026-12-04 (baton status compact)

### Log
- 2026-12-03 (claude-code): HU-13 rechecked admission on Baton ef70b2d and both egress profiles; added HU-14 (stale quota readings) and HU-15 (Go refresh) before HU-05 ([report](docs/hu-13-recheck.md)).
- 2026-12-02 (codex): HU-11 passed both live egress probes and confirmed OpenCode quota is lost at host admission; HU-05 stays blocked ([report](docs/hu-11-recheck.md)).
- 2026-12-02 (claude-code): HU-09 closed after baton #203 (merged by hand after a doc conflict, so Baton did not tick it here).
- 2026-12-02 (codex): HU-04 rechecked the merged host and kept the pilot blocked on publication recovery, deletion evidence and provider limits. See the [report](docs/hu-04-audit.md).

## Archived from STATUS.md on 2026-12-07 (baton status compact)

### Log
- 2026-12-03 (claude-code): added HU-16 (HU-05 pilot runbook, docs only).

## Archived from STATUS.md on 2026-12-08 (baton status compact)

### Done recently
- 2026-12-03: HU-13 confirmed HU-12's admission fix and both egress profiles; admission still trusts stale quota readings, so HU-05 stays blocked ([report](docs/hu-13-recheck.md)).

### Log
- 2026-12-03 (claude-code): HU-16 wrote `docs/hu-05-runbook.md` (docs only); a managed job never pushes or opens a PR, so the runbook leaves the PR as a manual step.

## Archived from STATUS.md on 2026-12-10

- 2026-12-03 (claude-code): HU-05 pilot found the plan prompt never named the valid operations, so the lead wrote "read" and the plan was refused; the prompt and the error now list them (still strict).

## Archived log · 2026-12-15

- 2026-12-03 (claude-code): HU-05 pilot, second plan refused for a bare-string artifact; the plan prompt now spells out the artifact shape and says not to request commit/open_pr (the policy always refuses them at the mandate).
- 2026-12-03 (claude-code): HU-05 pilot, mandate refused "run_check ./" (invalid named check); the plan prompt explains each scope and scopes the mandate would refuse are now refused when the plan is drafted.
- 2026-12-04 (claude-code): ran the HU-05 pilot; B, C and Stop passed, A blocked on host-run checks; ten findings fixed in townhall #37–39 and Baton #239, #241, #242; added HU-17 ([report](docs/hu-05-pilot-report.md)).
- 2026-12-07 (claude-code): HU-17 note: re-run approved by Marco; named checks ready (Baton GN-130); waits for a second-provider reviewer.

## Archived from STATUS.md on 2026-12-28 (baton status compact)

### Log
- 2026-12-10 (claude-code): HU-17 stopped before starting: a Huo-launched task cannot switch writes on (restart kills it) or sign in; documented in the [report](hu-05-pilot-report.md#hu-17-re-run-attempt-2026-12-10).
- 2026-12-08 (claude-code): Baton GN-184: added `.baton/preflight.json` (ruff, pytest, `baton check STATUS.md`); all pass on main, ~50 s.

## Archived from STATUS.md on 2026-12-29 (baton status compact)

### Log
- 2026-12-15 (chatgpt): Added the engine half of Huo TC-04. Approved recovery reuses committed turns in both modes ([contract](team-roadmap.md#continuing-a-checkpoint)).
- 2026-12-15 (chatgpt): DV-02/03 added partial result metadata, approved synthesis retries and SQLite turn checkpoints ([recovery](team-roadmap.md#recovery-contract)).
- 2026-12-15 (chatgpt): DV-01 keeps the latest valid position per speaker on failed synthesis. Added DV-01 to DV-16 ([plan](team-roadmap.md)).

## Archived from STATUS.md on 2026-12-30 (baton status compact)

### Log
- 2026-12-29 (codex): Drafted the [agent integration plan](agent-integration-plan.md). Verified the public archive, wheel, offline demo, partial results and a temporary Node consumer. Ruff and 257 tests passed. No live calls.
- 2026-12-28 (codex): Documented [on-demand integration](../README.md#integrate-town-hall) and aligned the package and GitHub descriptions. Verified the example with two simulated models and a missing reply. Ruff and all 257 tests passed.
- 2026-12-28 (codex): Updated the public description and [quick start](../README.md#try-it-offline). Verified the scripted demo, export and web UI with Ruff and 257 passing tests. Live providers were not called.
- 2026-12-15 (chatgpt): DV-04/05 added detached cached reads and consistent polling. Added session offsets and targeted statuses for Huo ([measurements](team-roadmap.md#journal-measurements)).
