import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from textwrap import dedent
from threading import Barrier

import pytest

from townhall.workflow import (
    AttemptKey,
    BudgetLimits,
    Criterion,
    CriterionOutputs,
    Mandate,
    Objective,
    Output,
    Plan,
    ProviderEligibility,
    Task,
    TaskCriterion,
    TaskOutput,
    TaskState,
    WorkflowState,
    new_id,
)
from townhall.workflow_coordinator import WorkflowCoordinator
from townhall.workflow_fake import FakeHost, FakeReviewer
from townhall.workflow_store import AttemptSettlement, EventKind, HostOutcome, WorkflowJournal, replay

OBJECTIVE = "brief"


def key(task_id):
    return AttemptKey(OBJECTIVE, task_id, 1)


def start(tmp_path, graph, *, required, concurrency=2, state=WorkflowState.ACTIVE):
    journal = WorkflowJournal(tmp_path / "workflows.sqlite3")
    objective = Objective(OBJECTIVE, "owner", "Prepare a weekly brief.", (Criterion("coverage", "Check outputs."),))
    tasks = tuple(
        Task(OBJECTIVE, task_id, f"Prepare {task_id}.", (Output("draft"),),
             (TaskCriterion("accuracy", "Verify the draft.", "draft"),), depends_on=parents)
        for task_id, parents in graph.items()
    )
    targets = tuple(TaskOutput(task_id, "draft") for task_id in required)
    plan = Plan(OBJECTIVE, 1, "fake-lead", 1, tasks, (CriterionOutputs("coverage", targets),))
    mandate = Mandate(OBJECTIVE, "mandate", 1, 1, "owner", "approval", "2030-01-01T00:00:00Z",
                      BudgetLimits(len(tasks), 1, 1, concurrency, 1, 60, {"fake_units": 0}),
                      eligible_providers=(ProviderEligibility("worker", FakeHost.worker_id),))
    for sequence, (kind, payload) in enumerate((
        (EventKind.OBJECTIVE_REGISTERED, asdict(objective)),
        (EventKind.PLAN_INSTALLED, asdict(plan)),
        (EventKind.MANDATE_INSTALLED, asdict(mandate)),
        (EventKind.WORKFLOW_STATE_CHANGED, {"state": state}),
    )):
        journal.append(OBJECTIVE, kind, payload, event_id=new_id(), actor_id="owner", expected_sequence=sequence)
    return journal


def test_ready_tasks_share_capacity_and_release_a_join(tmp_path):
    journal = start(tmp_path, {"join": ("left", "right"), "left": (), "right": (), "spare": ()},
                    required=("join",), concurrency=2)
    host = FakeHost(journal)
    coordinator = WorkflowCoordinator(host)
    view = coordinator.advance(OBJECTIVE)
    assert view.task_states == {
        "join": TaskState.PENDING, "left": TaskState.IN_FLIGHT, "right": TaskState.IN_FLIGHT,
        "spare": TaskState.READY,
    }
    assert set(view.attempts) == {key("left"), key("right")}
    assert host.lookup(key("spare")) is None

    host.finish(key("left"))
    view = coordinator.advance(OBJECTIVE)
    assert view.task_states["left"] == TaskState.ACCEPTED
    assert view.task_states["join"] == TaskState.PENDING
    assert view.task_states["spare"] == TaskState.IN_FLIGHT

    host.finish(key("right"))
    view = coordinator.advance(OBJECTIVE)
    assert view.task_states["join"] == TaskState.IN_FLIGHT
    host.finish(key("join"))
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.ACTIVE  # Spare is still outstanding.
    host.finish(key("spare"), HostOutcome.FAILED)
    view = coordinator.advance(OBJECTIVE)
    assert view.task_states["spare"] == TaskState.FAILED
    assert view.state == WorkflowState.COMPLETED
    assert view == replay(journal.events(OBJECTIVE)) == coordinator.advance(OBJECTIVE)


