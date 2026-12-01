---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Coordinator loop with fake colleagues
updated: 2026-12-01
updated_by: codex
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
- [x] [DS-01] 2026-11-30 Inventory reusable components and define orchestration boundaries ([inventory](docs/orchestration-inventory.md))
- [x] [DS-02] 2026-11-30 Specify workflow contracts, task states and evidence ([contracts](docs/orchestration-contracts.md)) (after: DS-01)
- [x] [DS-03] 2026-11-30 Design permission, approval and provider policy ([policy](docs/orchestration-policy.md)) (after: DS-01)
- [x] [DS-04] 2026-12-01 (Marco) Approve architecture and autonomy boundaries (after: DS-02, DS-03)
  Confirm contracts, mandate scope, handoff protocol, isolation, budgets and pilot tools against the four product requirements. Record decisions before real writes.

### Offline orchestration core (CO)
- [x] [CO-01] 2026-12-01 Workflow models, validated dependency graph and SQLite journal ([journal](docs/orchestration-journal.md)) (after: DS-02)
- [ ] [CO-02] Coordinator loop with fake colleagues (after: CO-01)
  Drive a finite DAG through the [workflow journal](docs/orchestration-journal.md) with fake colleagues. Run only ready tasks, cap concurrency, reconcile cancellation and record terminal states.
  Verify with offline tests for failure propagation, independent branches, and restart without duplicate dispatch.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-03] Mandate, budgets, retries and approval gates (after: CO-02, DS-03)
  Approved mandate runs in-scope work without new prompts; time/turn/task/cost/retry limits fail closed. Test denied scope expansion, expired grants, exhausted limits; no real side effects.
  Port the [DS-03 policy examples](docs/orchestration-policy-examples.md) to unit tests.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-04] Lead recommendation, agreed handoff and bounded replanning (after: CO-03)
  Recommend initial lead for human confirmation; offer/accept handoff with atomic lead change, no renewed grants or budgets. Test disagreement, stale leader, restart and duplicate dispatch.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-05] Offline demo and regression tests (after: CO-04)
  Deterministic demo with a repo and a non-repo objective: confirmation, autonomy, denied expansion, handoff, failure and recovery; exported trace. Deliberation tests unchanged; ruff and pytest pass.
  Recommended: codex, gpt-6.2-sol, medium

### Real colleagues, read-only (AI)
- [ ] [AI-01] Real read-only lead adapter (after: CO-02, DS-04)
  Reuse the read-only CLI adapters to let a real model propose plans and handoffs as validated structured output. Test invalid output, unavailable provider and the recorded lead rationale.
  Recommended: claude-code, opus, high
- [ ] [AI-02] Evidence-based reviews and council bridge (after: AI-01, CO-04)
  Bounded independent review, or an optional Town Hall council, on a plan or result; record disagreement and require evidence. Test false success and reviewer failure.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [AI-03] Read-only pilot with two model families (after: AI-02, CO-05)
  Harmless research or review: recommend and confirm lead, agreed handoff without a human click. Record evidence, time/cost and provider limits.
  Recommended: claude-code, opus, medium

### Huo execution, repo and non-repo (HU)
- [ ] [HU-01] Policy-aware execution bridge on Huo's queue (after: CO-05, DS-04)
  Reuse the queue and CH-07 workers, not a second runner. Writes run in the Docker sandbox for a repo worktree or a work folder; enforce the mandate; never use auto-merge or unrestricted routes. Test grants, dedup, cancellation.
  Implement DS-03 host checks 3 to 6 (enqueue, start, sandbox, completion) against the host's own mandate copy.
  Repo: Marcobm1/baton
  Recommended: claude-code, opus, high
- [ ] [HU-02] Connect Town Hall to the host runner and reconcile results (after: HU-01, AI-02)
  Versioned host adapter; verify result IDs, commits or artefacts, restart and cancellation; enqueue is never completion. Mock Huo in tests; standalone keeps working.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [HU-03] Orchestration interface in Huo's Town Hall page (after: HU-02)
  Objective and workspace (repo or folder), lead confirmation, mandate approval, live DAG, evidence, handoffs, override and Stop. Test auth, CSRF, XSS, SSE and mobile.
  Repo: Marcobm1/baton
  Recommended: claude-code, opus, high
- [ ] [HU-04] Independent audit of permissions and recovery (after: HU-03, AI-03)
  Review both repos; adversarial tests for policy bypass, malicious results, stale approvals, races, restart, duplicates, missing quotas. Record blockers; no write pilot before they close.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [HU-05] (Marco) Approve and run the first controlled write pilot (after: HU-04)
  One disposable repo and one scratch work folder (document/data task). Check autonomous in-scope work, refused expansion, agreed handoff, verified artefacts or diff/tests/PR, cancellation. No production auto-merge.

