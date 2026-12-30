# Decisions

Decisions moved out of `STATUS.md` by `baton status compact`, newest first. The
ones that still shape daily work stay in `STATUS.md`; the detail lives in the
linked topic docs.

- 2026-12-01 (claude-code): AI-03 pilot refuses non-`read_artifact` or out-of-grant plans before installation, never dispatches tasks, and ends with Stop; handoffs commit on colleague agreement only ([journal](orchestration-journal.md#ai-03-read-only-pilot-with-two-model-families)).
- 2026-12-01 (antigravity): HU-02 connects `WorkflowCoordinator` via versioned `HostRunnerAdapter` and duck-typed `HuoBridgeClient`, pausing on conflicts and separating enqueue from completion ([journal](docs/orchestration-journal.md#hu-02-host-runner-adapter-and-result-reconciliation)).
- 2026-12-01 (antigravity): HU-01 reuses Huo's single `TaskStore`/`Runner`, CH-07 thread links and hardened Docker sandbox (`tasks.policy_key`, `host_mandates`/`host_attempts`), enforcing DS-03 checks 3–6 and disabling auto-merge (`Marcobm1/baton` PR #170).
- 2026-12-01 (antigravity): AI-02 enforces host-resolved evidence and reviewer independence fail-closed, and prevents council consensus from accepting a result without task evidence ([journal](orchestration-journal.md#ai-02-evidence-based-reviews-and-council-bridge)).
- 2026-12-01 (antigravity): AI-01 refuses edit-capable providers (`gemini`) on unisolated non-repo workspaces and binds authoritative workflow IDs/epochs outside model JSON ([journal](docs/orchestration-journal.md#ai-01-read-only-lead-adapter)).
- 2026-12-01 (antigravity): CO-04 tracks active lead/epoch separately from plan revision, supersedes competing offers on epoch change, and records rejected amendments as notes ([journal](docs/orchestration-journal.md#co-04-lead-recommendation-handoff-and-bounded-replanning)).
- 2026-12-01 (codex): CO-03 binds owner gates to a digest and records their use in the journal. Fake job deadlines and turns persist across restart ([journal](docs/orchestration-journal.md#co-03-offline-mandate-and-limits)).
- 2026-12-01 (codex): CO-02 stores fake host admissions in the same SQLite file as the journal to exercise restart, duplicate delivery and Stop offline ([journal](docs/orchestration-journal.md#co-02-offline-coordinator)).
- 2026-12-01 (codex): CO-01 uses the SQLite event log as the source of truth for workflow state and integer budgets in declared units ([journal](docs/orchestration-journal.md)).
- 2026-11-30 (claude-code): DS-03 proposes default-deny `(operation, resource, scope)` grants, fail-closed provider and cost signals, owner gates for expansion and side effects, host re-checks at enqueue and start ([policy](orchestration-policy.md)).
- 2026-11-30 (codex): DS-02 proposes a stable key per work attempt, criterion-level evidence for acceptance and an epoch check for agreed lead transfers ([contracts](orchestration-contracts.md)).
- 2026-11-30 (codex): For managed objectives, Town Hall owns workflow dispatch and acceptance. Huo owns worker execution and reports its outcome ([DS-01](orchestration-inventory.md)).
- 2026-11-30 (Marco): Accepted the revised orchestration roadmap: reuse Huo's chat workers and sandbox, general work inside the Huo phase, earlier read-only real pilot, 21 tasks ([plan](orchestration-plan.md#revision-2026-11-30)).
- 2026-11-30 (owner): Recommend and confirm the initial lead, maximize autonomy within an approved mandate, allow colleague-agreed handoffs, and target general-purpose work from the start ([vision](orchestration-vision.md)).
- 2026-11-30 (chatgpt): Planned the collaborative orchestrator as an offline-first, gated roadmap with Huo and standalone adapters; owner approval gates preserve current permissions ([plan](orchestration-plan.md)).
- 2026-11-30 (owner): The future collaborative orchestrator belongs in Town Hall, standalone and integrated in Huo; AI colleagues rotate leadership without a permanent provider hierarchy ([vision](orchestration-vision.md)).
- 2026-11-27: After the first real Windows debate: no core model in the guest pool, Borda fallback for a failed guest, ~22 KB prompt budget, immediate cancel ([detail](history.md)).
- 2026-11-27: The standalone web server stays standard-library only, binds to 127.0.0.1, checks CSRF on every POST and escapes all HTML ([detail](history.md)).
- 2026-11-27: CLI adapters stay standard-library only, and git workspaces run in a detached disposable worktree so no participant can change the owner's tree ([detail](history.md)).
- 2026-11-27 (Marco): Build Town Hall as a standalone open-source Python library (`Marcobm1/townhall`) first, then mount it inside Huo (`/townhall`).
- 2026-11-27: Keep the `townhall/` core standard-library only (zero runtime dependencies) so it embeds cleanly into Huo or any other host without version conflicts.
- 2026-11-27: Default to 1 cross-critique round in `council` mode (configurable to 2) to balance quality against 5-hour quota windows, with a blind parallel Round 1 to avoid anchoring/sycophancy and a user-chosen moderator for the final synthesis.
- 2026-11-27: Two modes: a structured `council` (with a consensus-picked 4th guest) and a time-boxed `open_floor` that always ends with a summary ([detail](history.md)).
