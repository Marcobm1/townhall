# DS-02 · Workflow contracts, task states and evidence

Proposed version 1 for the offline core and future host adapters. Under the
[DS-01 boundary](orchestration-inventory.md), Town Hall decides which work may
proceed and which results count. The host owns the queue, isolation, execution
and observations of actual work. In standalone mode a scoped executor fills
the host role. DS-03 specifies enforceable policy and DS-04 reserves approval
to the owner. Existing deliberation runs stay read-only.

## What crosses the boundary

Every record carries `version: 1` and a stable, opaque `objective_id`. IDs
are nonempty strings, revisions and epochs are positive integers, timestamps
are UTC, and lists of IDs contain no duplicates. References resolve within
their objective unless explicitly host-qualified. Reject unsupported versions,
unknown operations or resource kinds, missing required fields and broken
references before acting. Model-authored text can propose records. Only the
named authority can attest a fact or commit a transition.

| Record | Required data and meaning | Authority |
| --- | --- | --- |
| Objective | Owner ID, goal, constraints, typed resources, measurable completion criteria. Record the lead recommendation and reason, human confirmation, current lead ID and lead epoch, active plan and mandate revisions, and workflow state as they become known. | Town Hall records the human decision and owns the workflow. |
| Plan | Immutable revision, parent revision on amendment, proposer and epoch, finite nonempty list of tasks, and mapping from each objective criterion to its required task outputs. | Town Hall validates the entire proposal before installing it. The initial plan requires human approval. |
| Task | Stable task ID, bounded instruction, prerequisite task IDs, required capabilities, expected outputs and named acceptance criteria with a verification method for each. The runtime projection adds state, attempts and verdicts. | Town Hall owns the definition, readiness and acceptance. A lead proposes changes. |
| Mandate | ID and revision, approving human and decision reference, objective and approved plan revision, allowed capability/resource pairs, eligible actors/providers, permitted side effects, allowed replanning, mandatory gates, expiry and finite budget limits. Track spent and reserved units per objective across revisions. | Town Hall records authenticated approval and checks scope before dispatch. The host enforces the effective grant at enqueue and before starting work. |
| Result | Immutable result ID, attempt key, host and job ID, terminal host outcome and reason, observed start (if started) and finish time, usage or explicit unknown, typed evidence references and any partial outputs. | Host attests the observation. Town Hall records a separate verdict with result ID, reviewer, per-criterion findings and supporting evidence. |
| Event | Unique event ID, objective-local sequence, kind, authenticated actor/source, UTC time, affected IDs/revisions, causal command or host observation ID, transition and its reason/evidence. | Town Hall appends the journal entry atomically with the state change. Host observations retain their source ID and order/version for deduplication. |
| Handoff | Offer ID, outgoing and proposed incoming lead IDs, expected epoch, plan and mandate revisions, reason, expiry, checkpoint reference (journal sequence), successor decision and outcome. | Town Hall records the two colleagues' decisions and commits the transfer. |

A resource is a pair `(kind, key)` resolved by the host. For example,
`(repository, demo)` names a registered checkout and `(work_folder, briefs)`
names a registered folder. Bind work to an input revision or snapshot when
its acceptance depends on those bytes. A capability binds **one operation to
one resource and scope**, such as `(write_artifact, work_folder:briefs,
summary.md)` or `(run_check, repository:demo, unit-tests)`. The adapter defines
the supported operations and resolves named checks and output locations
inside that resource. Permission on one resource cannot be combined with an
operation granted on another. Reading inputs, writing outputs, network use
and external side effects require their respective grants.

For example, the following task belongs to the first plan for a weekly brief.
Its capability list is a request that must fit the owner's mandate. The host
resolves the input snapshot and interprets each scope relative to the folder.

