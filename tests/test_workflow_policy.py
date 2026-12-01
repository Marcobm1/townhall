from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

import pytest

from townhall.workflow import (
    Artifact,
    AttemptKey,
    BudgetBalance,
    BudgetLimits,
    Capability,
    Criterion,
    CriterionOutputs,
    Mandate,
    Objective,
    Operation,
    Output,
    Plan,
    ProviderEligibility,
    Resource,
    ResourceKind,
    Task,
    TaskCriterion,
    TaskOutput,
    TaskState,
    WorkflowState,
    new_id,
)
from townhall.workflow_coordinator import WorkflowCoordinator
from townhall.workflow_fake import FakeHost, FakeProvider
from townhall.workflow_policy import GateDecision, request_digest
from townhall.workflow_store import EventKind, HostOutcome, WorkflowJournal

OWNER = "owner"
OBJECTIVE = "workflow"
REPO = Resource(ResourceKind.REPOSITORY, "demo")
BRIEFS = Resource(ResourceKind.WORK_FOLDER, "briefs")
FINANCE = Resource(ResourceKind.WORK_FOLDER, "finance")
READ = Capability(Operation.READ_ARTIFACT, BRIEFS, "counts.csv")
SUMMARY = Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md")
SOURCE = Capability(Operation.WRITE_ARTIFACT, REPO, "src/")
CHECK = Capability(Operation.RUN_CHECK, REPO, "unit-tests")
CI = Capability(Operation.WRITE_ARTIFACT, REPO, ".github/workflows/test.yml")
PUBLIC_WORKER = ProviderEligibility("worker", FakeHost.worker_id, ("public",))


class Clock:
    now = datetime(2026, 12, 1, tzinfo=UTC)

    def __call__(self):
        return self.now


def task(task_id, *caps, depends_on=(), inputs=(), output=None):
    return Task(OBJECTIVE, task_id, f"Prepare {task_id}.", (Output("draft", output),),
                (TaskCriterion("accuracy", "Verify the draft.", "draft"),), depends_on, inputs, caps)


def key(task_id, number=1):
    return AttemptKey(OBJECTIVE, task_id, number)


def append(journal, kind, value, *, actor=OWNER):
    view = journal.load(OBJECTIVE)
    return journal.append(OBJECTIVE, kind, value if isinstance(value, dict) else asdict(value),
                          event_id=new_id(), actor_id=actor, expected_sequence=view.sequence if view else 0)


def decision(record, clock, decision_id="gate", *, revision=1):
    return GateDecision(decision_id, OWNER, OBJECTIVE, revision, request_digest(record),
                        (clock() + timedelta(seconds=30)).isoformat())


def setup_workflow(tmp_path, tasks, *, grants=(), provider=None, host_type=FakeHost,
                   eligible=(PUBLIC_WORKER,),
                   limits=None, gates=(), expiry=300):
    clock = Clock()
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=clock)
    host = host_type(journal, provider=provider)
    coordinator = WorkflowCoordinator(host)
    objective = Objective(OBJECTIVE, OWNER, "Verify simulated work.", (Criterion("coverage", "Check drafts."),),
                          (REPO, BRIEFS, FINANCE))
    plan = Plan(OBJECTIVE, 1, "fake-lead", 1, tasks, (
        CriterionOutputs("coverage", tuple(TaskOutput(item.task_id, "draft") for item in tasks)),
    ))
    mandate = Mandate(OBJECTIVE, "mandate", 1, 1, OWNER, "mandate-gate", (clock() + timedelta(seconds=expiry)).isoformat(),
                      limits or BudgetLimits(len(tasks), 2, 2, 2, 2, 10, {"fake_units": 0}),
                      grants, eligible, mandatory_gates=gates)
    append(journal, EventKind.OBJECTIVE_REGISTERED, objective)
    append(journal, EventKind.PLAN_INSTALLED, plan)
    coordinator.approve_mandate(mandate, decision(mandate, clock, mandate.decision_id), owner_id=OWNER)
    append(journal, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.ACTIVE})
    return coordinator, clock


