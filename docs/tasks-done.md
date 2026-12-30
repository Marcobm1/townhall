# Finished tasks

Finished tasks moved out of `STATUS.md` by `baton status compact`, grouped as on
the map. Baton reads this file for progress counts and for `(after: …)` references
to these IDs; agents do not need to read it.

### Discovery and design (DS)
- [x] [DS-01] 2026-11-30 Inventory reusable components and define orchestration boundaries ([inventory](orchestration-inventory.md))
- [x] [DS-02] 2026-11-30 Specify workflow contracts, task states and evidence ([contracts](orchestration-contracts.md)) (after: DS-01)
- [x] [DS-03] 2026-11-30 Design permission, approval and provider policy ([policy](orchestration-policy.md)) (after: DS-01)
- [x] [DS-04] 2026-12-01 (Marco) Approve architecture and autonomy boundaries (after: DS-02, DS-03)
  Confirm contracts, mandate scope, handoff protocol, isolation, budgets and pilot tools against the four product requirements. Record decisions before real writes.

### Offline orchestration core (CO)
- [x] [CO-01] 2026-12-01 Workflow models, validated dependency graph and SQLite journal ([journal](orchestration-journal.md)) (after: DS-02)
- [x] [CO-02] 2026-12-01 Coordinator loop with fake colleagues ([journal](orchestration-journal.md#co-02-offline-coordinator)) (after: CO-01)
- [x] [CO-03] 2026-12-01 Mandate, budgets, retries and approval gates ([journal](orchestration-journal.md#co-03-offline-mandate-and-limits)) (after: CO-02, DS-03)
- [x] [CO-04] 2026-12-01 Lead recommendation, agreed handoff and bounded replanning ([journal](orchestration-journal.md#co-04-lead-recommendation-handoff-and-bounded-replanning)) (after: CO-03)
- [x] [CO-05] 2026-12-01 Offline demo and regression tests ([journal](orchestration-journal.md#co-05-offline-demo-and-exported-trace)) (after: CO-04)

### Existing deliberation and release work (GN)
- [x] [GN-01] 2026-11-27 Phase 1: architecture, core engine, Borda guest picker, budgets, SQLite store, CLI and tests ([detail](history.md))
- [x] [GN-02] 2026-11-27 Phase 2: read-only CLI adapters and the disposable worktree guard ([detail](history.md))
- [x] [GN-03] 2026-11-27 Phase 3: standalone web UI with SSE, CSRF and escaping, and the schedule runner ([detail](history.md))
- [x] [GN-04] 2026-11-27 Phase 4: `/townhall` inside Huo (`Marcobm1/baton` PR #86) ([detail](history.md))
- [x] [GN-05] 2026-12-01 Exportable v0.1.0 source and wheel distributions and model-free CLI diagnostics ([changelog](../CHANGELOG.md))
- [x] [GN-06] 2026-11-27 (Marco) Update Huo on your PC and run a real council: first real debate in Huo on the PC ([history](history.md))

### Real colleagues, read-only (AI)
- [x] [AI-01] 2026-12-01 Real read-only lead adapter ([journal](orchestration-journal.md#ai-01-read-only-lead-adapter)) (after: CO-02, DS-04)
- [x] [AI-02] 2026-12-01 Evidence-based reviews and council bridge ([journal](orchestration-journal.md#ai-02-evidence-based-reviews-and-council-bridge)) (after: AI-01, CO-04)
- [x] [AI-03] 2026-12-01 Read-only pilot with two model families (after: AI-02, CO-05)

### Huo execution, repo and non-repo (HU)
- [x] [HU-01] 2026-12-01 Policy-aware execution bridge on Huo's queue (after: CO-05, DS-04)
- [x] [HU-02] 2026-12-01 Connect Town Hall to the host runner and reconcile results ([journal](orchestration-journal.md#hu-02-host-runner-adapter-and-result-reconciliation)) (after: HU-01, AI-02)
- [x] [HU-03] 2026-12-01 Orchestration interface in Huo's Town Hall page ([baton PR #171](https://github.com/Marcobm1/baton/pull/171), [work-folder tests #173](https://github.com/Marcobm1/baton/pull/173)) (after: HU-02)
- [x] [HU-07] 2026-12-02 Scope Town Hall turns and report unknown usage ([journal](orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage)) (after: AI-03)
- [x] [HU-06] 2026-12-02 Fence Huo attempts and recover run state ([baton #186](https://github.com/Marcobm1/baton/pull/186)) (after: HU-03)
- [x] [HU-08] 2026-12-02 Enforce Huo containment and evidence review ([baton #187](https://github.com/Marcobm1/baton/pull/187)) (after: HU-06, HU-07)
- [x] [HU-04] 2026-12-02 Independent audit completed. HU-05 remains blocked by [integrated findings](docs/hu-04-audit.md#integrated-recheck-2026-12-02).
- [x] [HU-09] 2026-12-02 Repair folder publication and deletion evidence ([baton #203](https://github.com/Marcobm1/baton/pull/203)) (after: HU-04)
- [x] [HU-10] 2026-12-02 Enforce pilot provider network and budget limits ([Marcobm1/baton#209](https://github.com/Marcobm1/baton/pull/209)) (after: HU-04)
  Verify restricted destinations, turn caps and quota headroom for workers and colleagues sharing a provider. Record the pilot profile and evidence with writes locked.
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-astra, high
- [x] [HU-11] 2026-12-02 Rechecked the repaired write-pilot controls (after: HU-09, HU-10). [Findings](docs/hu-11-recheck.md).
- [x] [HU-12] 2026-12-03 Connect OpenCode quota to Huo pilot admission ([Marcobm1/baton#214](https://github.com/Marcobm1/baton/pull/214)) (after: HU-11)
  Wire the OpenCode Go window into the application quota lookup. Test real app admission with known, missing and insufficient quota, shared reservations and a distinct eligible worker and reviewer. Keep writes locked.
  Repo: Marcobm1/baton
  Recommended: codex, gpt-6.2-sol, medium
- [x] [HU-13] 2026-12-03 Recheck integrated pilot admission and quota assumptions ([report](hu-13-recheck.md))
- [x] [HU-14] 2026-12-03 Refuse stale quota readings in pilot admission ([Marcobm1/baton#217](https://github.com/Marcobm1/baton/pull/217)) (after: HU-13)
  Repo: Marcobm1/baton
  In `create_app`'s `quota_left`, treat a five-hour reading as unknown when older than a short limit (e.g. 15 min) or when its reset passed after it was taken; leave the Quotas page as is.
  Verify with `create_app` tests on real quota files (fresh admitted; 4 h old and expired refused, workers and colleagues) and the two probes in [HU-13](docs/hu-13-recheck.md). Keep writes locked.
  Recommended: codex, gpt-6.2-astra, medium
- [x] [HU-16] 2026-12-03 Write the HU-05 pilot runbook (after: HU-14). [Runbook](docs/hu-05-runbook.md).

### Later: adaptive selection and release (RL)
- [x] [RL-01] 2026-12-01 Standalone execution backend ([journal](orchestration-journal.md#rl-01-standalone-execution-backend)) (after: CO-05, DS-04)
- [x] [RL-02] 2026-12-01 Package, document and security-review the release ([release guide](release.md)) (after: RL-01, AI-02, GN-05)

### Public documentation (DOC)
- [x] [DOC-01] 2026-12-28 Refresh the public introduction and show a scripted debate in the CLI and web demo.
- [x] [DOC-02] 2026-12-28 Show how to request a council from a custom orchestrator or agent harness.

### Deliberation and workflow contracts (DV)
- [x] [DV-01] 2026-12-15 Keep each latest valid position on synthesis failure
- [x] [DV-02] 2026-12-15 Identify partial results and retry synthesis
- [x] [DV-03] 2026-12-15 Checkpoint completed turns durably
- [x] [DV-04] 2026-12-15 Cache journal projections by sequence
- [x] [DV-05] 2026-12-15 Expose lightweight workflow updates

### Agent integration (IN)
- [x] [IN-01] 2026-12-29 Investigated the public installation and handoff paths and drafted an [integration proposal](agent-integration-plan.md).
- [x] [IN-02] 2026-12-29 Verified Python and Node consumers outside the checkout and added wheel checks to CI (after: IN-01)
- [x] [IN-03] 2026-12-29 Added compact JSON, incomplete review handling and the offline playground with eight engine fixtures (after: IN-02)
- [x] [IN-04] 2026-12-29 Blocked edit-capable adapters before dispatch when a requested workspace lacks isolation.
- [x] [IN-05] 2026-12-29 Preview selected councils and verify expected calls, stdin and workspace isolation (after: IN-03, IN-04).
- [x] [IN-06] 2026-12-29 Publish the [playground](https://marcobm1.github.io/townhall/) on GitHub Pages with a local command builder (after: IN-05).
- [x] [IN-08] 2026-12-30 Ship live captions, interventions, bounded follow-up and the updated [room](https://marcobm1.github.io/townhall/) (after: IN-06)
- [x] [IN-09] 2026-12-30 Add optional owned GitHub snapshots to loopback sessions and a scripted repository example (after: IN-08)
- [x] [IN-10] 2026-12-30 Add three [reading views](room-design.md), model selection and optional OpenCode catalog discovery (after: IN-08, IN-09)
- [x] [IN-11] 2026-12-30 Refresh room controls and add the [model and reasoning picker](room-design.md#model-selection) with opt-in local catalogs (after: IN-10)
- [x] [IN-12] 2026-12-30 Add explicit Claude versions and direct access to [model settings](room-design.md#model-selection) from the demo sidebar (after: IN-11)
- [x] [IN-13] 2026-12-30 Use [provider marks](room-design.md#provider-marks) and fix the end-of-debate, narrow and report layouts (after: IN-12)
- [x] [IN-14] 2026-12-30 Explain the steps, modes and views in the demo ([page](room-design.md#how-it-works-page)) (after: IN-13)
- [x] [IN-15] 2026-12-30 Use the [seats icon](room-design.md#icon) and rewrite How it works in plain language (after: IN-14)
- [x] [IN-16] 2026-12-30 Rewrite the README and Examples in plain language (after: IN-15)
- [x] [IN-17] 2026-12-30 Rewrite [what each model is told](architecture.md#what-each-model-is-told) in a debate and keep answers that were being lost (after: IN-16)
- [x] [IN-18] 2026-12-30 Show leads and reviewers [everything they are asked to judge](orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage) and fix scheduled reviews that repeated after a restart (after: IN-17)
- [x] [IN-19] 2026-12-31 Let [long debates](architecture.md#long-debates) run whole: prompts through standard input, ten minutes per answer and no overall limit by default (after: IN-18)
- [x] [IN-20] 2026-12-31 Close gaps in [team reviews](orchestration-journal.md#hu-07-scoped-colleague-turns-and-usage), lead prompts and schedules found by a second review (after: IN-19)
