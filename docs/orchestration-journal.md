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

## CO-03 offline mandate and limits

The coordinator checks the whole current plan against the owner-approved
mandate before admitting work. It checks every declared capability and
every input and output path against a grant for the same operation and
resource. A grant for `src/` can cover `src/rounding.py`, while
`tests/test_rounding.py` requires an expansion. A task count includes distinct
IDs across installed revisions, so replacing pending work does not reset
that budget. The journal rechecks mandate, caps and scope conflicts when it
commits the reservation. Autonomous plan amendments belong to CO-04.

The trusted caller supplies the authenticated owner identity. To approve a
mandate, call `approve_mandate(mandate, decision, owner_id=...)` with a
`GateDecision` whose digest is `request_digest(mandate)`. The decision binds
the objective, owner, current mandate revision (revision one for the initial
mandate), exact proposal and expiry. Installing an approved revision reopens
paused admission. The journal records decision use in the same event as the
change and rejects replay after restart. An unchanged or narrowed mandate
can also be installed by an authenticated owner journal event. Expansion,
initial CI grants, renewal after revocation and release of a policy hold
require an exact decision.

Mandate `mandatory_gates` apply to each simulated attempt. Work on
`.github/workflows/` also requires a gate. Read `view.pending_gate` for the
exact `AttemptRequest`, then call `approve_attempt(decision, owner_id=...)` if
the owner approves it. A work retry has a new attempt number and requires a
fresh decision when gated. A delivery retry uses the original reservation
and bound decision. `request_resume()` can reopen ordinary pauses after the
cause is resolved. `revoke_mandate()` fences the named revision and
`advance()` reconciles or cancels its fake jobs.

`FakeHost.submit()` combines enqueue and start into one simulated transaction
and rechecks the fence, provider facts, gate and quote then. Normal tests can
inject a UTC clock into `WorkflowJournal` and a `FakeProvider` into `FakeHost`.
The default fake worker has a declared zero-cost meter in `fake_units`.
Authorize its worker role explicitly and list the data classes it can see.
Synthetic resources default to `public`. A missing readiness, quota,
isolation or cost signal blocks admission. Fake review is a local deterministic
verdict with no provider call. Real lead and reviewer eligibility, host
registries, queues, isolation and actual effects are handled in later phases.
The simulator rejects commit and PR capabilities pending branch-aware host
enforcement, and performs no workspace or network operations.

For example, a two-turn attempt quoted at two units per turn reserves four
units. If it fails after spending three, the next attempt must reserve four
again. Missing terminal usage charges the full reservation. A reported
overrun records the actual cost and pauses the workflow for owner resolution.
Existing reservations can temporarily prevent another reservation. If the
quote cannot fit even without outstanding reservations, the coordinator
pauses. Reconciled worker failures and rejected synthetic reviews can retry
up to the attempt cap. Refusal, cancellation and policy violations never
trigger an automatic work retry.

The fake host persists the attempt deadline and turn count across restarts.
`take_turn()` permits up to the cap and rejects another turn. At the deadline
`lookup()`, `take_turn()` and `finish()` close the job as unsuccessful even
if the scripted outcome was success. Older terminal jobs remain readable.
An older live fake job without a recorded deadline fails closed on observation.

## CO-04 lead recommendation, handoff and bounded replanning

`WorkflowCoordinator.recommend_lead()` evaluates lead candidates fail-closed
against the objective's resource data classes and live `FakeHost` provider
signals (`automation`, `ready`, `quota_available`, `cost_per_turn`). It picks an
eligible lead with a recorded explanation without a fixed provider hierarchy and
waits for owner confirmation. `confirm_lead()` verifies the authenticated owner
and single-use decision ID, installs the initial lead at epoch 1 and transitions
the workflow from `new` to `planning`. Initial plans are installed via
`install_plan()` before owner mandate approval moves `planning` to `active`.

