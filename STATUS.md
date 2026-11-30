---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Inventory reusable components and define orchestration boundaries
updated: 2026-11-30
updated_by: chatgpt
open_source: true
tags: [tooling, ai-agents, multi-agent]
links:
  Architecture: docs/architecture.md
  Orchestration vision: docs/orchestration-vision.md
  Orchestration action plan: docs/orchestration-plan.md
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
### Discovery and design (DS)
- [ ] [DS-01] Inventory reusable components and define orchestration boundaries
  Read Town Hall engine, adapters and store, and Huo task runner, queue, permissions and map. Produce an inventory with exact code references, reuse decisions and gaps; no implementation.
  Recommended: claude-code, opus, high
- [ ] [DS-02] Specify workflow contracts, task states and evidence (after: DS-01)
  Design generic objective/plan/task/result/event/mandate/handoff contracts and typed capabilities, not git-only records. Specify lead agreement and state transitions. Test code and non-code examples, invalid/cyclic plans.
  Recommended: claude-code, opus, high
- [ ] [DS-03] Design permission, approval and provider policy (after: DS-01)
  Threat-model injection, confused deputy, secrets, races and spending. Design enforceable plan-level grants for maximum in-scope autonomy, with hard limits and mandatory gates. Test unauthorized scope expansion; no live writes.
  Recommended: claude-code, opus, high
- [ ] [DS-04] (Marco) Approve initial architecture and autonomy boundaries (after: DS-02, DS-03)
  Confirm technical contracts, mandate scope, exact handoff agreement, isolation, budgets and pilot tools against the four approved product requirements. Record decisions before real writes.

### Offline orchestration core (CO)
- [ ] [CO-01] Implement workflow models and validated dependency graph (after: DS-02)
  Create stdlib generic workflow/capability models, typed resources and versioned records, stable IDs and DAG validation. Test non-repo tasks, missing IDs and cycles.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-02] Implement durable workflow state and event journal (after: CO-01)
  Persist state, transitions, budgets, decisions and result references in SQLite; test crash/restart, migrations, event order and replay.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-03] Implement coordinator loop and fake execution adapter (after: CO-02)
  Execute a finite DAG with fake colleagues, dependency readiness, concurrency limits, cancellation and terminal states. Test failure propagation, independent branches and idempotent dispatch.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-04] Implement budget, retry and approval gates (after: CO-03, DS-03)
  Implement approved plan mandate and automatic in-scope execution, time/turn/task/cost and retry limits. Test no repeated prompts, denied scope expansion, expired grants and exhausted limits; no real side effects.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-05] Implement lead selection, handoff and bounded replanning (after: CO-04)
  Recommend initial lead for human confirmation; simulate colleague-agreed atomic handoff, bounded replanning and no renewed grants. Test disagreement, restart, stale leader and duplicate dispatch.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-06] Deliver offline orchestration demo and regression tests (after: CO-05)
  Demo initial recommendation/confirmation, autonomous in-scope tasks, denied scope expansion, agreed handoff, failure and recovery in repo and non-repo examples. Export trace; run lint/tests and preserve deliberation.
  Recommended: codex, gpt-6.2-sol, medium

### Real colleagues and independent verification (AI)
- [ ] [AI-01] Add provider-neutral lead and reviewer adapters (after: CO-06, DS-04)
  Reuse compatible read-only adapters; expose structured plan/review/handoff actions, capability discovery and validated outputs. Test lead recommendation rationale, agreement, invalid outputs and unavailable providers.
  Recommended: claude-code, opus, high
- [ ] [AI-02] Add evidence-based reviews and deliberation bridge (after: AI-01)
  Allow bounded independent reviews or an optional Town Hall council on a plan/result; record disagreements and require evidence/acceptance checks. Test false success and reviewer failure.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [AI-03] Run a read-only multi-provider pilot (after: AI-02)
  Use two supported real lead families on harmless read-only research or review; recommend and confirm initial lead, demonstrate agreed handoff without a new human gate. Record evidence, cost/time and provider limitations.
  Recommended: claude-code, opus, high