```json
{
  "version": 1,
  "objective_id": "weekly-brief",
  "task_id": "total",
  "instruction": "Write the sum of the weekly counts in summary.md.",
  "depends_on": [],
  "inputs": [{"resource": ["work_folder", "briefs"], "path": "counts.csv", "snapshot": "week-48"}],
  "capabilities": [
    {"operation": "read_artifact", "resource": ["work_folder", "briefs"], "scope": "counts.csv"},
    {"operation": "write_artifact", "resource": ["work_folder", "briefs"], "scope": "summary.md"}
  ],
  "outputs": [{"id": "summary", "resource": ["work_folder", "briefs"], "path": "summary.md"}],
  "criteria": [{"id": "correct_total", "output": "summary", "verify": "Compare the stated total to the sum from the input snapshot."}]
}
```

Mandate checks include finite time, turns, tasks, retries, cost and concurrency
limits with declared units. Reserve capacity once per attempt before sending.
Settle usage once on reconciliation. If a required cost, quota, isolation or
eligibility signal is unknown, pause. In-scope delegation, retries and allowed
replanning use the existing mandate. Expansion, expiry or a mandatory gate
requires the applicable authenticated decision. A chat Done/Skip or displayed
plan update supplies no grant.

## Admission and leadership

Town Hall owns these workflow transitions. A user interface can relay a
decision only with the identity of the person or colleague who made it.

| From → to | Decision or guard |
| --- | --- |
| New → planning | Register a single workflow owner, record a reasoned recommendation, then obtain human confirmation of the initial lead (epoch 1). Before confirmation only preparation is allowed. Reconcile any pre-existing chat workers before taking ownership. |
| Planning → active | Validate the DAG, bind the approved plan and mandate and record the human's approval. Dispatch starts only after this commit. |
| Active → active (plan revision) | Current lead proposes against the current revision and epoch. Atomically install an admitted in-mandate amendment. Preserve accepted and attempted task definitions, keys, dependencies and costs. Change pending work only, assign fresh IDs to replacements, retain prior revisions. |
| Active → paused → active | Pause new dispatch on owner request, a gate, unresolved failure or uncertain authority. Continue observing outstanding jobs. Resume only once the cause is resolved and the current plan, mandate and limits permit it. |
| Active → completed | All required tasks are accepted, objective criteria are verified and no attempt is outstanding. Journal the final evidence and remaining issues. |
| Active or paused → failed | Record the unmet objective criteria when recovery is exhausted or infeasible. Reconcile outstanding attempts before closure. |
| Any nonterminal → stopping → cancelled | An authenticated Stop fences new work first. Reconcile every reserved or submitted attempt and its partial outputs before closing. Retain the host's actual outcome even if a worker finished during Stop. |

At admission, require unique task IDs, resolvable inputs, valid output and
criterion references, supported and authorized resource/capability pairs
and finite work within limits. Every dependency must name a task in the
proposed plan. Reject self-edges and cycles, including cycles in disconnected
branches. A topological traversal must visit every task. Reject the entire
proposal or amendment on error, retaining the current revision and recording
the reason. No ready subset of an invalid graph may dispatch.

**Agreed handoff.** The current lead offers a specific eligible colleague the
assignment. The successor reads the checkpoint and subsequent journal entries
and explicitly accepts that offer. Town Hall checks both identities, expiry,
current lead/epoch, plan, mandate and eligibility at commit. In one transaction
mark the offer accepted, advance the epoch and install the new lead. A replay
returns the recorded outcome. A competing or obsolete offer cannot win the
same epoch. Refusal, expiry or an unavailable successor closes the offer and
pauses for resolution if a transfer is needed. The owner may override the lead
with a recorded decision and a fresh epoch. Leadership never mints a grant.
Running jobs, attempt keys, budgets, evidence and approvals continue from the
same journal. Only the coordinator can dispatch, and it rejects proposals
from an old epoch.

## Dispatch, execution and reconciliation

An attempt key is the tuple `(objective_id, task_id, attempt_number)`.
Town Hall durably reserves the next number, budget and immutable request
before the first send. The request names the host, plan and mandate revisions,
lead epoch at authorization, worker profile, exact scoped work and expected
outputs. Bind the key to this request. A delivery retry uses the same key and
payload. A work retry creates a new number only after the previous attempt's
outcome and side effects are reconciled and retry policy permits it.