`offer_handoff()` records an open `HandoffOffer` bound to the active lead,
epoch, plan revision, mandate revision, journal checkpoint sequence and UTC
expiry. `respond_to_handoff()` requires the named successor to observe at least
the checkpoint sequence and rechecks mandate and host eligibility at commit.
Acceptance atomically marks the offer `accepted`, supersedes any competing open
offers for that epoch, advances `lead_epoch` by one and installs the new lead
while preserving the mandate, grants, budget balances and bound in-flight jobs.
Replaying the identical decision returns the recorded outcome. Refusal, expiry
or an unavailable successor closes the offer (`declined`, `expired` or
`unavailable`) and pauses the workflow without changing the lead or epoch.
`override_lead()` lets the authenticated owner install another eligible lead at
a fresh epoch. Unsent reservations from an older epoch are fenced by `FakeHost`.

When `mandate.allowed_replanning` is enabled, `propose_amendment()` admits a new
plan revision from the active lead at the active epoch without a new owner
approval, provided the full DAG validates, accepted and attempted tasks stay
verbatim, replacements use fresh IDs, cumulative distinct tasks and plan
revisions remain within caps, and every capability is already covered by the
mandate's grants. Stale lead proposals, disallowed replanning, cap breaches,
cycles or capability expansions are rejected, leave the active plan untouched
and append an audit `note` event explaining why.

## CO-05 offline demo and exported trace

`townhall.workflow_demo` exercises the complete offline core with two
deterministic scenarios (`run_offline_demo()` and `townhall workflow-demo`):

- **`repo` (`demo-repo-rounding`):** a repository objective with initial lead
  recommendation (skipping an unready candidate) and owner confirmation,
  autonomous in-scope dispatch, a rejected out-of-mandate expansion to
  `tests/`, a colleague-agreed handoff across in-flight work, worker failure
  and autonomous retry recovery, and SQLite restart replay.
- **`folder` (`demo-folder-brief`):** a non-repository `work_folder` objective
  with rotating initial leadership (`lead-b` -> `lead-a`), rejected excluded
  path (`.env`) and stale epoch-1 proposals, permanent branch failure, and
  autonomous recovery via bounded in-mandate replanning (`v2` under `m1`).

`export_workflow_trace()` and `render_workflow_trace_markdown()` produce
versioned JSON and Markdown audit traces (`--output-dir` in the CLI) covering
objective metadata, budgets, final task states, handoffs, rejected proposals,
attempts and the full event timeline.

## AI-01 read-only lead adapter

`HU-07` supersedes the original workspace and transport policy described below.
See [scoped colleague turns](#hu-07-scoped-colleague-turns-and-usage).

`townhall.workflow_lead.ReadOnlyLeadAdapter` reuses the existing read-only
`ParticipantAdapter` registry (`cli_adapters.py` + `disposable_worktree`) so a
real model can propose:

- an initial lead recommendation among eligible candidates
  (`recommend_initial_lead()`),
- a validated initial plan (`propose_plan()`) or bounded in-mandate amendment
  (`propose_amendment()`),
- a handoff offer or retain decision (`propose_handoff()`), and
- a successor acceptance or decline (`decide_handoff()`).

Every untrusted input is fenced inside `<<<UNTRUSTED_DATA ...>>>` markers. The
prompt never exceeds the adapter's `max_prompt_chars` (22,000 characters by
default). A reply must contain exactly one JSON object, so a draft or a quoted
example cannot pass for the decision. Authoritative workflow fields
(`objective_id`, `proposer_id`, `revision`, `lead_epoch`, `offer_id`,
`successor_id`, `observed_sequence`) are bound from trusted state rather than
model prose, and explicit mismatches raise `LeadOutputError`. Missing or
failing providers raise `LeadProviderUnavailableError`. Edit-capable CLI
providers without a native read-only flag (`gemini`) fail closed if
`disposable_worktree` cannot isolate the workspace (for example on a plain
`work_folder`). Each proposal carries a required nonempty `rationale` recorded
in the SQLite journal via `WorkflowCoordinator`.

## AI-02 evidence-based reviews and council bridge

