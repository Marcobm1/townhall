# CO-01 · Offline workflow journal

The [DS-02 contracts](orchestration-contracts.md) and [DS-03 policy](orchestration-policy.md)
define the workflow and authorization rules. CO-01 adds the offline data layer
in `townhall.workflow` and `townhall.workflow_store`. CO-02 adds an offline
coordinator driven by simulated host and reviewer observations.

## Plans and IDs

Assign IDs once with `new_id()` or supply stable application IDs. Task IDs are
local to an objective. An attempt key is `(objective_id, task_id, number)`, with
consecutive numbers starting at one. Event IDs are unique across the database.
Use the same event ID and payload when retrying a journal write.

A plan binds objective completion criteria to task outputs. Tasks can use a
registered repository or work folder and can also produce a logical output,
such as a comparison, without a filesystem resource. `validate_plan()` checks
every reference and returns a prerequisite-first order. For example, a plan
listed as `write, total` with `write` depending on `total` yields `total, write`.
A cycle in another branch rejects the whole plan. Resource keys are registered
identities. Host resolution and capability authorization are separate steps.

Plan revisions retain their parent revision. Changed or retired tasks require
fresh IDs, and amendments preserve accepted and attempted tasks. Mandate
revisions retain the original mandate ID and the plan revision each approval
covered. An outstanding attempt keeps the revisions and epoch it was recorded
with even if the active plan or mandate changes.

## Writing and reading

Open `WorkflowJournal(path)` with a SQLite file. It can coexist with
`TownHallStore` in the same file. The journal tracks its own schema version
in `workflow_schema`. SQLite WAL and full synchronization protect committed
writes. Migrations run in one transaction. Database triggers prevent updates,
deletions and replacements of existing events.

Use the record dataclasses with `dataclasses.asdict()` for structured payloads.
For example, after building an `Objective`:

```python
from dataclasses import asdict

from townhall.workflow import new_id
from townhall.workflow_store import EventKind, WorkflowJournal

journal = WorkflowJournal("workflows.sqlite3")
registration_id = new_id()
journal.append(
    objective.objective_id,
    EventKind.OBJECTIVE_REGISTERED,
    asdict(objective),
    event_id=registration_id,
    actor_id=objective.owner_id,
    expected_sequence=0,
)
```

| Event | Payload |
| --- | --- |
| `objective_registered`, `plan_installed`, `mandate_installed` | `Objective`, `Plan` or `Mandate` respectively |
| `workflow_state_changed` | `state` from `WorkflowState` |
| `task_state_changed` | `task_id` and `state` from `TaskState` |
| `attempt_reserved` | `AttemptRequest`, which references the immutable task in its plan revision and records its host, worker and reservation |
| `attempt_bound` | `key` as an `AttemptKey` and `job_id` |
| `attempt_settled` | `AttemptSettlement` with the host's terminal outcome, observation ID and reported usage |
| `note` | Audit details as a JSON object |

`append()` checks `expected_sequence` inside the same transaction that writes
the event. If two writers both read sequence 5, only one can write sequence 6.
An identical retry returns the prior event even if the sequence has advanced.
An event ID reused for different content raises `JournalConflict`.
The caller supplies the authenticated actor and may record a causal ID and
reason. Use a `note` to record a rejected proposal while preserving the active plan.

`load(objective_id)` reconstructs the state from all events. Call
`events(objective_id, after=sequence)` to read new entries or call
`replay(journal.events(objective_id))` to rebuild from the full log offline.
Replaying the complete history on read and before a new write keeps a single
source of truth and suits the finite offline workflows. Its cost grows with
the objective's history. A checkpoint cache can be added if that becomes a
measured bottleneck.

## Budget accounting

Each mandate records finite task, revision, attempt, concurrency, turn and time
limits and a separate cost limit per unit. Cost amounts are integers in
declared units. For example, use `micro_usd` for millionths of a dollar and
`quota_basis_points:fake` for hundredths of a percentage point of that
provider's quota. The caller must use the same scale for limits, reservation
and usage. Units have independent balances.

An accepted reservation records the attempt and adds its worst-case cost to
the reserved balance in one event. A settlement releases the original
reservation and records actual spend for each reported unit. A missing usage
unit settles at the worst-case amount. Reported usage above the reservation
remains recorded in full. An unexpected unit is rejected and leaves the
attempt outstanding for reconciliation. Both spent and reserved balances
survive mandate revisions, including when a revision removes a unit.

## CO-02 offline coordinator

Use `WorkflowCoordinator(FakeHost(journal))` with an active journaled workflow
and a mandate for its current plan. `advance(objective_id)` reconciles host
observations and schedules work until it needs another observation. The fake
host progresses when the caller uses `host.finish(attempt_key, outcome)`. The
default fake reviewer accepts successful synthetic results. Pass a
`FakeReviewer(rejected_tasks=...)` to script rejections and reuse the script
when reopening a simulation.

For example, if `summary` depends on `collect` and `compare`, it becomes ready
once both are accepted. A failed task blocks its descendants, and independent
branches still run within the concurrency limit. Reserved and submitted
attempts both count toward the cap. The coordinator waits for every task to
close. It completes the objective when every bound required output belongs to
an accepted task, or fails it and lists the unmet objective criteria.

The journal commits an attempt before delivery. The fake host stores the
request and its stable job ID in a separate table in the same SQLite file.
A crash after delivery leaves the job discoverable by attempt key. A crash
before delivery permits sending the original reservation while it is current.
The fake host serializes admission with journal updates, fencing stale
reservations and refusing new jobs after Stop. The shared file lets offline
tests exercise these races and reopen both stores without external services.

`request_stop(objective_id, owner_id=...)` records `stopping` before further
admission. Call `advance()` to withdraw undispatched tasks, fence unbound
reservations or cancel live jobs, and record terminal observations. If a job
finishes during Stop, its actual outcome remains in the journal. The workflow
reaches `cancelled` once all attempts are reconciled. A paused workflow still
reconciles observations while deferring review and new dispatch until resumed.

Each task has one simulated attempt with zero cost. CO-03 adds authenticated
mandate checks, eligibility, expiry, grants, retries and the remaining budget
limits.

## Verification

`pytest -q tests/test_workflow.py` covers folder and resource-free plans, invalid
graphs, event retries, racing writers, budget reconciliation across mandate
revisions, and replay after process exit before and after the SQLite commit.
It also verifies migration of an existing debate database and a version 1
journal, rollback on migration failure and refusal of a newer schema.

`pytest -q tests/test_workflow_coordinator.py` covers ready tasks, shared
capacity, failure propagation, independent branches, Stop and stale admission.
It also exits a child process before delivery, after delivery and after host
completion to verify that reopening records one attempt and one settlement.
