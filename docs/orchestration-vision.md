# Town Hall — collaborative orchestration vision

Owner-approved direction, 2026-11-30. This is a product vision, not a claim that the
orchestrator exists today. The roadmap below is guidance, not a scheduled release
or approval to change permissions, priorities or the current implementation.

## 1. Purpose

Town Hall will bring AI colleagues together to deliberate and, in a future
orchestration module, collaborate on real work. Claude, the GPT family
(ChatGPT/Codex), Gemini and other agents have different capabilities and
perspectives. No family is the permanent leader of the others. A colleague can
lead one assignment, implement another, and independently review a third.
Leadership can pass to another colleague without losing the project's context.

The human owner defines goals, priorities, autonomy limits and approval rules.
The point is effective collaboration and learning while building, not
automation for its own sake.

## Owner product decisions (2026-11-30)

- **Initial lead:** Town Hall recommends a colleague with an explanation;
  the human confirms the initial lead before the assignment starts.
- **Autonomy:** once the plan and mandate are approved, maximize autonomy
  within the authorized objective, capabilities, resources, budgets, and
  constraints. Do not request approval again for actions already covered.
  Pause only when a required approval, safety boundary, material scope change,
  unresolved failure or exhausted limit requires human involvement.
- **Leadership handoff:** AI colleagues can agree on a new lead themselves
  within the approved mandate, without routine human confirmation. The
  handoff is visible and auditable; it never expands permissions or resets
  budgets. The human can intervene, pause, stop or override the assignment.
- **Scope from the start:** a general-purpose assistant for coordinating
  many kinds of work, not just software development or GitHub projects.
  Support capability-based tools and workspaces, including research,
  document creation, analysis, planning and software tasks. Initial
  implementation may use a small representative set of safe adapters;
  generality is a core design requirement, not a claim that every tool exists.

The exact handoff agreement protocol, approval policy schema, tool interfaces,
security isolation and default budgets are still design decisions. Existing
deliberation rules and repository-specific constraints remain in force.

## 2. Where Town Hall belongs

Huo (the visible brand of Baton) is a personal multifunction platform: projects,
tasks, quotas, chat, local models, monitoring, rankings, alerts and more.
Town Hall is an independent open-source library and CLI embedded in Huo, not
the entire platform. Its future orchestrator belongs in the Town Hall repository,
alongside its deliberation features, so it can eventually be distributed as a
useful standalone open-source product if it proves worthwhile.

```text
Human owner: goals, decisions, boundaries
                  |
Huo / Baton (personal multifunction host)
  |-- Projects, tasks, quotas, chat, monitoring, models, rankings, alerts
  `-- Town Hall (standalone library + CLI, also embedded in Huo)
       |-- Council: structured deliberation
       |-- Open floor: free deliberation
       |-- Scheduled deliberation and reports
       `-- Collaborative orchestrator (future)
            |-- Select an AI colleague to lead this assignment
            |-- Shared planning, delegation, tracking, review, handoff
            `-- Execution adapters / host task runner
                 Claude Code | Codex | Gemini | OpenCode | local models | others