def test_approved_repository_and_folder_work_runs_without_extra_approval(tmp_path):
    tasks = (
        task("summary", inputs=(Artifact(BRIEFS, "counts.csv"),), output=Artifact(BRIEFS, "summary.md")),
        task("rounding", replace(SOURCE, scope="src/rounding.py"), CHECK),
    )
    coordinator, _ = setup_workflow(tmp_path, tasks, grants=(READ, SUMMARY, SOURCE, CHECK))
    view = coordinator.advance(OBJECTIVE)
    assert set(view.task_states.values()) == {TaskState.IN_FLIGHT}
    assert view.pending_gate is None
    for attempt in view.attempts:
        coordinator.host.finish(attempt)
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.COMPLETED


@pytest.mark.parametrize("capability", [
    replace(SOURCE, scope="tests/test_rounding.py"),
    replace(SUMMARY, resource=FINANCE),
    replace(READ, operation=Operation.DELETE_ARTIFACT),
    Capability(Operation.NETWORK_FETCH, BRIEFS, "example.org"),
    replace(SOURCE, scope="src/../.github/workflows/ci.yml"),
    replace(SOURCE, scope="src/.env"),
    replace(SOURCE, scope="src/.GIT/config"),
    replace(SOURCE, scope="src/keys/secret.PEM"),
    replace(SOURCE, scope="src/.claude/config.json"),
    replace(SOURCE, scope="src/.config/opencode/settings.json"),
    replace(SOURCE, scope="src/NUL.txt"),
    replace(SOURCE, scope="src/dir//file"),
    replace(SOURCE, scope=r"src\file"),
    replace(SOURCE, scope="C:/src/file"),
    replace(SOURCE, scope="/src/file"),
    replace(SOURCE, scope="srcx/file"),
])
def test_unauthorized_capability_pauses_entire_plan(tmp_path, capability):
    tasks = (task("allowed", SUMMARY), task("expansion", capability))
    coordinator, _ = setup_workflow(tmp_path, tasks, grants=(SUMMARY, SOURCE, READ, CHECK))
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    assert not view.attempts
    assert coordinator.host.lookup(key("allowed")) is None


def test_missing_artifact_grant_blocks_an_implicit_read(tmp_path):
    coordinator, _ = setup_workflow(tmp_path, (task("summary", inputs=(Artifact(BRIEFS, "counts.csv"),)),))
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.PAUSED


@pytest.mark.parametrize(("provider", "reason"), [
    (FakeProvider(automation=False), "automation"),
    (FakeProvider(ready=None), "readiness"),
    (FakeProvider(isolated=None), "isolation"),
    (FakeProvider(quota_available=None), "quota"),
    (FakeProvider(cost_per_turn=None), "cost signal"),
    (FakeProvider(cost_per_turn={"fake_units": True}), "cost signal"),
    (FakeProvider(cost_per_turn={"gpu_minutes": 1}), "no declared limit"),
])
def test_unknown_or_denied_provider_signals_pause_before_reserving(tmp_path, provider, reason):
    coordinator, _ = setup_workflow(tmp_path, (task("draft"),), provider=provider)
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    assert not view.attempts
    assert reason in coordinator.journal.events(OBJECTIVE)[-1].reason


@pytest.mark.parametrize("eligible", [(), (ProviderEligibility("worker", FakeHost.worker_id, ("internal",)),)])
def test_worker_must_have_the_role_and_data_class(tmp_path, eligible):
    coordinator, _ = setup_workflow(tmp_path, (task("draft", SUMMARY),), grants=(SUMMARY,), eligible=eligible)
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.PAUSED
    assert coordinator.host.lookup(key("draft")) is None


def test_scope_expansion_requires_exact_authenticated_single_use_decision(tmp_path):
    coordinator, clock = setup_workflow(tmp_path, (task("draft", SUMMARY),))
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    proposed = replace(view.mandate, revision=2, grants=(SUMMARY,), decision_id="expand")
    approval = decision(proposed, clock, proposed.decision_id)
    with pytest.raises(ValueError, match="exact owner gate decision"):
        append(coordinator.journal, EventKind.MANDATE_INSTALLED, proposed)
    with pytest.raises(ValueError, match="authenticated workflow owner"):
        coordinator.approve_mandate(proposed, approval, owner_id="chat-done-button")
    with pytest.raises(ValueError, match="exact request"):
        coordinator.approve_mandate(replace(proposed, grants=(SUMMARY, SOURCE)), approval, owner_id=OWNER)
    coordinator.approve_mandate(proposed, approval, owner_id=OWNER)
    coordinator = WorkflowCoordinator(FakeHost(WorkflowJournal(coordinator.journal.db_path, clock=clock)))
    another = replace(proposed, revision=3, grants=(SUMMARY, SOURCE))
    with pytest.raises(ValueError, match="already used"):
        coordinator.approve_mandate(another, decision(another, clock, proposed.decision_id, revision=2), owner_id=OWNER)
    assert coordinator.advance(OBJECTIVE).task_states["draft"] == TaskState.IN_FLIGHT