@pytest.mark.parametrize("reject_in_review", [False, True])
def test_failure_blocks_descendants_and_keeps_independent_branch_running(tmp_path, reject_in_review):
    graph = {"grandchild": ("child",), "child": ("broken",), "broken": (), "independent": ()}
    journal = start(tmp_path, graph, required=("grandchild", "independent"), concurrency=1)
    host = FakeHost(journal)
    reviewer = FakeReviewer(frozenset({"broken"})) if reject_in_review else FakeReviewer()
    coordinator = WorkflowCoordinator(host, reviewer)
    coordinator.advance(OBJECTIVE)
    host.finish(key("broken"), HostOutcome.SUCCEEDED if reject_in_review else HostOutcome.FAILED)

    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.ACTIVE
    assert view.task_states == {
        "grandchild": TaskState.BLOCKED, "child": TaskState.BLOCKED, "broken": TaskState.FAILED,
        "independent": TaskState.IN_FLIGHT,
    }
    assert set(view.attempts) == {key("broken"), key("independent")}
    if reject_in_review:
        [verdict] = [event for event in journal.events(OBJECTIVE) if event.reason == "Rejected by reviewer."]
        assert verdict.payload == {"task_id": "broken", "state": TaskState.UNSUCCESSFUL}
        assert verdict.cause_id == view.attempts[key("broken")].settlement.result_id
    host.finish(key("independent"))
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.FAILED
    assert journal.events(OBJECTIVE)[-1].reason == "Unmet objective criteria: coverage"