`townhall.workflow_review.EvidenceReviewer` implements DS-02 evidence checks and
DS-03 reviewer independence on top of Town Hall's read-only adapters and
`TownHallEngine`:

- **Host-resolved evidence (`EvidenceItem`, `ResolvedEvidence`, `FileEvidenceReader`, `StaticEvidenceReader`):**
  every result review resolves artifacts/diffs/checks through an authorized
  reader, verifying SHA-256 digests, path containment, attempt key matching and
  input revision freshness (`base` vs `head`). A criterion that cites missing,
  stale, unresolvable, contradictory or failing-check evidence fails even if a
  model claims `passed: true`. The reviewer sees the list of unusable items. A
  failing check that no criterion cites does not reject the result by itself.
- **Reviewer independence & fail-closed errors:** rejects self-review
  (`reviewer.id == worker_id`), optionally requires a distinct model family
  (`require_distinct_family=True`), refuses reviewers without a prompt-only
  transport (HU-07; originally edit-capable reviewers on unisolated
  workspaces), and turns any provider error, timeout, empty response or malformed
  JSON into a rejected `ReviewVerdict` (`FindingStatus.REVIEWER_ERROR`).
- **Plan review & optional Town Hall council bridge (`review_plan()`, `review_result_with_council()`):**
  reviews plans or results in strict read-only mode, persists council sessions
  in `TownHallStore`, records disagreements in `ReviewVerdict.disagreements` and
  the workflow journal (`record_review_verdict()`), and requires at least one
  non-council usable evidence item per passed criterion so council consensus
  alone can never rubber-stamp missing task evidence.
- **Coordinator integration:** `EvidenceReviewerAdapter` plugs into
  `WorkflowCoordinator(..., reviewer=...)` and caches verdicts by `result_id`
  so journal retries never re-run the reviewer.

## HU-01 policy-aware execution bridge on Huo

