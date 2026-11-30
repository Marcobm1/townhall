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

## Approved product requirements (2026-11-30)

The owner confirmed these four decisions after the initial roadmap:

1. Town Hall recommends the initial lead, explains why and waits for human confirmation.
2. An approved plan grants maximum autonomy within its explicit mandate.
   In-scope delegation, retries, bounded replanning and execution do not require
   repeated approvals. Material scope or capability changes, hard budget limits,
   and mandatory policy gates still require intervention.
3. AI colleagues can agree on leadership transfers without routine human
   confirmation; preserve the mandate, budgets, task state and audit trail.
4. Town Hall is a general-purpose assistant from the start. Repositories are
   one workspace type, not a prerequisite for an objective, task or result.

Design workflows around a generic objective, typed resources and capabilities,
rather than repository IDs or git commits. A result can be a document, dataset,
research report, decision or code change. Evidence and acceptance are
domain-specific. Reuse GitHub/STATUS.md only when relevant to a tracked project.
Initially demonstrate a bounded set of representative work types, then add
optional adapters without changing the core. External APIs, network access,
personal data and side effects must have their own enforceable grants.

## What already exists and should be reused

Based on Town Hall's current architecture, status, and Huo's project-detail,
task-map roadmap, security, task-defaults, Town Hall and auto-merge docs:

- Town Hall: deliberation engine, participant adapters, SQLite storage,
  cancellation/budgets, CLI, standalone web UI, schedules, exports.
- Huo: task queue and dependency-aware map/runner, per-repo task worktrees,
  quota/model discovery and ranking, authentication, task reports, SSE,
  review/merge workflow, local agent chat and approval UI.
- Huo, added 2026-11-29/30: chat workers (CH-07: a chat agent sends a plan
  item to a queue task and gets its report back, already a small single-lead
  orchestrator), goal with a capped auto-continue (CH-05), step-for-you cards
  (CH-06), an MCP tool server for agents (plan tool only), work folders without
  a repository (GN-62/63) and the Docker sandbox for agents (GN-46/65/67).
  DS-01 must decide what the orchestrator reuses from these and where its
  boundary with CH-07 lies, so Huo never runs two competing orchestrators.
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
  lead recommendation -> human confirmation -> approved mandate / task DAG
  workflow store + audit events + budget/policy enforcement
  scheduler -> executor interface -> results / evidence
  reviewer / optional council -> acceptance decision
  agreed handoff -> another lead using same persisted state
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
| CO — Offline core | Tested state machine, fake runner, DAG, budgets, handoff and demo | CO-05: deterministic demo and unchanged deliberation tests |
| AI — Real colleagues, read-only | Lead/reviewer adapters and evidence-based read-only pilot | AI-03: verified real outputs and safe failure behavior |
| HU — Huo execution, repo and non-repo | Policy-aware bridge on Huo's queue and sandbox, orchestrator UI, recovery and independent audit | HU-05: explicit human approval and controlled write pilot in a repo and a work folder |
| Later (AD, RL) | Adaptive recommendations and benchmark; standalone backend, packaging, security and release | RL-03: human decides publication |

Some offline core work can run in parallel with the policy design, but no real
execution precedes DS-04. AI-01 starts once the fake coordinator loop (CO-02)
works, so real read-only models are tried early. HU-01 can be developed in
parallel with real lead adapters; HU-02 joins them. RL-01 can start once the
core and policy are approved.

## Revision 2026-11-30

Codex's first roadmap had 26 tasks. After review, Marco accepted a 21-task
version with the same product requirements and gates:

- **Reuse what Huo already has.** DS-01 now inventories CH-05/06/07, the MCP
  tool server, the Docker sandbox and work folders, and fixes the boundary with
  CH-07. HU-01 builds on the queue, CH-07 workers and the sandbox.
- **General work inside the Huo phase.** GW-01 and GW-02 were merged into
  HU-01 and HU-05: the bridge supports repository and work-folder resources
  from the start, and the controlled pilot covers a disposable repository and
  a scratch folder. This honours requirement 4 instead of deferring it.
- **Real read-only models earlier.** AI-01 depends on CO-02 instead of CO-06;
  read-only calls are low risk and teach early how real models behave.
- **Fewer, shorter tasks.** CO-01+CO-02 (models and journal), AD-01+AD-02 and
  RL-02+RL-03 were merged; RL-02 builds on GN-05's packaging instead of
  repeating it. Descriptions stay at one or two lines, detail stays here.
- **Effort to match the work.** Mechanical tasks (models, demo, packaging,
  inventory, pilot) are recommended at medium effort.
Existing deliberation work remains in its own group (GN); no task has been marked
complete merely for writing this plan, and its optional release is not a
prerequisite of orchestration.

## Proposed implementation of approved autonomy (detail to decide at DS-04)

1. Read-only and demo operations before a mandate is approved. Allow scoped
   writes through policy-aware executors, within explicitly authorized resources.
2. Confirm the recommended initial lead and approve the plan/mandate at the
   start. The mandate explicitly identifies capabilities, resources, permitted
   side effects, budget and mandatory gates. In-scope work proceeds without
   per-task human confirmation; approval is not inferred for actions outside
   it or actions requiring separate approval by repository or provider rules.
   The controlled pilot must prove both autonomous execution and refusal of
   out-of-scope actions; no production auto-merge is implied.
3. Colleagues may agree on an eligible successor and hand over leadership
   autonomously inside the mandate. Propose a recorded offer and acceptance,
   validated eligibility and an atomic change of lead; the old lead loses
   dispatch authority, running tasks keep their IDs, and budgets/grants never
   reset. If there is no agreement or eligible successor, pause safely rather
   than invent consensus. Allow human override and stop; define the exact
   agreement protocol in DS-02/DS-04.
4. Unknown quota/cost is not unlimited. Set finite time, turn, task, retry and
   concurrency caps; fail closed if a required policy signal is unavailable.
5. Provider automation must be supported by actual configuration and terms.
   In particular, check Huo's existing GN-66 decision before enabling Gemini
   automation; do not circumvent a disabled or unsupported provider.
6. Treat prompts, repository content and agent output as untrusted. Validate
   structured requests, constrain access and avoid exposing private context.
   Do not route model-authored tasks to unrestricted shell or auto-merge.
7. No hidden permanent hierarchy or enforced provider-to-role mapping.

These are proposed mechanisms for implementing the approved product decisions,
not a change to existing Huo permissions. In DS-04 review exact mandate scope,
backend isolation, handoff agreement protocol, budget defaults and pilot tools.
Do not reopen the four agreed product requirements unless the owner changes them.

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
For the first write pilot (HU-05), use an explicitly approved disposable
repository and a scratch work folder; prove in-scope work can finish
autonomously, an agreed handoff needs no human click, and out-of-scope requests
are blocked. The work-folder part uses research and document/data-analysis
tasks with inspectable artefacts; no real external side effects are required.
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