| Owner | From → to | Guard and effect |
| --- | --- | --- |
| Town Hall (task) | New → pending → ready | Install the valid plan. Mark ready only when every prerequisite is accepted. Recheck objective status, epoch, mandate, budget, resource conflicts and gates at reservation. |
| Town Hall (task) | Ready → dispatching | Commit the attempt and reservation once. An absent reply leaves the task dispatching. Look up the attempt by key on its original host. |
| Host (job) | Absent → queued, or refused | Atomically bind key and request to a single durable queue ID at admission. Return the existing binding for identical redelivery, reject a changed payload. A definitive refusal persists the key and reason without a job, so a delayed copy cannot run. |
| Host (job) | Queued → running → succeeded / failed / cancelled | Host owns queue capacity, sandbox and process lifecycle. Queued work can also fail or be cancelled before starting. The host records the terminal outcome and exposes lookup by key or job ID. |
| Town Hall (task) | Dispatching → in_flight | Bind the observed host job ID. Running/queued updates describe that job. If the first observation is terminal, bind and reconcile it directly. |
| Town Hall (task) | Dispatching or in_flight → reviewing / unsuccessful | Match the terminal result to the attempt and bound host job, or reconcile a persisted no-job refusal by host and key. Success enters reviewing. A refusal, failure or cancellation records an unsuccessful attempt, reason and any partial outputs. |
| Town Hall (task) | Reviewing → accepted / unsuccessful | Independently check all criteria. Persist verdict and evidence. Only accepted releases dependents while the objective is active. |
| Town Hall (task) | Unsuccessful → ready / failed | Retry within the same mandate and remaining budget after checking partial effects, or close the task as failed. Pending descendants of a failed task become blocked. Independent branches may continue under policy. |
| Town Hall (task) | Unfinished → cancelled on Stop | Withdraw unsent work. For a possibly submitted attempt, resolve the binding and fence its key against late delivery before treating it as unsent. For an existing job, request cancellation and await a terminal observation. |

Host cancellation is a request until the host observes a terminal outcome.
A missing lookup during normal recovery permits redelivery of the original
request only while authorization is still current. After a Stop, handoff or
revocation, observation of an existing binding remains possible. The host
must fence stale creates before reporting a key definitively absent. Pause on
ambiguity or conflicting results. A timeout alone cannot release a reservation.
Store duplicate observations once, ignore older job versions and preserve
terminal outcomes. Replay the journal in sequence without resubmitting work.
SSE, CH-07 cards and model reports can prompt a lookup. Managed work has one
dispatcher, so Huo's chat continuation and task-map scheduling cannot launch
another worker for it.

## What qualifies as evidence

Each evidence item identifies a kind, scoped resource, immutable locator or
snapshot and digest/revision, producer and attempt. A check also identifies
the check definition, input revision, observed outcome and report. The reviewer
resolves these through an authorized reader, matches the result to the task
and verifies the actual content. Record a finding even when evidence is
missing, stale, unresolvable or contradictory. None of those findings passes.

| Example task | Evidence to inspect | Acceptance decision |
| --- | --- | --- |
| Fix rounding in `repository:demo` | Base and resulting commit, actual diff, and named rounding test report tied to that resulting commit. | Check allowed paths, expected behavior (e.g. 1.25 rounds to 1.3 at one decimal), and test outcome. A green report from the base revision fails the criterion. |
| Write a total in `work_folder:briefs/summary.md` | Input dataset snapshot, named output snapshot and digest, inspected text and an independent recomputation from the input. | For input rows 7 and 5, require the total 12 in the specified document. A folder listing, a matching filename or a worker saying “done” cannot establish the total. |

The [offline examples](orchestration-contract-examples.md) exercise these
acceptance decisions, plan rejection, lost replies and leadership transfer.