Implemented in `Marcobm1/baton` ([PR #170](https://github.com/Marcobm1/baton/pull/170),
commit `2c0a98a`, documented in `baton/docs/orchestration-bridge.md`), pinning
`ai-townhall` to `6d162dd`.

- Reuses Huo's single `TaskStore`, single `Runner`, CH-07 thread link
  (`chat_thread_id`), hardened Docker sandbox (`sandbox_policy_docker_command`),
  and `folder_changes` observer via additive `tasks.policy_key` and durable
  `host_mandates`, `host_attempts`, `host_consumed_gates` and
  `host_managed_threads` tables in `baton.sqlite3`.
- Enforces DS-03 host checks 3–6 against the host's own mandate copy: atomic
  `AttemptKey` deduplication and persisted no-job refusals at enqueue; fence
  recheck at start (revoked/expired mandates cancel queued jobs before creating
  a worktree); hardened Docker sandbox (`--cap-drop=ALL`, `no-new-privileges`,
  `,readonly` mount when no writes are granted, `--network=none` default,
  allowlisted env, hardlink refusal, timeout and turn caps); and pre-commit /
  pre-completion write-scope verification (`git status --porcelain -z -uall`
  and `folder_changes`) with `HostOutcome.POLICY_VIOLATION` on out-of-scope
  writes/deletes or incomplete listings.
- Unconditionally disables auto-merge for policy-governed tasks, requires an
  explicit `OPEN_PR` grant to open a PR, fails closed if `policy_bridge` is
  detached, and blocks ad hoc CH-07 worker launches on managed threads with
  HTTP `409`. Verified with 18 hermetic tests in `baton/tests/test_workflow_bridge.py`
  and green CI across Linux and Windows (548 passed).

## HU-02 host runner adapter and result reconciliation

`townhall.workflow_host` defines the versioned boundary (`HOST_ADAPTER_VERSION = 1`)
connecting `WorkflowCoordinator` and `EvidenceReviewerAdapter` (AI-02) to any
external host runner — including Huo's `PolicyExecutionBridge` (HU-01) via
`HuoBridgeClient` — without adding any dependency on `baton` or breaking
standalone operation:

- **`HostObservation` & `HostEvidencePayload`:** strictly enforce protocol
  version `1`, forbid terminal settlements on `QUEUED`/`RUNNING` states
  (enqueue is never completion), verify `job_id`, `result_id` and `AttemptKey`
  consistency, validate git commit SHAs and 64-hex artifact SHA-256 digests,
  and translate host observations into DS-02 `EvidenceItem`s for `AI-02`
  reviewers.
- **`HostRunnerAdapter`:** keeps all authoritative workflow state in
  `WorkflowJournal` so fresh adapter instances after a crash/restart reconcile
  lost replies, host crashes, retries and `Stop` cancellations without
  duplicate dispatch, and re-fetch host evidence for independent review.
- **`WorkflowCoordinator` generalization:** accepts any `WorkflowHost`
  (`FakeHost` or `HostRunnerAdapter`), verifies bound `job_id` consistency,
  pauses an `ACTIVE` workflow fail-closed on `HostReconciliationError`, and
  refuses silent `CANCELLED` closure on conflicts during `STOPPING`.

## AI-03 read-only pilot with two model families

`HU-07` changed how colleagues read inputs and made the standalone CLI stop
before any model call. See [scoped colleague turns](#hu-07-scoped-colleague-turns-and-usage).

`townhall.workflow_pilot.run_readonly_pilot()` (CLI: `townhall workflow-pilot`)
drives the governance loop with two real colleagues from different model
families: a colleague recommends the initial lead, the owner confirms or
overrides it through an explicit callback (`--confirm-lead ask|recommended|<id>`),
the confirmed lead proposes a plan that must be strictly `read_artifact` and
inside the read grants before installation, the owner approves a read-only
mandate (`--approve-mandate ask|yes`), and the lead decides whether to offer a
handoff that the other colleague accepts or declines. The handoff is committed
by `WorkflowCoordinator` without any owner action. No task is dispatched; the
pilot ends with Stop, so the journal cannot run anything later. Each model call
records phase, participant, model, wall time, tokens (when the CLI reports
them), error kind and rationale; the report and exported trace are written as
`<id>.pilot.json` and `<id>.pilot.md`.

**Runs on 2026-12-01** (Claude Code `sonnet` at low effort vs Codex
`gpt-6-luna` at low effort; objective: cross-check `README.md`,
`docs/architecture.md` and `docs/orchestration-journal.md`; grants `README.md`,
`docs/`; evidence in [pilots/ai-03](pilots/ai-03/)):

| Run | Advisor → lead | Stopped at / outcome | Wall s | Finding |
|---|---|---|---|---|
| `143113` | claude → codex | `lead_plan` invalid output | 19.4 | Plan prompt did not state the `inputs` shape; Codex sent bare strings. |
| `143147` | claude → claude | `lead_plan` invalid output | 16.8 | Prompt did not say every task needs an output and a criterion. |
| `143211` | claude → claude | `lead_handoff_offer` invalid output | 23.2 | Prompt advertised TTL `30..86400` while the caller limit was 600. |
| `143243` | claude → codex | handoff `declined` by claude | 29.1 | Successor misread `checkpoint_sequence < sequence` as a stale offer. |
| `143325` | claude → claude | handoff **accepted**, codex at epoch 2 | 27.1 | Full loop in one direction. |
| `143358` | codex → codex | handoff **accepted**, claude at epoch 2 | 42.8 | Full loop in the other direction. |

All four failures stopped fail-closed with nothing installed or with the
workflow stopped, and each fix is covered by a regression test: the lead
prompts now state the exact resource/input/capability shapes, require an
output and criterion per task, bind the TTL range to `max_ttl_seconds`, and
explain that recording the offer advances the sequence while Town Hall itself
rejects stale epochs, plans or mandates.

**Time and cost.** 19 calls in total: Claude Code 12 calls (2 failed), 76.6 s;
Codex 7 calls (1 failed), 76.4 s. A full successful run took 27–43 s and four
model calls. Neither CLI reported a price per call. Claude Code reports output
tokens (about 150–1,800 per call) but only uncached input tokens (2), and the
Codex adapter reports no tokens at all, so token-based cost cannot yet be
budgeted from these adapters. Successful calls record the model's own duration;
failed calls record pilot-side wall time, which includes the disposable
worktree setup.

**Provider limits and risks observed in the December 1 runs.**

- *Read scope is not enforced inside a colleague's own turn.* Both CLIs ran in a
  disposable worktree with their read-only modes (no writes, and the worktree
  stayed clean), but the Codex advisor cited `STATUS.md`, which is outside the
  grants. The grants limit plan tasks, not what a model reads while advising.
  HU-04 should decide whether turns need a sparse worktree that contains only
  the granted paths.
- *Self-recommendation.* The advisor recommended itself in 3 of 6 runs (both
  directions) with plausible but self-serving reasons, such as "less likely to
  modify files". Owner confirmation stays necessary, and a neutral or second
  advisor is worth considering for AD-01.
- *Output language.* Codex wrote one plan rationale in Spanish (from its own
  user configuration), so rationale language is not controlled.
- *No quota signal.* In standalone mode provider readiness and quota are
  assumed and failures surface only as call errors; Huo's quota signals
  (AD-01) remain the source of truth.

## HU-07 scoped colleague turns and usage

The pilot accepts a trusted host's text snapshots through the Python API. For example,
pass `workspace={Artifact(repo, "README.md"): readme_text}` and a matching
`Capability(Operation.READ_ARTIFACT, repo, "README.md")`. During recommendation
and initial planning the host supplies the owner's read grants. An amendment or
handoff uses the grants in the current workflow view's active mandate. Before
looking up any snapshot value, Town Hall matches the resource kind, key and path
and applies the artifact path exclusions. Folder scopes include eligible
descendants. Granted entries go last in the prompt as whole JSON lines inside
one fenced block and get only the room left in the prompt budget. Text that does
not fit is cut and marked `"truncated": true`. Entries with no room left are
counted in a final `omitted_artifacts` line. Snapshot keys that are not
`Artifact` values, non-text values and unsafe grant scopes refuse the turn
before the call. Reviewers and their council receive host-resolved evidence and
workflow records directly in the prompt.

**What colleagues see (2026-12-30).** An amendment turn gets the current plan in the shape of its reply, the tasks
it must keep verbatim, the task IDs already used and the mandate's limits. Before, it was asked to keep tasks while
seeing only their IDs and states. Handoff turns get the objective and the plan too. The objective, plan, workflow
state and handoff offer go whole or the turn is refused before the call. Only the optional `context` is shortened,
inside its fence.

**Approvals rest on whole evidence (2026-12-30).** Evidence items share the room left in the prompt, so
a large file cannot push another out of sight. That is about 19,000 characters by default. A host raises it by
declaring `max_prompt_chars` on its adapter (2026-12-31), as long as its transport delivers that much. An item that
does not fit is marked `"truncated": true`. It can show that a criterion fails, but a pass that cites it is refused.
Items with no room at all are listed by ID in a final `omitted_evidence` line. When no item fits whole, the result is
rejected without calling a model. `FileEvidenceReader` marks a file longer than its `max_bytes` as truncated. Set
`ResolvedEvidence(truncated=True)` if your own reader cuts the content. Two items with the same ID are both unusable.
A plan is reviewed whole or not at all. The cost is that hosts must split long evidence or raise the limit.

**What a council can approve (2026-12-31).** Its evidence gets up to two fifths of the limit (about 8,000 characters
by default), because it travels next to the members' answers. A pass that cites an item the council did not see whole
is refused, even if the moderator saw it later. So is every pass when a member's answer is missing, the debate was cut
short or the moderator's report has no readable JSON, because an objection could be hidden there. The verdict is
`REVIEWER_ERROR`, and running the council again is the way forward.

The host resolves snapshot contents and their provenance before calling Town Hall.
Keys are logical artifact paths. Town Hall never opens them. Each model sees only
the bounded prompt and has no workspace handle. The built-in HTTP transport sends
messages without tools. Use an endpoint that does not independently grant access to
the host. A trusted test callback can declare this contract with
`CallableAdapter(fn, prompt_only=True)`. Setting the flag on a wrapper around a
local CLI would violate the contract. Raw directories and ordinary CLI transports
cannot enforce this boundary and are refused, including detached worktrees.

Pass `provider_signals(participant_id)` to `run_readonly_pilot`. It must return
current `ProviderSignals` with affirmative automation, readiness, isolation and
quota and the exact pilot quote `{"lead_turns": 1}`. Town Hall rechecks the
selected colleague before each call. There are at most four calls, each with a
finite timeout. A launched call consumes one turn even when the response is
invalid. A refusal before launch consumes none. The standalone CLI lacks a host
signal source and stops before calling its first model.

Pilot report version 2 records input and output tokens independently. Missing or
invalid counters appear as JSON `null` and Markdown `unknown`. An explicit zero
stays zero. A provider total is unknown for any counter missing on even one of
its calls. The per-call entries retain the measurements that are available.
Claude's input counter measures uncached input tokens. Price and quota percentage
cannot be inferred from these counts. On upgrade, SQLite preserves positive
legacy counters and treats ambiguous legacy zeros as unknown. Archived version 1
pilot files retain their original values.

The loopback HTTP regression runs all four phases and inspects every request.
Separate fixtures cover missing signals, a quota change between phases, an
unsupported reservation unit, mixed telemetry and reopening a legacy database.
Huo worker containment and budget integration are tracked under HU-08.

## RL-01 standalone execution backend

`StandaloneRunnerClient` implements the versioned host protocol used by
`HostRunnerAdapter`. It ships with the standard-library package and runs one
registered worker, `standalone-copy`. The worker copies bytes from one declared
input to one declared artifact output in the same logical work folder. For
example, a workflow can copy `inputs/brief.txt` to `review/brief.txt` and give
the reviewer an immutable SHA-256 reference to those bytes.

The trusted application registers an objective in `WorkflowJournal`, then
registers each work folder with `register_folder(resource, files, data_class=...)`.
The `files` mapping contains relative names and bytes explicitly supplied by
the application, with a limit of 1 MiB per artifact. Each registration freezes
its input snapshot. `read_snapshot(Artifact(...))` lets the application preview
an exact registered input before approval. Workflow dispatch requires a
confirmed lead and the journal's exact owner approval for the active mandate.
The host can be wired as follows.

```python
from townhall.workflow_coordinator import WorkflowCoordinator
from townhall.workflow_host import HostRunnerAdapter
from townhall.workflow_standalone import StandaloneRunnerClient

client = StandaloneRunnerClient(journal, objective_id)
client.register_folder(briefs, {"inputs/brief.txt": b"Weekly brief\n"}, data_class="public")
host = HostRunnerAdapter(journal, client, client.worker_id, require_evidence_on_success=True)
coordinator = WorkflowCoordinator(host, reviewer=reviewer)
```

In the plan, declare one input and one artifact output per copy. The mandate
must grant `read_artifact` on the input and `write_artifact` on the output,
and list `client.worker_id` as a worker for the folder's data class. Give the
mandate a `local_operations` allowance and a turn limit. One copy uses one
unit and the adapter reserves one per permitted turn. A direct, accepted
prerequisite producing the requested input name supplies its bytes. Otherwise
the runner uses the registered snapshot. An optional artifact snapshot pins
the bytes by SHA-256.

Use the coordinator's owner confirmation and mandate approval methods before
`advance()`. The embedding application authenticates the owner and selects
the reviewer. For a manually supplied plan, the application can use the
local profile as the lead identity when it records the recommendation and
confirmation. The built-in profile only executes the structured copy.
`client.evidence_for` can supply text evidence to
`EvidenceReviewerAdapter`. For binary artifacts or byte-for-byte review, use
`client.read_result_artifact(attempt_key, artifact)` and choose an export
destination. Each attempt owns its own result, even if several attempts use
the same output name.

SQLite serializes the reservation check, policy check, copy, and result
publication with Stop and revocation. A single transaction commits the output
and terminal result together. Reopening the journal or delivering the same
attempt twice returns the same observation. Stale or unsupported requests
produce a durable refusal, and ungranted tasks pause before dispatch. The
worker treats instruction prose as data and has no process, filesystem,
network, environment or credential interface. Logical artifact names never
become OS paths. Repository mutation, deletion, named checks and external
side effects require a different backend with enforceable isolation.

The journal is private application storage and contains the artifact bytes.
Keep credentials out of registered content and grant journal access only to
trusted code. This boundary confines the built-in copy operation in process.
Running arbitrary Python or a provider CLI would require a separate sandbox.
The Python integration above leaves installation, demo/export UX and release
security review for RL-02.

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

`pytest -q tests/test_workflow_policy.py` ports the DS-03 cases to the
coordinator and fake host. It checks mixed-resource work, denied expansion,
path boundaries, provider signals, exact owner decisions, revocation,
deadline and turn caps, task and revision limits, and cost settlement on
retry. These tests use synthetic records and temporary SQLite files.

`pytest -q tests/test_workflow_governance.py` verifies initial lead
recommendation and owner confirmation, agreed handoffs across in-flight jobs and
restarts, competing offers and concurrent handoff-versus-amendment races,
disagreement/expiry/unavailability pauses, owner overrides, stale unsent
reservation fencing and bounded in-mandate replanning rejections.

`pytest -q tests/test_workflow_demo.py` verifies deterministic repo and
non-repo demo runs, exported JSON/Markdown traces via CLI, replay equivalence,
and coexistence with `TownHallStore` deliberation sessions in the same SQLite
file without modifying any existing deliberation tests.

`pytest -q tests/test_workflow_lead.py` verifies structured recommendations,
plans, amendments and handoff proposals/reviews with recorded journal
rationales, fail-closed rejection of invalid JSON/DAG/spoofed outputs,
unavailable providers, unisolated edit-capable workspace refusal, untrusted
data fencing and end-to-end `ClaudeCLIAdapter` invocation in a disposable
git worktree with sanitized environment variables.

`pytest -q tests/test_workflow_review.py` verifies file/static evidence
resolution, anti-false-success rejection (missing/stale/digest-mismatch/escaped/wrong-attempt/uncited),
reviewer failure fail-closed verdicts, actor and model-family independence,
plan review disagreements and the Town Hall council bridge with persisted
sessions and anti-rubber-stamp checks.

`pytest -q tests/test_workflow_host.py` verifies versioned host observations,
enqueue-is-never-completion, repo commit/artifact/check and work-folder
reconciliation into `EvidenceReviewerAdapter`, fail-closed pausing on lost or
conflicting job/result IDs, restart recovery without duplicate submission,
`Stop` cancellation and unseen-key fencing, duck-typed `HuoBridgeClient`
compatibility without importing `baton`, and untouched standalone demo and
deliberation execution.

`pytest -q tests/test_workflow_pilot.py` verifies the pilot offline with
scripted colleagues: agreed handoff with no owner callback, declined and
retained handoffs, owner override, refusal of non-read or out-of-scope plans
before installation, owner refusals, provider failure and invalid output
fail-closed, the two-family and read-grant requirements, report export and
journal replay, the CLI refusal and the lead prompt regressions found in the
real runs.

`pytest -q tests/test_workflow_standalone.py` verifies real byte copies and
SHA-256 evidence in a non-repository workflow, isolation from similarly named
disk files and sibling attempts, no subprocess, immutable snapshots, scoped
paths, prerequisite access, mandate and gate refusal, expiry, revocation,
Stop, duplicate delivery, timeout and journal restart.