### Huo integration and controlled execution (HU)
- [ ] [HU-01] Implement policy-aware orchestration execution bridge (after: CO-06, DS-04)
  Implement scoped Huo runner, not a second queue. Enforce approved mandates for repo and non-repo resources; block unrestricted/auto-merge routes for untrusted tasks. Test grant enforcement, dedup, cancellation and repo rules.
  Repo: Marcobm1/baton
  Recommended: claude-code, opus, high
- [ ] [HU-02] Connect Town Hall to host runner and reconcile results (after: HU-01, AI-02)
  Integrate via versioned host adapter; verify result IDs, exact commits/CI, queue reconciliation, restart and cancellation. Mock Huo; preserve standalone operation and never treat enqueue as completion.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [HU-03] Build orchestration interface inside Huo Town Hall (after: HU-02)
  Add objective/workspace selector, lead recommendation and confirmation, plan/mandate approval, live DAG, evidence, agreed handoffs, human override and stop. Pin dependency; test auth, CSRF, XSS, SSE and mobile.
  Repo: Marcobm1/baton
  Recommended: claude-code, opus, high
- [ ] [HU-04] Audit end-to-end permissions and recovery (after: HU-03, AI-03)
  Independent review of both repositories and adversarial tests of policy bypass, malicious results, stale approvals, races, restart, duplicate actions and missing provider quotas. Record blockers; no real write pilot before closure.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [HU-05] (Marco) Approve and perform first controlled local write pilot (after: HU-04)
  Confirm audit fixes and approve disposable repo, lead and bounded mandate. Verify autonomous in-scope writes, refusal of scope expansion, agreed handoff, diff/tests/PR and cancellation; no production auto-merge.

### General-purpose work (GW)
- [ ] [GW-01] Implement non-repository workspaces and capability adapters (after: AI-02, HU-02)
  Support isolated folder/document/data tasks with scoped read, artifact write and safe analysis tools. Use generic result evidence and grants; no arbitrary shell, network or host access. Verify non-git tasks end to end.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [GW-02] Validate autonomous research and document/data workflows (after: GW-01, HU-05)
  Run bounded non-code research and document/data tasks with approved mandates; demonstrate autonomous delegation, agreement on handoff, verified artifacts and refusal outside scope. Record real results and limitations.
  Recommended: claude-code, opus, high

### Adaptive collaboration (AD)
- [ ] [AD-01] Add capability, quota and ranking-aware recommendations (after: HU-05, GW-02)
  Improve initial lead and task recommendations using optional host signals; explain rationale, distinguish unknown data, preserve human confirmation of initial lead and avoid permanent rankings. Test exhausted quotas.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [AD-02] Compare coordination strategies on repeatable benchmark (after: AD-01)
  Benchmark single lead, agreed handoffs and independent review against single-agent baselines across code and non-code tasks; measure quality, evidence, cost/time, interventions and failures.
  Recommended: claude-code, opus, high

### Standalone product and release (RL)
- [ ] [RL-01] Implement standalone orchestration execution backend (after: CO-06, DS-04)
  Add a portable scoped backend with generic capability adapters, fake/read-only default before mandate, no implicit shell or credentials. Test non-repo artefacts, isolation, refusal and no Huo dependency.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-02] Package standalone CLI, UI and documentation (after: RL-01, AI-02)
  Provide install/run/demo/export instructions, optional provider configuration and permission warnings; keep core stdlib. Verify clean venv build, demo, docs and cross-platform tests.
  Recommended: claude-code, opus, medium
- [ ] [RL-03] Complete release readiness and open-source security review (after: RL-02, AD-02, GW-02)
  Review licenses, dependencies, threat model, secrets, privacy, CI and reproducible benchmark evidence; prepare release notes, known limitations and rollback instructions.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-04] (Marco) Decide whether to publish the orchestration release (after: RL-03)
  Review real usefulness, safety evidence and release scope. Publish only after explicit approval; no release or tag is implied by completing the plan.

