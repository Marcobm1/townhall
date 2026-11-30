# Town Hall — orchestration action plan

Drafted 2026-11-30 at the owner's request, building on [the approved vision](orchestration-vision.md).
The executable checklist lives in [STATUS.md](../STATUS.md), not in this document.
Task IDs below refer to that checklist. The plan is authorized for planning and
bounded work in accordance with repo rules, not blanket authorization for live
execution, permission changes, merges or publication. Implementation choices
remain provisional until the relevant decision gates.

## Target and scope

Deliver an independent, open-source-ready orchestration module within Town Hall
that also embeds inside Huo. AI colleagues can lead, implement, review or hand
over an assignment without a permanent provider hierarchy. The human chooses
objectives, limits and approval policy. The existing council and open-floor
modes remain read-only, with their current features and tests preserved.

A successful minimum product can take a bounded objective, produce a validated
plan, execute or delegate eligible tasks through an authorized adapter, show
progress, handle a failure or restart, accept or reject a result based on
evidence, transfer leadership and export an auditable report. The initial
real-write pilot is restricted to a disposable test repository and requires
explicit approval. The standalone product must not require Huo.

## What already exists and should be reused

Based on Town Hall's current architecture, status, and Huo's project-detail,
task-map roadmap, security, task-defaults, Town Hall and auto-merge docs:

- Town Hall: deliberation engine, participant adapters, SQLite storage,
  cancellation/budgets, CLI, standalone web UI, schedules, exports.
- Huo: task queue and dependency-aware map/runner, per-repo task worktrees,
  quota/model discovery and ranking, authentication, task reports, SSE,
  review/merge workflow, local agent chat and approval UI.
- GitHub: project rules and STATUS.md as durable project context.

The Huo queue's existing full-permission/auto-merge routes are **not** an
appropriate default destination for arbitrary model-generated tasks. A separate
policy-aware bridge must enforce scope and approval before any such delegation.
A worktree prevents incidental git checkout conflicts but is not a security
sandbox. Do not copy the existing runner or make Town Hall depend on Huo:
define an adapter, keep actual execution with the host when embedded, and
reconcile durable run IDs across the boundary.

## Proposed architecture and ownership

```text
Human owner
  objective + constraints + approval policy
              |
Town Hall orchestration core (standalone, stdlib)
  lead adapter -> validated plan / task DAG
  workflow store + audit events + budget/policy enforcement
  scheduler -> executor interface -> results / evidence
  reviewer / optional council -> acceptance decision
  handoff -> another lead using same persisted state
              |
       +------+------+
       |             |
 Huo host adapter   Standalone adapter
 existing queue     bounded portable backend
 quotas/ranking     demo/read-only by default
 permissions/UI     explicit capabilities
```

The orchestration runtime store is not a second source of project truth:
workflow/task execution state belongs to runtime storage, while project progress
and accepted decisions belong to GitHub STATUS.md. In Huo, the existing task queue
owns real task execution status; Town Hall references and reconciles it rather
than running a duplicate job. Define responsibility for every transition in DS-02.

## Phase gates and delivery order

| Group | Deliverable | Exit gate |
| --- | --- | --- |
| DS — Discovery and design | Reuse inventory, versioned contracts, threat model and autonomy decisions | DS-04: human approves decisions |
| CO — Offline core | Tested state machine, fake runner, DAG, budgets, handoff and demo | CO-06: deterministic demo and unchanged deliberation tests |
| AI — Real colleagues | Lead/reviewer adapters and evidence-based read-only pilot | AI-03: verified real outputs and safe failure behavior |
| HU — Huo integration | Policy-aware execution bridge, orchestrator UI, recovery and independent audit | HU-05: explicit human approval and controlled write pilot |
| AD — Adaptive collaboration | Capability/quota/ranking recommendations and benchmark | AD-02: measured comparison against baseline |
| RL — Standalone product | Portable backend, packaging, security and release preparation | RL-04: human decides publication |

Some offline core work can run in parallel with the policy design, but no real
execution precedes DS-04. HU-01 can be developed in parallel with real lead
adapters; HU-02 joins them. RL-01 can start once the core and policy are approved.
Existing deliberation work remains in its own group (GN); no task has been marked
complete merely for writing this plan, and its optional release is not a
prerequisite of orchestration.

## Proposed safety defaults to decide at DS-04

1. Read-only and demo operations by default. Allow bounded writes only through
   the policy-aware executor, within explicitly approved repositories/workspaces.
2. Human approval of the initial plan and each write task for the first pilot.
   Allow future plan-level grants only after an explicit policy decision.
   Never assume approval for a merge, deployment, credential access, new repo,
   external side effect or permission escalation.
3. Allow the lead to recommend a colleague and propose replanning or handoff
   within budgets, but persist the mandate and require reapproval for material
   scope changes. Initial handoffs are explicit and visible.
4. Unknown quota/cost is not unlimited. Set finite time, turn, task, retry and
   concurrency caps; fail closed if a required policy signal is unavailable.
5. Provider automation must be supported by actual configuration and terms.
   In particular, check Huo's existing GN-66 decision before enabling Gemini
   automation; do not circumvent a disabled or unsupported provider.
6. Treat prompts, repository content and agent output as untrusted. Validate
   structured requests, constrain access and avoid exposing private context.
   Do not route model-authored tasks to unrestricted shell or auto-merge.
7. No hidden permanent hierarchy or enforced provider-to-role mapping.

These are proposed defaults, not a change to existing Huo permissions. Review
approval granularity, backend isolation, handoff control and budgets in DS-04.

## Acceptance and measurement

Use fake adapters for deterministic unit/integration tests before real model
calls. Every phase needs negative cases, not only a happy path: invalid plans,
cycles, duplicate dispatch, timeouts, denied or stale approvals, hostile agent
output, missing capabilities, unavailable quotas, cancellation, failed
dependencies, crash recovery, conflicting repository changes and evidence
mismatch. Record exact task IDs, runs, versions, timings, tests and commit/PR
references when applicable. Do not claim success from an agent report alone.

For the read-only pilot, use two supported families in separate lead roles,
handoff on a harmless bounded problem, and compare quality and evidence.
For the first write pilot, use an explicitly approved disposable repository.
For adaptive selection, compare against a single-agent baseline with the same
objective and budget; measure correctness/acceptance, elapsed time, cost/quota
where available, human interventions, failures, retries and audit completeness.
Record missing measurements as unknown.

## Integration and project-management notes

- The Huo task map reads the default branch's STATUS.md. The groups, IDs and
  after-dependencies are maintained there; mark tasks done only after evidence.
- Tasks HU-01 and HU-03 target the Baton repository via the Repo directive.
  Follow both repos' rules, update the destination's status as required and
  verify/close the original Town Hall task once the work is accepted.
- Recommendations are starting values, not assignments; Huo validates actual
  local availability. Never assume a provider, model or quota is available.
- When the first read-only pilot works, review the plan with independent
  colleagues before authorizing real writes. After the write pilot, revisit
  whether adaptive selection and standalone release are worth the effort.
- Keep STATUS.md compact, archive logs according to AGENTS.md and do not edit
  the generated projects INDEX.md manually.

No dates or change to official priority are implied. No release is scheduled
until the owner approves it.