@pytest.mark.parametrize("ci", [False, True])
def test_attempt_gate_is_bound_to_attempt_and_requires_fresh_approval_on_retry(tmp_path, ci):
    draft = task("draft", CI) if ci else task("draft")
    coordinator, clock = setup_workflow(tmp_path, (draft,), grants=(CI,) if ci else (),
                                        gates=() if ci else ("owner-review",))
    waiting = coordinator.advance(OBJECTIVE)
    request = waiting.pending_gate
    assert waiting.state == WorkflowState.PAUSED and request.key == key("draft")
    assert not waiting.attempts
    with pytest.raises(ValueError, match="exact owner decision"):
        coordinator.request_resume(OBJECTIVE, owner_id=OWNER)
    wrong = decision(replace(request, reservation={"fake_units": 1}), clock)
    expired = replace(decision(request, clock), expires_at=clock().isoformat())
    for invalid in (wrong, expired):
        with pytest.raises(ValueError, match="exact request"):
            coordinator.approve_attempt(invalid, owner_id=OWNER)
    approval = decision(request, clock)
    coordinator.approve_attempt(approval, owner_id=OWNER)
    assert coordinator.advance(OBJECTIVE).task_states["draft"] == TaskState.IN_FLIGHT
    coordinator.host.finish(request.key, HostOutcome.FAILED)
    waiting = coordinator.advance(OBJECTIVE)
    assert waiting.pending_gate.key == key("draft", 2)
    with pytest.raises(ValueError, match="already used"):
        coordinator.approve_attempt(decision(waiting.pending_gate, clock), owner_id=OWNER)
    assert coordinator.host.lookup(key("draft", 2)) is None
    coordinator.approve_attempt(decision(waiting.pending_gate, clock, "retry-gate"), owner_id=OWNER)
    coordinator.advance(OBJECTIVE)
    coordinator.host.finish(key("draft", 2))
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.COMPLETED


def test_approved_attempt_keeps_priority_over_a_newly_ready_retry(tmp_path):
    coordinator, clock = setup_workflow(tmp_path, (task("first"), task("second")), gates=("owner-review",))
    waiting = coordinator.advance(OBJECTIVE)
    coordinator.approve_attempt(decision(waiting.pending_gate, clock, "first-gate"), owner_id=OWNER)
    waiting = coordinator.advance(OBJECTIVE)
    assert waiting.pending_gate.key == key("second")
    coordinator.host.finish(key("first"), HostOutcome.FAILED)
    coordinator.approve_attempt(decision(waiting.pending_gate, clock, "second-gate"), owner_id=OWNER)
    view = coordinator.advance(OBJECTIVE)
    assert view.attempts[key("second")].job_id
    assert view.pending_gate.key == key("first", 2)


@pytest.mark.parametrize("expired_before_reservation", [True, False])
def test_expiry_at_reservation_or_start_blocks_work(tmp_path, expired_before_reservation):
    class ExpiringHost(FakeHost):
        def submit(self, request):
            self.journal.clock.now += timedelta(seconds=1)
            return super().submit(request)

    coordinator, clock = setup_workflow(tmp_path, (task("draft"),), host_type=ExpiringHost, expiry=1)
    if expired_before_reservation:
        clock.now += timedelta(seconds=1)
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    if expired_before_reservation:
        assert not view.attempts
    else:
        assert view.attempts[key("draft")].settlement.outcome == HostOutcome.REFUSED
        assert view.attempts[key("draft")].job_id is None
    assert "expired" in coordinator.journal.events(OBJECTIVE)[-1].reason


