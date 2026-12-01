---
name: Town Hall
status: active
priority: medium
summary: Open-source multi-agent Town Hall where AI models debate, choose a 4th guest model by consensus, and produce a full transcript, summary, and conclusion.
next: Lead recommendation, agreed handoff and bounded replanning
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
- Archived finished tasks: [docs/tasks-done.md](docs/tasks-done.md); older decisions: [docs/decisions.md](docs/decisions.md).

## Next
### Offline orchestration core (CO)
- [ ] [CO-04] Lead recommendation, agreed handoff and bounded replanning (after: CO-03)
  Build on the [offline policy](docs/orchestration-journal.md#co-03-offline-mandate-and-limits). Recommend an eligible initial lead for owner confirmation, commit agreed handoffs by epoch, and admit only bounded in-mandate amendments.
  Test disagreement, stale lead proposals, preserved grants and balances, restart and duplicate dispatch.
  Recommended: codex, gpt-6.2-sol, high
- [ ] [CO-05] Offline demo and regression tests (after: CO-04)
  Deterministic demo with a repo and a non-repo objective: confirmation, autonomy, denied expansion, handoff, failure and recovery; exported trace. Deliberation tests unchanged; ruff and pytest pass.
  Recommended: codex, gpt-6.2-sol, medium

### Real colleagues, read-only (AI)
- [ ] [AI-01] (Marco) Real read-only lead adapter (after: CO-02, DS-04)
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

## Blockers
- None.

## Decisions
- 2026-12-01 (codex): CO-03 binds owner gates to a digest and records their use in the journal. Fake job deadlines and turns persist across restart ([journal](docs/orchestration-journal.md#co-03-offline-mandate-and-limits)).
- 2026-12-01 (codex): CO-02 stores fake host admissions in the same SQLite file as the journal to exercise restart, duplicate delivery and Stop offline ([journal](docs/orchestration-journal.md#co-02-offline-coordinator)).
- 2026-12-01 (codex): CO-01 uses the SQLite event log as the source of truth for workflow state and integer budgets in declared units ([journal](docs/orchestration-journal.md)).
- 2026-11-30 (claude-code): DS-03 proposes default-deny `(operation, resource, scope)` grants, fail-closed provider and cost signals, owner gates for expansion and side effects, host re-checks at enqueue and start ([policy](docs/orchestration-policy.md)).
- 2026-11-30 (codex): DS-02 proposes a stable key per work attempt, criterion-level evidence for acceptance and an epoch check for agreed lead transfers ([contracts](docs/orchestration-contracts.md)).
- 2026-11-30 (codex): For managed objectives, Town Hall owns workflow dispatch and acceptance. Huo owns worker execution and reports its outcome ([DS-01](docs/orchestration-inventory.md)).
- 2026-11-30 (Marco): Accepted the revised orchestration roadmap: reuse Huo's chat workers and sandbox, general work inside the Huo phase, earlier read-only real pilot, 21 tasks ([plan](docs/orchestration-plan.md#revision-2026-11-30)).
- 2026-11-30 (owner): Recommend and confirm the initial lead, maximize autonomy within an approved mandate, allow colleague-agreed handoffs, and target general-purpose work from the start ([vision](docs/orchestration-vision.md)).

## Log
- 2026-12-01 (codex): Synced Baton's STATUS.md size rule (GN-73) and compacted the dashboard; baton check passed without warnings.
- 2026-12-01 (codex): CO-03 enforced offline mandate scope, approval, retries and budgets, with synthetic DS-03 regression tests.
- 2026-12-01 (codex): CO-02 added bounded scheduling, fake review and Stop, with offline tests for branch failures, concurrent writers and restart without duplicate jobs.
- 2026-12-01 (codex): GN-05 added doctor and release notes; verified the sdist, wheel metadata and a clean offline wheel install.
- 2026-12-01 (codex): CO-01 added validated workflow plans, mandate history and an append-only journal with restart, migration and budget tests.
- 2026-11-30 (claude-code): DS-03 wrote the threat model, grant, limit, eligibility and gate policy, with offline doctests for allowed work, expansion, revocation and missing signals.