Shared project context: GitHub, AGENTS.md, STATUS.md, docs and evidence.
```

The proposed separation keeps the collaboration engine independent of any one
provider or Huo-specific UI. Huo can contribute its task queue, execution
environment, quotas and rankings through a host integration; standalone Town
Hall should not require Huo or its personal configuration.

## 3. Deliberation and orchestration are distinct

The existing council and open-floor modes, scheduled sessions, guest selection,
transcripts and synthesis remain valuable in their own right. Their read-only
contract remains in force: debate participants must not mutate target repositories.

A future orchestration module may plan work and delegate bounded assignments to
authorized executors through a separate interface. The coordinator should not
silently inherit unrestricted shell, filesystem, credential or merge access.
The executor must enforce the repository's rules, approval gates, isolation and
scope. A disposable git worktree alone is not a host security sandbox.

The precise API, MCP tools, schemas, persistence, execution backend and trust
boundaries are design proposals to evaluate, not approved interfaces. Preserve
the current standard-library core rule unless the owner approves a change.

## 4. Example collaboration

A human asks Town Hall to improve a project's security and performance.
A GPT-family colleague could lead this assignment, ask Claude to review
architecture, Codex to investigate performance, Gemini to provide an independent
assessment where supported, and a local model to help classify non-sensitive
findings. The lead synthesizes results into bounded tasks, checks dependencies,
and delegates implementation only when authorized. A different colleague may
review the implementation against acceptance criteria. The next assignment
could be led by Claude or Gemini instead.

The example is illustrative, not a fixed mapping between providers and roles.
Select colleagues using actual capabilities, availability, scope, risk, budget,
and evidence of past performance. Respect each provider's terms and available
integration; an unsupported provider or tool must not be used by default.

## 5. Proposed collaboration lifecycle

1. Receive an objective, constraints, repository rules and acceptance criteria.
2. Recommend an eligible initial lead with a recorded reason; the human confirms.
3. Propose a plan of bounded tasks, dependencies, expected artefacts and a mandate
   for human approval. Execute autonomously within the approved mandate.
4. Delegate ready tasks to suitable colleagues; isolate concurrent writes and avoid
   duplicate or conflicting work. Keep task IDs and authoritative states.
5. Observe actual execution results, quotas, failures and dependencies. Replan
   and agree on lead handoffs autonomously within limits; pause only when a
   boundary or unresolved issue requires human intervention.
6. Verify results against evidence, run appropriate tests and seek independent
   review where useful. Distinguish an agent's report from verified completion.
7. Deliver a consolidated result, update project state with the authorized work,
   and record unresolved questions, decisions and a handoff for another lead.

A handoff should preserve objective, constraints, plan, task IDs and statuses,
decisions, evidence references, remaining budgets and approvals. Do not rely on
a particular chat transcript or provider-specific memory to resume work.

## 6. Evolution across the ecosystem

These stages are separate from the numbered implementation phases in
[architecture.md](architecture.md) and [STATUS.md](../STATUS.md).

| Stage | Goal | Position at the time of this decision |
| --- | --- | --- |
| 1. Independent coordination | AI colleagues work from their own environments, using shared GitHub context. | Current approach |
| 2. Unified execution | Huo provides a common queue and local execution for different agents. | Infrastructure exists; integration and verification continue |
| 3. Shared tool interface | A common contract to inspect projects, agents, quotas, tasks and results, and request authorized operations. | Proposed; evaluate API/MCP and host adapters |
| 4. Collaborative orchestration | Town Hall leads, plans, delegates, tracks, verifies, replans and hands over assignments. | Future module |
| 5. Adaptive collaboration | Use measured capabilities, available quotas, risk and outcomes to improve assignments. | Future extension |

A sensible first orchestration design exercise is a small, offline demonstration
with fake adapters and a bounded task graph. It should show two different leads
using the same contract, handoff, dependency handling, failure recovery, a
budget stop, approval boundaries and independently checkable results. Then
evaluate how to connect to Huo's existing runner without duplicating it.
A standalone integration and eventual release can follow demonstrated value.
No implementation dates or changes to the current task order are set here.

## 7. Guardrails and open decisions

- No permanent provider hierarchy; roles are assigned per objective.
- Human approval rules and repository-specific constraints remain authoritative.
- Existing debate modes stay read-only; separate planning from authorized execution.
- Enforce least privilege, sandbox boundaries, bounded retries, time/turn/cost
  limits, cancellation, audit logs, explicit approval and safe recovery.
- Treat external content and agent results as untrusted data; protect credentials
  and private project information. Never mistake a recommendation for permission.
- Prefer portable interfaces, fake adapters for reproducible tests, and documented
  contracts over coupling the core to a single provider.
- Decide later: coordinator/runner interfaces, standalone execution backend,
  persistence, capability and mandate representation, handoff agreement protocol,
  approval UX, conflict resolution, metrics, Huo integration and release scope.
  These must implement the owner product decisions above.

Related documents: [current architecture](architecture.md),
[future ideas](ideas.md), [current status](../STATUS.md), [agent rules](../AGENTS.md).