def test_revocation_fences_delayed_duplicates_across_restart(tmp_path):
    class RevokingHost(FakeHost):
        def submit(self, request):
            coordinator.revoke_mandate(OBJECTIVE, request.mandate_revision, owner_id=OWNER)
            return super().submit(request)

    coordinator, clock = setup_workflow(tmp_path, (task("draft"),), host_type=RevokingHost)
    view = coordinator.advance(OBJECTIVE)
    attempt = view.attempts[key("draft")]
    assert view.mandate_revoked and view.state == WorkflowState.PAUSED
    assert attempt.settlement.outcome == HostOutcome.REFUSED and attempt.job_id is None
    reopened = FakeHost(WorkflowJournal(coordinator.journal.db_path, clock=clock))
    assert reopened.submit(attempt.request) is False
    assert reopened.lookup(key("draft")) == attempt.settlement


def test_revocation_cancels_running_jobs(tmp_path):
    coordinator, _ = setup_workflow(tmp_path, (task("running"), task("later", depends_on=("running",))))
    coordinator.advance(OBJECTIVE)
    coordinator.revoke_mandate(OBJECTIVE, 1, owner_id=OWNER)
    assert not coordinator.host.take_turn(key("running"))
    view = coordinator.advance(OBJECTIVE)
    assert view.attempts[key("running")].settlement.outcome == HostOutcome.CANCELLED
    assert coordinator.host.lookup(key("later")) is None


@pytest.mark.parametrize("time_limit", [False, True])
def test_fake_job_turn_and_time_limits_survive_restart(tmp_path, time_limit):
    coordinator, clock = setup_workflow(tmp_path, (task("draft"),))
    coordinator.advance(OBJECTIVE)
    assert coordinator.host.take_turn(key("draft"))
    host = FakeHost(WorkflowJournal(coordinator.journal.db_path, clock=clock))
    if time_limit:
        clock.now += timedelta(seconds=10)
        observation = host.lookup(key("draft"))
    else:
        assert host.take_turn(key("draft"))
        assert not host.take_turn(key("draft"))
        observation = host.lookup(key("draft"))
    assert observation.outcome == HostOutcome.FAILED
    assert ("time limit" if time_limit else "turn limit") in observation.reason
    view = WorkflowCoordinator(host).advance(OBJECTIVE)
    assert view.attempts[key("draft")].settlement == observation
    assert view.attempts[key("draft", 2)].job_id


def test_late_success_cannot_override_a_timed_out_attempt(tmp_path):
    coordinator, clock = setup_workflow(tmp_path, (task("draft"),))
    coordinator.advance(OBJECTIVE)
    clock.now += timedelta(seconds=10)
    coordinator.host.finish(key("draft"))
    timed_out = coordinator.host.lookup(key("draft"))
    assert timed_out.outcome == HostOutcome.FAILED
    coordinator.host.finish(key("draft"))
    assert coordinator.host.lookup(key("draft")) == timed_out


def test_provider_readiness_is_rechecked_before_start(tmp_path):
    class UnavailableHost(FakeHost):
        def submit(self, request):
            self.provider = replace(self.provider, ready=None)
            return super().submit(request)

    coordinator, _ = setup_workflow(tmp_path, (task("draft"),), host_type=UnavailableHost)
    view = coordinator.advance(OBJECTIVE)
    attempt = view.attempts[key("draft")]
    assert view.state == WorkflowState.PAUSED
    assert attempt.settlement.outcome == HostOutcome.REFUSED
    assert "readiness" in attempt.settlement.reason
    assert attempt.job_id is None


def test_gate_expiry_between_reservation_and_start_fences_the_request(tmp_path):
    class ExpiringGateHost(FakeHost):
        def submit(self, request):
            self.journal.clock.now += timedelta(seconds=30)
            return super().submit(request)

    coordinator, clock = setup_workflow(tmp_path, (task("draft"),), host_type=ExpiringGateHost,
                                        gates=("owner-review",))
    request = coordinator.advance(OBJECTIVE).pending_gate
    coordinator.approve_attempt(decision(request, clock), owner_id=OWNER)
    view = coordinator.advance(OBJECTIVE)
    attempt = view.attempts[request.key]
    assert view.state == WorkflowState.PAUSED
    assert attempt.settlement.outcome == HostOutcome.REFUSED
    assert "decision missing or expired" in attempt.settlement.reason
    assert attempt.job_id is None