### Existing deliberation and release work (GN)
- [x] [GN-01] 2026-11-27 Phase 1: Architecture, core deliberation engine (`council` + `open_floor` modes), Borda consensus guest picker, time/turn budgets, SQLite store, CLI demo, and tests
- [x] [GN-02] 2026-11-27 Phase 2: Read-only CLI adapters (Claude, Codex, Gemini, OpenCode, OpenAI HTTP) + disposable git worktree guard (`townhall/cli_adapters.py`, `townhall/sandbox.py`, `townhall run`, `townhall adapters`, `tests/test_cli_adapters.py`)
- [x] [GN-03] 2026-11-27 Phase 3: Standalone mini-web UI (`townhall serve`, SSE, CSRF, XSS escaping) + recurring schedule runner (`townhall/scheduler.py`, `townhall schedule`, `tests/test_scheduler_web.py`)
- [x] [GN-04] 2026-11-27 Phase 4: Integrate `/townhall` into Huo (`Marcobm1/baton` PR #86, commit `8e2ec25`)
- [ ] [GN-05] Phase 5 (optional): Exportable v0.1.0 release & CLI smoke-test polish
  Add a `CHANGELOG.md`, check that `python -m build` makes a clean sdist and wheel with zero runtime dependencies,
  and add `townhall doctor` (detected CLIs, versions, workspace git status; runs no model).
  Verify: `ruff check`, `pytest -q`, and a wheel install in a clean venv.
  Recommended: codex, gpt-5.6-astra, medium
- [ ] [GN-06] (Marco) Update Huo on your PC (`git pull` + `pip install -e .`), test `/townhall` first with **Demo mode**, and then run a real 4-model council on one repo

## Blockers
- None.

## Decisions
- 2026-11-30 (owner): Recommend and confirm the initial lead, maximize autonomy within an approved mandate, allow colleague-agreed handoffs, and target general-purpose work from the start ([vision](docs/orchestration-vision.md)).
- 2026-11-30 (chatgpt): Planned the collaborative orchestrator as an offline-first, gated roadmap with Huo and standalone adapters; owner approval gates preserve current permissions ([plan](docs/orchestration-plan.md)).
- 2026-11-30 (owner): The future collaborative orchestrator belongs in Town Hall, standalone and integrated in Huo; AI colleagues rotate leadership without a permanent provider hierarchy ([vision](docs/orchestration-vision.md)).
- 2026-11-27: After the first real Windows debate: no core model in the guest pool, Borda fallback for a failed guest, ~22 KB prompt budget, immediate cancel ([detail](docs/history.md)).
- 2026-11-27: The standalone web server stays standard-library only, binds to 127.0.0.1, checks CSRF on every POST and escapes all HTML ([detail](docs/history.md)).
- 2026-11-27: CLI adapters stay standard-library only, and git workspaces run in a detached disposable worktree so no participant can change the owner's tree ([detail](docs/history.md)).
- 2026-11-27 (Marco): Build Town Hall as a standalone open-source Python library (`Marcobm1/townhall`) first, then mount it inside Huo (`/townhall`).
- 2026-11-27: Keep the `townhall/` core standard-library only (zero runtime dependencies) so it embeds cleanly into Huo or any other host without version conflicts.
- 2026-11-27: Default to 1 cross-critique round in `council` mode (configurable to 2) to balance quality against 5-hour quota windows, with a blind parallel Round 1 to avoid anchoring/sycophancy and a user-chosen moderator for the final synthesis.
- 2026-11-27: Two modes: a structured `council` (with a consensus-picked 4th guest) and a time-boxed `open_floor` that always ends with a summary ([detail](docs/history.md)).

## Log
- 2026-11-30 (chatgpt): Incorporated the four owner decisions and added two general-work tasks; updated approval, handoff and acceptance criteria.
- 2026-11-30 (chatgpt): Added the orchestration task DAG, dependencies and verification criteria; preserved existing tasks and priority.
- 2026-11-30 (chatgpt): Documented the owner-approved orchestration direction, proposed boundaries and ecosystem roadmap; no implementation or priority change.
- 2026-11-30 (claude-code): AGENTS.md gets Baton's task-map and keep-it-short rules; this file shortened to one line per item, detail in `docs/history.md`.
- 2026-11-27 (antigravity): Hardened the engine, prompts and CLI adapters after the first live Windows run.
- 2026-11-27 (antigravity): Phase 4 complete (`Marcobm1/baton` PR #86).
- 2026-11-27 (antigravity): Phase 3 complete: scheduler, web server, `schedules` table, CLI commands, tests.
- 2026-11-27 (antigravity): Phase 2 complete: CLI adapters, sandbox worktree, `townhall run` and `townhall adapters`.