@pytest.mark.parametrize("crash_point", ["before_delivery", "after_delivery", "after_finish"])
def test_process_restart_reconciles_one_dispatch(tmp_path, crash_point):
    journal = start(tmp_path, {"draft": ()}, required=("draft",))
    crash_program = dedent("""
        import os
        import sys

        from townhall.workflow_coordinator import WorkflowCoordinator
        from townhall.workflow_fake import FakeHost
        from townhall.workflow_store import WorkflowJournal

        class CrashHost(FakeHost):
            def submit(self, request):
                if sys.argv[2] != "before_delivery":
                    super().submit(request)
                if sys.argv[2] == "after_finish":
                    self.finish(request.key)
                os._exit(51)

        WorkflowCoordinator(CrashHost(WorkflowJournal(sys.argv[1]))).advance("brief")
    """)
    child = subprocess.run([sys.executable, "-c", crash_program, str(journal.db_path), crash_point],
                           capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    assert child.returncode == 51, child.stderr

    class CountingHost(FakeHost):
        submissions = 0

        def submit(self, request):
            self.submissions += 1
            return super().submit(request)

    restarted = WorkflowJournal(journal.db_path)
    host = CountingHost(restarted)
    coordinator = WorkflowCoordinator(host)
    (attempt_key,) = restarted.load(OBJECTIVE).attempts
    assert restarted.load(OBJECTIVE).task_states["draft"] == TaskState.DISPATCHING
    prior = host.lookup(attempt_key)
    view = coordinator.advance(OBJECTIVE)
    assert host.submissions == (1 if crash_point == "before_delivery" else 0)
    if crash_point == "after_finish":
        assert view.attempts[attempt_key].settlement == prior
    else:
        assert view.task_states["draft"] == TaskState.IN_FLIGHT
        if crash_point == "after_delivery":
            assert view.attempts[attempt_key].job_id == prior
        host.finish(attempt_key)

    terminal = WorkflowCoordinator(FakeHost(WorkflowJournal(restarted.db_path))).advance(OBJECTIVE)
    events = restarted.events(OBJECTIVE)
    assert terminal.state == WorkflowState.COMPLETED
    assert terminal == replay(events) == coordinator.advance(OBJECTIVE)
    assert [event.kind for event in events].count(EventKind.ATTEMPT_RESERVED) == 1
    assert [event.kind for event in events].count(EventKind.ATTEMPT_SETTLED) == 1


def test_concurrent_coordinators_share_one_slot(tmp_path):
    journal = start(tmp_path, {"first": (), "second": ()}, required=("second",), concurrency=1)
    initial_sequence = journal.load(OBJECTIVE).sequence
    same_snapshot = Barrier(2, timeout=10)

    class RacingCoordinator(WorkflowCoordinator):
        def _load(self, objective_id):
            view = super()._load(objective_id)
            if view.sequence == initial_sequence:
                same_snapshot.wait()
            return view

    host = FakeHost(journal)
    with ThreadPoolExecutor(max_workers=2) as pool:
        coordinators = [RacingCoordinator(host), RacingCoordinator(host)]
        list(pool.map(lambda coordinator: coordinator.advance(OBJECTIVE), coordinators))

    view = journal.load(OBJECTIVE)
    assert view.task_states == {"first": TaskState.IN_FLIGHT, "second": TaskState.READY}
    assert set(view.attempts) == {key("first")}
    assert host.lookup(key("first")) == view.attempts[key("first")].job_id
    assert host.lookup(key("second")) is None
    assert sum(event.kind == EventKind.ATTEMPT_RESERVED for event in journal.events(OBJECTIVE)) == 1


def test_stale_unsent_reservation_is_refused_and_releases_capacity(tmp_path):
    journal = start(tmp_path, {"stale": (), "independent": ()}, required=("stale", "independent"), concurrency=1)

    class RevisedMandateHost(FakeHost):
        def submit(self, request):
            if request.key == key("stale"):
                view = journal.load(OBJECTIVE)
                journal.append(
                    OBJECTIVE, EventKind.MANDATE_INSTALLED, asdict(replace(view.mandate, revision=2)),
                    event_id=new_id(), actor_id="owner", expected_sequence=view.sequence,
                )
            return super().submit(request)

    coordinator = WorkflowCoordinator(RevisedMandateHost(journal))
    view = coordinator.advance(OBJECTIVE)
    assert view.task_states == {"stale": TaskState.FAILED, "independent": TaskState.IN_FLIGHT}
    stale = view.attempts[key("stale")]
    assert stale.settlement.outcome == HostOutcome.REFUSED
    assert stale.job_id is None
    assert view.attempts[key("independent")].request.mandate_revision == 2
    host = FakeHost(WorkflowJournal(journal.db_path))
    assert host.submit(stale.request) is False
    assert host.lookup(key("stale")) == stale.settlement
    host.finish(key("independent"))
    assert WorkflowCoordinator(host).advance(OBJECTIVE).state == WorkflowState.FAILED


def test_stop_racing_delivery_prevents_job_creation(tmp_path):
    journal = start(tmp_path, {"draft": ()}, required=("draft",))

    class StopBeforeDeliveryHost(FakeHost):
        def submit(self, request):
            coordinator.request_stop(OBJECTIVE, owner_id="owner")
            return super().submit(request)

    host = StopBeforeDeliveryHost(journal)
    coordinator = WorkflowCoordinator(host)
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.CANCELLED
    assert view.task_states["draft"] == TaskState.CANCELLED
    assert view.attempts[key("draft")].settlement.outcome == HostOutcome.REFUSED
    assert all(event.kind != EventKind.ATTEMPT_BOUND for event in journal.events(OBJECTIVE))


def test_stop_fences_a_reserved_but_unsent_attempt(tmp_path):
    journal = start(tmp_path, {"draft": ()}, required=("draft",))

    class OfflineHost(FakeHost):
        def submit(self, request):
            raise ConnectionError("delivery interrupted")

    with pytest.raises(ConnectionError, match="delivery interrupted"):
        WorkflowCoordinator(OfflineHost(journal)).advance(OBJECTIVE)
    host = FakeHost(WorkflowJournal(journal.db_path))
    coordinator = WorkflowCoordinator(host)
    request = journal.load(OBJECTIVE).attempts[key("draft")].request
    with pytest.raises(ValueError, match="only the workflow owner"):
        coordinator.request_stop(OBJECTIVE, owner_id="worker")
    stopping = coordinator.request_stop(OBJECTIVE, owner_id="owner")
    assert stopping.state == WorkflowState.STOPPING
    assert coordinator.request_stop(OBJECTIVE, owner_id="owner") == stopping
    assert host.submit(request) is False
    assert host.lookup(request.key) is None

    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.CANCELLED
    assert view.task_states["draft"] == TaskState.CANCELLED
    settlement = view.attempts[request.key].settlement
    assert settlement.outcome == HostOutcome.REFUSED
    assert settlement.job_id is None
    assert host.submit(request) is False
    assert host.lookup(request.key) == settlement
    with pytest.raises(ValueError, match="different request"):
        host.submit(replace(request, worker_id="other"))


def test_stop_cancels_the_live_fake_job(tmp_path):
    journal = start(tmp_path, {"draft": ()}, required=("draft",))
    host = FakeHost(journal)
    coordinator = WorkflowCoordinator(host)
    active = coordinator.advance(OBJECTIVE)
    job_id = active.attempts[key("draft")].job_id

    coordinator.request_stop(OBJECTIVE, owner_id="owner")
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.CANCELLED
    assert view.task_states["draft"] == TaskState.CANCELLED
    settlement = view.attempts[key("draft")].settlement
    assert settlement.outcome == HostOutcome.CANCELLED
    assert settlement.job_id == job_id
    assert host.lookup(key("draft")) == settlement
    assert coordinator.advance(OBJECTIVE) == view


@pytest.mark.parametrize("outcome", [HostOutcome.CANCELLED, HostOutcome.SUCCEEDED])
def test_stop_waits_for_terminal_observation_and_preserves_actual_outcome(tmp_path, outcome):
    journal = start(tmp_path, {"accepted": (), "running": (), "pending": ("running",)},
                    required=("pending",))

    class DelayedCancellationHost(FakeHost):
        def cancel(self, request):
            pass  # The worker may finish before it acknowledges the cancellation.

    host = DelayedCancellationHost(journal)
    coordinator = WorkflowCoordinator(host)
    coordinator.advance(OBJECTIVE)
    host.finish(key("accepted"))
    coordinator.advance(OBJECTIVE)
    coordinator.request_stop(OBJECTIVE, owner_id="owner")
    view = coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.STOPPING
    assert view.task_states == {
        "accepted": TaskState.ACCEPTED, "running": TaskState.IN_FLIGHT, "pending": TaskState.CANCELLED,
    }
    assert host.lookup(key("pending")) is None
    host.finish(key("running"), outcome)

    reopened = WorkflowCoordinator(FakeHost(WorkflowJournal(journal.db_path)))
    view = reopened.advance(OBJECTIVE)
    assert view.state == WorkflowState.CANCELLED
    assert view.task_states["running"] == TaskState.CANCELLED
    settlement = view.attempts[key("running")].settlement
    assert isinstance(settlement, AttemptSettlement)
    assert settlement.outcome == outcome
    assert settlement.job_id == view.attempts[key("running")].job_id


def test_planning_and_paused_workflows_do_not_dispatch(tmp_path):
    journal = start(tmp_path, {"first": (), "second": ("first",)}, required=("second",),
                    state=WorkflowState.PLANNING)
    host = FakeHost(journal)
    coordinator = WorkflowCoordinator(host)
    view = coordinator.advance(OBJECTIVE)
    assert not view.attempts
    journal.append(OBJECTIVE, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.ACTIVE},
                   event_id=new_id(), actor_id="owner", expected_sequence=view.sequence)
    active = coordinator.advance(OBJECTIVE)
    journal.append(OBJECTIVE, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.PAUSED},
                   event_id=new_id(), actor_id="owner", expected_sequence=active.sequence)
    host.finish(key("first"))
    paused = coordinator.advance(OBJECTIVE)
    assert paused.state == WorkflowState.PAUSED
    assert paused.task_states == {"first": TaskState.REVIEWING, "second": TaskState.PENDING}
    assert paused.attempts[key("first")].settlement.outcome == HostOutcome.SUCCEEDED
    assert host.lookup(key("second")) is None
