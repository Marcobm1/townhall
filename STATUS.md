---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: "Phase 5 (optional): Exportable v0.1.0 release & CLI smoke-test polish"
updated: 2026-11-30
updated_by: chatgpt
open_source: true
tags: [tooling, ai-agents, multi-agent]
links:
  Architecture: docs/architecture.md
  Orchestration vision: docs/orchestration-vision.md
  History: docs/history.md
  Future ideas: docs/ideas.md
  Huo / Baton: https://github.com/Marcobm1/baton
---

## Done recently
- 2026-11-27: Resilience and Windows hardening after the first live debate: guest fallback, prompt budget, immediate cancel ([detail](docs/history.md)).
- 2026-11-27: Phase 4: mounted inside Huo at `/townhall` (`Marcobm1/baton` PR #86).
- 2026-11-27: Phase 3: schedules and the standalone web UI with SSE (`townhall serve`, `townhall schedule`).
- 2026-11-27: Phase 2: read-only CLI adapters and the disposable worktree guard.
- 2026-11-27: Phase 1: architecture, core engine, Borda guest picker, SQLite store and CLI ([architecture](docs/architecture.md)).

## Next
- [x] 2026-11-27 Phase 1: Architecture, core deliberation engine (`council` + `open_floor` modes), Borda consensus guest picker, time/turn budgets, SQLite store, CLI demo, and tests
- [x] 2026-11-27 Phase 2: Read-only CLI adapters (Claude, Codex, Gemini, OpenCode, OpenAI HTTP) + disposable git worktree guard (`townhall/cli_adapters.py`, `townhall/sandbox.py`, `townhall run`, `townhall adapters`, `tests/test_cli_adapters.py`)
- [x] 2026-11-27 Phase 3: Standalone mini-web UI (`townhall serve`, SSE, CSRF, XSS escaping) + recurring schedule runner (`townhall/scheduler.py`, `townhall schedule`, `tests/test_scheduler_web.py`)
- [x] 2026-11-27 Phase 4: Integrate `/townhall` into Huo (`Marcobm1/baton` PR #86, commit `8e2ec25`)
- [ ] Phase 5 (optional): Exportable v0.1.0 release & CLI smoke-test polish
  Add a `CHANGELOG.md`, check that `python -m build` makes a clean sdist and wheel with zero runtime dependencies,
  and add `townhall doctor` (detected CLIs, versions, workspace git status; runs no model).
  Verify: `ruff check`, `pytest -q`, and a wheel install in a clean venv.
  Recommended: codex, gpt-5.6-astra, medium
- [ ] (Marco) Update Huo on your PC (`git pull` + `pip install -e .`), test `/townhall` first with **Demo mode**, and then run a real 4-model council on one repo

## Blockers
- None.

## Decisions
- 2026-11-30 (owner): The future collaborative orchestrator belongs in Town Hall, standalone and integrated in Huo; AI colleagues rotate leadership without a permanent provider hierarchy ([vision](docs/orchestration-vision.md)).
- 2026-11-27: After the first real Windows debate: no core model in the guest pool, Borda fallback for a failed guest, ~22 KB prompt budget, immediate cancel ([detail](docs/history.md)).
- 2026-11-27: The standalone web server stays standard-library only, binds to 127.0.0.1, checks CSRF on every POST and escapes all HTML ([detail](docs/history.md)).
- 2026-11-27: CLI adapters stay standard-library only, and git workspaces run in a detached disposable worktree so no participant can change the owner's tree ([detail](docs/history.md)).
- 2026-11-27 (Marco): Build Town Hall as a standalone open-source Python library (`Marcobm1/townhall`) first, then mount it inside Huo (`/townhall`).
- 2026-11-27: Keep the `townhall/` core standard-library only (zero runtime dependencies) so it embeds cleanly into Huo or any other host without version conflicts.
- 2026-11-27: Default to 1 cross-critique round in `council` mode (configurable to 2) to balance quality against 5-hour quota windows, with a blind parallel Round 1 to avoid anchoring/sycophancy and a user-chosen moderator for the final synthesis.
- 2026-11-27: Two modes: a structured `council` (with a consensus-picked 4th guest) and a time-boxed `open_floor` that always ends with a summary ([detail](docs/history.md)).

## Log
- 2026-11-30 (chatgpt): Documented the owner-approved orchestration direction, proposed boundaries and ecosystem roadmap; no implementation or priority change.
- 2026-11-30 (claude-code): AGENTS.md gets Baton's task-map and keep-it-short rules; this file shortened to one line per item, detail in `docs/history.md`.
- 2026-11-27 (antigravity): Hardened the engine, prompts and CLI adapters after the first live Windows run.
- 2026-11-27 (antigravity): Phase 4 complete (`Marcobm1/baton` PR #86).
- 2026-11-27 (antigravity): Phase 3 complete: scheduler, web server, `schedules` table, CLI commands, tests.
- 2026-11-27 (antigravity): Phase 2 complete: CLI adapters, sandbox worktree, `townhall run` and `townhall adapters`.
- 2026-11-27 (antigravity): Recorded the optional "AI Village" free-roam mode in `docs/ideas.md`.
- 2026-11-27 (antigravity): Bootstrapped the repository: architecture, Phase 1 engine, store, CLI, CI and tests.