### Later: adaptive selection and release (RL)
- [ ] [AD-01] Quota/ranking-aware recommendations and benchmark (after: HU-05)
  Use optional host signals with explained, revisable recommendations; compare single lead, handoffs and review against a single-agent baseline on code and non-code tasks.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-01] Standalone execution backend (after: CO-05, DS-04)
  Portable scoped backend for Town Hall without Huo: read-only by default before a mandate, no implicit shell or credentials. Test non-repo artefacts, isolation and refusal.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [RL-02] Package, document and security-review the release (after: RL-01, AI-02, GN-05)
  Build on GN-05's packaging: install/demo/export docs, permission warnings, licenses, threat model, secrets, CI; known limitations and rollback.
  Recommended: claude-code, opus, medium
- [x] [RL-03] 2026-11-30 (Marco) Decide whether to publish the orchestration release (after: RL-02, AD-01)
  Review usefulness and safety evidence; publish only with explicit approval.

### Existing deliberation and release work (GN)
- [x] [GN-01] 2026-11-27 Phase 1: architecture, core engine, Borda guest picker, budgets, SQLite store, CLI and tests ([detail](docs/history.md))
- [x] [GN-02] 2026-11-27 Phase 2: read-only CLI adapters and the disposable worktree guard ([detail](docs/history.md))
- [x] [GN-03] 2026-11-27 Phase 3: standalone web UI with SSE, CSRF and escaping, and the schedule runner ([detail](docs/history.md))
- [x] [GN-04] 2026-11-27 Phase 4: `/townhall` inside Huo (`Marcobm1/baton` PR #86) ([detail](docs/history.md))
- [ ] [GN-05] Phase 5 (optional): Exportable v0.1.0 release & CLI smoke-test polish
  Add a `CHANGELOG.md`, check that `python -m build` makes a clean sdist and wheel with zero runtime dependencies,
  and add `townhall doctor` (detected CLIs, versions, workspace git status; runs no model).
  Verify: `ruff check`, `pytest -q`, and a wheel install in a clean venv.
  Recommended: codex, gpt-5.6-astra, medium
- [x] [GN-06] 2026-11-27 (Marco) Update Huo on your PC and run a real council: first real debate in Huo on the PC ([history](docs/history.md))

## Blockers
- None.

## Decisions
- 2026-12-01 (codex): CO-01 uses the SQLite event log as the source of truth for workflow state and integer budgets in declared units ([journal](docs/orchestration-journal.md)).
- 2026-11-30 (claude-code): DS-03 proposes default-deny `(operation, resource, scope)` grants, fail-closed provider and cost signals, owner gates for expansion and side effects, host re-checks at enqueue and start ([policy](docs/orchestration-policy.md)).
- 2026-11-30 (codex): DS-02 proposes a stable key per work attempt, criterion-level evidence for acceptance and an epoch check for agreed lead transfers ([contracts](docs/orchestration-contracts.md)).
- 2026-11-30 (codex): For managed objectives, Town Hall owns workflow dispatch and acceptance. Huo owns worker execution and reports its outcome ([DS-01](docs/orchestration-inventory.md)).
- 2026-11-30 (Marco): Accepted the revised orchestration roadmap: reuse Huo's chat workers and sandbox, general work inside the Huo phase, earlier read-only real pilot, 21 tasks ([plan](docs/orchestration-plan.md#revision-2026-11-30)).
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
- 2026-12-01 (codex): CO-01 added validated workflow plans, mandate history and an append-only journal with restart, migration and budget tests.
- 2026-11-30 (claude-code): DS-03 wrote the threat model, grant, limit, eligibility and gate policy, with offline doctests for allowed work, expansion, revocation and missing signals.
- 2026-11-30 (codex): DS-02 specified workflow and host transitions and checked offline examples for evidence, lost replies, handoff and invalid graphs.
- 2026-11-30 (codex): DS-01 traced Town Hall and Huo components and documented CH-07 ownership, permission gaps and evidence requirements.
- 2026-11-30 (claude-code): GN-01…GN-04 titles shortened under the map's 200-character limit; detail stays in `docs/history.md`.
- 2026-11-30 (claude-code): AGENTS.md: the finishing agent also closes tasks its work made done or obsolete (Baton GN-68); map review ticked GN-06.
- 2026-11-30 (claude-code): Revised the orchestration roadmap (26 to 21 tasks): Huo reuse in DS-01, GW merged into HU, AI-01 earlier, AD/RL trimmed, shorter descriptions.
- 2026-11-30 (chatgpt): Incorporated the four owner decisions and added two general-work tasks; updated approval, handoff and acceptance criteria.