@pytest.mark.parametrize(("max_tasks", "max_revisions", "reason"), [(1, 2, "Task limit"), (2, 1, "Plan revision")])
def test_replacing_pending_work_cannot_reset_task_or_revision_caps(tmp_path, max_tasks, max_revisions, reason):
    limits = BudgetLimits(max_tasks, max_revisions, 2, 2, 2, 10, {"fake_units": 0})
    coordinator, _ = setup_workflow(tmp_path, (task("first"),), limits=limits)
    view = coordinator.journal.load(OBJECTIVE)
    targets = (CriterionOutputs("coverage", (TaskOutput("replacement", "draft"),)),)
    amendment = replace(view.plan, revision=2, parent_revision=1, tasks=(task("replacement"),), completion=targets)
    append(coordinator.journal, EventKind.PLAN_INSTALLED, amendment)
    append(coordinator.journal, EventKind.MANDATE_INSTALLED,
           replace(view.mandate, revision=2, plan_revision=2, decision_id="revision"))
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED and not view.attempts
    assert reason in coordinator.journal.events(OBJECTIVE)[-1].reason


def test_retry_charges_actual_then_unknown_usage_and_closes_at_attempt_limit(tmp_path):
    limits = BudgetLimits(2, 1, 2, 1, 2, 10, {"fake_units": 7})
    provider = FakeProvider(cost_per_turn={"fake_units": 2})
    tasks = (task("draft"), task("publish", depends_on=("draft",)))
    coordinator, clock = setup_workflow(tmp_path, tasks, limits=limits, provider=provider)
    view = coordinator.advance(OBJECTIVE)
    assert view.budgets["fake_units"] == BudgetBalance(reserved=4)
    coordinator.host.finish(key("draft"), HostOutcome.FAILED, usage={"fake_units": 3})
    coordinator = WorkflowCoordinator(FakeHost(WorkflowJournal(coordinator.journal.db_path, clock=clock),
                                               provider=provider))
    view = coordinator.advance(OBJECTIVE)
    assert view.budgets["fake_units"] == BudgetBalance(spent=3, reserved=4)
    coordinator.host.finish(key("draft", 2), HostOutcome.FAILED)
    view = coordinator.advance(OBJECTIVE)
    assert view.budgets["fake_units"] == BudgetBalance(spent=7)
    assert view.state == WorkflowState.FAILED
    assert view.task_states == {"draft": TaskState.FAILED, "publish": TaskState.BLOCKED}
    assert set(view.attempts) == {key("draft"), key("draft", 2)}
    assert coordinator.advance(OBJECTIVE) == view


def test_cost_cap_waits_for_reservation_then_pauses_when_retry_cannot_fit(tmp_path):
    limits = BudgetLimits(2, 1, 2, 2, 2, 10, {"fake_units": 5})
    provider = FakeProvider(cost_per_turn={"fake_units": 2})
    coordinator, _ = setup_workflow(tmp_path, (task("draft"), task("other")), limits=limits, provider=provider)
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.ACTIVE and set(view.attempts) == {key("draft")}
    coordinator.host.finish(key("draft"), HostOutcome.FAILED)
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    assert view.budgets["fake_units"] == BudgetBalance(spent=4)
    assert "Cost limit" in coordinator.journal.events(OBJECTIVE)[-1].reason
    assert set(view.attempts) == {key("draft")}


def test_cost_overrun_records_actual_cost_and_pauses_without_accepting_result(tmp_path):
    limits = BudgetLimits(2, 1, 2, 1, 2, 10, {"fake_units": 20})
    provider = FakeProvider(cost_per_turn={"fake_units": 2})
    coordinator, _ = setup_workflow(tmp_path, (task("draft"), task("other")), limits=limits, provider=provider)
    coordinator.advance(OBJECTIVE)
    coordinator.host.finish(key("draft"), usage={"fake_units": 6})
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    assert view.attempts[key("draft")].settlement.outcome == HostOutcome.POLICY_VIOLATION
    assert view.budgets["fake_units"] == BudgetBalance(spent=6)
    assert coordinator.host.lookup(key("other")) is None


def test_overlapping_write_scopes_do_not_run_concurrently(tmp_path):
    coordinator, _ = setup_workflow(tmp_path, (task("dir", SOURCE), task("file", replace(SOURCE, scope="src/item"))),
                                    grants=(SOURCE,))
    assert set(coordinator.advance(OBJECTIVE).attempts) == {key("dir")}
    coordinator.host.finish(key("dir"))
    assert coordinator.advance(OBJECTIVE).task_states["file"] == TaskState.IN_FLIGHT
