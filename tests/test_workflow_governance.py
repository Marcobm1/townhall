from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest

from townhall.workflow import (
    Artifact,
    AttemptKey,
    BudgetBalance,
    BudgetLimits,
    Capability,
    Criterion,
    CriterionOutputs,
    HandoffDecision,
    HandoffOutcome,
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
from townhall.workflow_store import EventKind, HostOutcome, WorkflowJournal, replay

OWNER = "owner"
OBJECTIVE = "gov-flow"
REPO = Resource(ResourceKind.REPOSITORY, "demo")
BRIEFS = Resource(ResourceKind.WORK_FOLDER, "briefs")
FINANCE = Resource(ResourceKind.WORK_FOLDER, "finance")
READ = Capability(Operation.READ_ARTIFACT, BRIEFS, "counts.csv")
SUMMARY = Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md")
NOTES = Capability(Operation.WRITE_ARTIFACT, BRIEFS, "notes.md")
SOURCE = Capability(Operation.WRITE_ARTIFACT, REPO, "src/")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def task(task_id: str, *caps: Capability, depends_on: tuple[str, ...] = (), inputs=(), output=None) -> Task:
    return Task(
        OBJECTIVE,
        task_id,
        f"Prepare {task_id}.",
        (Output("draft", output),),
        (TaskCriterion("accuracy", "Verify the draft.", "draft"),),
        depends_on,
        inputs,
        caps,
    )


def key(task_id: str, number: int = 1) -> AttemptKey:
    return AttemptKey(OBJECTIVE, task_id, number)


def gate_decision(record, clock: Clock, decision_id: str = "gate", *, revision: int = 1) -> GateDecision:
    return GateDecision(
        decision_id, OWNER, OBJECTIVE, revision, request_digest(record),
        (clock() + timedelta(seconds=60)).isoformat(),
    )


def build_governed_workflow(
    tmp_path,
    tasks: tuple[Task, ...],
    *,
    required: tuple[str, ...] | None = None,
    grants: tuple[Capability, ...] = (READ, SUMMARY, NOTES, SOURCE),
    allowed_replanning: bool = True,
    limits: BudgetLimits | None = None,
    worker_cost: int = 2,
    lead_providers: dict[str, FakeProvider] | None = None,
    resource_classes: dict[Resource, str | None] | None = None,
):
    clock = Clock()
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=clock)
    providers = dict(lead_providers) if lead_providers is not None else {
        "lead-a": FakeProvider(cost_per_turn={"fake_units": 0}),
        "lead-b": FakeProvider(cost_per_turn={"fake_units": 0}),
        "lead-c": FakeProvider(cost_per_turn={"fake_units": 0}),
    }
    worker_provider = FakeProvider(cost_per_turn={"fake_units": worker_cost})
    host = FakeHost(journal, provider=worker_provider, providers=providers, resource_classes=resource_classes)
    coordinator = WorkflowCoordinator(host)
    objective = Objective(
        OBJECTIVE,
        OWNER,
        "Deliver governed work.",
        (Criterion("coverage", "Verify all required drafts."),),
        (REPO, BRIEFS),
    )
    journal.append(
        OBJECTIVE, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
        event_id=new_id(), actor_id=OWNER, expected_sequence=0,
    )
    lead_candidates = (
        ProviderEligibility("lead", "lead-a", ("public",)),
        ProviderEligibility("lead", "lead-b", ("public",)),
        ProviderEligibility("lead", "lead-c", ("public",)),
    )
    rec_view = coordinator.recommend_lead(OBJECTIVE, lead_candidates, recommendation_id="rec-1")
    coordinator.confirm_lead(OBJECTIVE, rec_view.lead_recommendation.recommendation_id,
                             owner_id=OWNER, decision_id="confirm-1")
    targets = tuple(TaskOutput(tid, "draft") for tid in (required or tuple(item.task_id for item in tasks)))
    plan = Plan(OBJECTIVE, 1, "lead-a", 1, tasks, (CriterionOutputs("coverage", targets),))
    coordinator.install_plan(plan, actor_id="lead-a")
    eligible = lead_candidates + (ProviderEligibility("worker", FakeHost.worker_id, ("public",)),)
    mandate = Mandate(
        OBJECTIVE,
        "mandate-1",
        1,
        1,
        OWNER,
        "mandate-gate-1",
        (clock() + timedelta(seconds=600)).isoformat(),
        limits or BudgetLimits(max(len(tasks) + 3, 5), 3, 2, 2, 2, 30, {"fake_units": 20}),
        grants,
        eligible,
        allowed_replanning=allowed_replanning,
    )
    coordinator.approve_mandate(mandate, gate_decision(mandate, clock, mandate.decision_id), owner_id=OWNER)
    return coordinator, clock, objective, plan, mandate


def test_recommend_and_confirm_initial_lead_gates_planning_and_dispatch(tmp_path):
    clock = Clock()
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=clock)
    providers = {
        "lead-no-data": FakeProvider(),
        "lead-offline": FakeProvider(ready=None),
        "lead-no-quota": FakeProvider(quota_available=False),
        "lead-no-auto": FakeProvider(automation=False),
        "lead-a": FakeProvider(),
        "lead-b": FakeProvider(),
    }
    host = FakeHost(journal, providers=providers, resource_classes={REPO: "sensitive", BRIEFS: "public"})
    coordinator = WorkflowCoordinator(host)
    objective = Objective(
        OBJECTIVE, OWNER, "Prepare brief and fix.", (Criterion("done", "Verify outputs."),), (REPO, BRIEFS),
    )
    journal.append(OBJECTIVE, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
                   event_id=new_id(), actor_id=OWNER, expected_sequence=0)

    candidates = (
        ProviderEligibility("worker", "lead-a", ("public", "sensitive")),
        ProviderEligibility("lead", "lead-no-data", ("public",)),
        ProviderEligibility("lead", "lead-offline", ("public", "sensitive")),
        ProviderEligibility("lead", "lead-no-quota", ("public", "sensitive")),
        ProviderEligibility("lead", "lead-no-auto", ("public", "sensitive")),
        ProviderEligibility("lead", "lead-a", ("public", "sensitive")),
        ProviderEligibility("lead", "lead-b", ("public", "sensitive")),
    )
    recommended = coordinator.recommend_lead(OBJECTIVE, candidates, preferred_lead_id="lead-b", recommendation_id="rec-1")
    rec = recommended.lead_recommendation
    assert rec is not None
    assert rec.lead_id == "lead-b"
    assert rec.candidates == ("lead-a", "lead-b")
    assert "lead-offline" in rec.reason and "lead-no-data" in rec.reason
    assert recommended.state == WorkflowState.NEW and recommended.lead_epoch is None

    initial_plan = Plan(
        OBJECTIVE, 1, "lead-b", 1, (task("draft", SUMMARY),),
        (CriterionOutputs("done", (TaskOutput("draft", "draft"),)),),
    )
    with pytest.raises(ValueError, match="planning"):
        coordinator.install_plan(initial_plan)
    with pytest.raises(ValueError, match="confirmed by the owner"):
        journal.append(OBJECTIVE, EventKind.PLAN_INSTALLED, asdict(initial_plan),
                       event_id=new_id(), actor_id="lead-b", expected_sequence=journal.load(OBJECTIVE).sequence)
    assert coordinator.advance(OBJECTIVE).state == WorkflowState.NEW

    with pytest.raises(ValueError, match="authenticated workflow owner"):
        coordinator.confirm_lead(OBJECTIVE, "rec-1", owner_id="lead-b", decision_id="bad")
    with pytest.raises(ValueError, match="active lead recommendation"):
        coordinator.confirm_lead(OBJECTIVE, "wrong-rec", owner_id=OWNER, decision_id="bad")

    confirmed = coordinator.confirm_lead(OBJECTIVE, "rec-1", owner_id=OWNER, decision_id="confirm-1")
    assert confirmed.state == WorkflowState.PLANNING
    assert confirmed.lead_id == "lead-b" and confirmed.lead_epoch == 1

    with pytest.raises(ValueError, match="open recommendation"):
        coordinator.confirm_lead(OBJECTIVE, "rec-1", owner_id=OWNER, decision_id="confirm-2")

    wrong_lead_plan = replace(initial_plan, proposer_id="lead-a")
    with pytest.raises(ValueError, match="confirmed active lead"):
        coordinator.install_plan(wrong_lead_plan)

    planned = coordinator.install_plan(initial_plan)
    assert planned.plan == initial_plan and planned.state == WorkflowState.PLANNING
    assert coordinator.advance(OBJECTIVE).attempts == {}

    mandate = Mandate(
        OBJECTIVE, "mandate-1", 1, 1, OWNER, "m-gate", (clock() + timedelta(seconds=300)).isoformat(),
        BudgetLimits(3, 2, 2, 2, 2, 30, {"fake_units": 0}), (SUMMARY,),
        (
            ProviderEligibility("lead", "lead-b", ("public", "sensitive")),
            ProviderEligibility("worker", FakeHost.worker_id, ("public",)),
        ),
    )
    active = coordinator.approve_mandate(mandate, gate_decision(mandate, clock, mandate.decision_id), owner_id=OWNER)
    assert active.state == WorkflowState.ACTIVE
    running = coordinator.advance(OBJECTIVE)
    assert running.attempts[key("draft")].request.lead_epoch == 1


def test_recommend_lead_fails_closed_when_no_candidate_is_eligible(tmp_path):
    clock = Clock()
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=clock)
    providers = {
        "bad-cost": FakeProvider(cost_per_turn=None),
        "bad-auto": FakeProvider(automation=False),
    }
    coordinator = WorkflowCoordinator(FakeHost(journal, providers=providers))
    objective = Objective(OBJECTIVE, OWNER, "Work.", (Criterion("done", "Verify."),), (BRIEFS,))
    journal.append(OBJECTIVE, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
                   event_id=new_id(), actor_id=OWNER, expected_sequence=0)

    candidates = (
        ProviderEligibility("lead", "bad-cost", ("public",)),
        ProviderEligibility("lead", "bad-auto", ("public",)),
        ProviderEligibility("lead", "missing-facts", ("public",)),
    )
    with pytest.raises(ValueError, match="No eligible lead candidate"):
        coordinator.recommend_lead(OBJECTIVE, candidates)
    assert journal.load(OBJECTIVE).lead_recommendation is None


def test_agreed_handoff_preserves_grants_budgets_and_in_flight_jobs_across_restart(tmp_path):
    tasks = (
        task("extract", READ, inputs=(Artifact(BRIEFS, "counts.csv"),)),
        task("summarize", SUMMARY, depends_on=("extract",), output=Artifact(BRIEFS, "summary.md")),
    )
    coordinator, clock, _, _, mandate = build_governed_workflow(tmp_path, tasks, worker_cost=2)

    running = coordinator.advance(OBJECTIVE)
    assert running.task_states == {"extract": TaskState.IN_FLIGHT, "summarize": TaskState.PENDING}
    assert running.budgets == {"fake_units": BudgetBalance(spent=0, reserved=4)}
    first_job_id = running.attempts[key("extract")].job_id
    assert first_job_id is not None

    expires = (clock() + timedelta(seconds=120)).isoformat()
    offered = coordinator.offer_handoff(
        OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Rotating lead for synthesis.",
        expires_at=expires, offer_id="offer-1",
    )
    checkpoint = offered.handoffs["offer-1"].offer.checkpoint_sequence
    assert offered.handoffs["offer-1"].outcome == HandoffOutcome.OPEN

    # Successor must observe the checkpoint; other actors cannot respond.
    with pytest.raises(ValueError, match="observe the handoff checkpoint"):
        coordinator.respond_to_handoff(HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, checkpoint - 1))
    with pytest.raises(ValueError, match="named successor"):
        coordinator.respond_to_handoff(HandoffDecision("offer-1", OBJECTIVE, "lead-c", True, offered.sequence))

    acceptance = HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence, "Checkpoint reviewed.")
    handed_off = coordinator.respond_to_handoff(acceptance)
    assert handed_off.lead_id == "lead-b" and handed_off.lead_epoch == 2
    assert handed_off.handoffs["offer-1"].outcome == HandoffOutcome.ACCEPTED
    assert handed_off.handoffs["offer-1"].committed_epoch == 2
    # Mandate, grants, balances, and the bound epoch-1 job remain intact.
    assert handed_off.mandate == mandate
    assert handed_off.budgets == {"fake_units": BudgetBalance(spent=0, reserved=4)}
    assert handed_off.attempts[key("extract")].job_id == first_job_id
    assert handed_off.attempts[key("extract")].request.lead_epoch == 1
    # Replay of the identical decision returns the recorded outcome without bumping epoch.
    assert coordinator.respond_to_handoff(acceptance) == handed_off

    # Restart all objects from SQLite and finish the workflow without duplicate dispatch.
    reopened_journal = WorkflowJournal(coordinator.journal.db_path, clock=clock)
    reopened_host = FakeHost(
        reopened_journal,
        provider=FakeProvider(cost_per_turn={"fake_units": 2}),
        providers={"lead-a": FakeProvider(), "lead-b": FakeProvider(), "lead-c": FakeProvider()},
    )
    reopened = WorkflowCoordinator(reopened_host)
    assert reopened.advance(OBJECTIVE) == handed_off

    reopened_host.finish(key("extract"), usage={"fake_units": 3})
    after_extract = reopened.advance(OBJECTIVE)
    assert after_extract.task_states == {"extract": TaskState.ACCEPTED, "summarize": TaskState.IN_FLIGHT}
    assert after_extract.attempts[key("summarize")].request.lead_epoch == 2
    assert after_extract.budgets == {"fake_units": BudgetBalance(spent=3, reserved=4)}

    reopened_host.finish(key("summarize"), usage={"fake_units": 2})
    done = reopened.advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.budgets == {"fake_units": BudgetBalance(spent=5, reserved=0)}
    assert done == replay(reopened_journal.events(OBJECTIVE))
    events = reopened_journal.events(OBJECTIVE)
    assert sum(event.kind == EventKind.ATTEMPT_RESERVED for event in events) == 2
    assert sum(event.kind == EventKind.ATTEMPT_SETTLED for event in events) == 2


def test_competing_handoff_offers_cannot_both_win_same_epoch(tmp_path):
    coordinator, clock, _, _, _ = build_governed_workflow(tmp_path, (task("work", SUMMARY),))
    expires = (clock() + timedelta(seconds=120)).isoformat()
    coordinator.offer_handoff(OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Try B.",
                              expires_at=expires, offer_id="offer-b")
    offered = coordinator.offer_handoff(OBJECTIVE, "lead-c", outgoing_lead_id="lead-a", reason="Try C.",
                                        expires_at=expires, offer_id="offer-c")

    barrier = Barrier(2, timeout=10)
    decisions = [
        HandoffDecision("offer-b", OBJECTIVE, "lead-b", True, offered.sequence),
        HandoffDecision("offer-c", OBJECTIVE, "lead-c", True, offered.sequence),
    ]

    def race(dec: HandoffDecision):
        local = WorkflowCoordinator(FakeHost(
            WorkflowJournal(coordinator.journal.db_path, clock=clock),
            providers={"lead-a": FakeProvider(), "lead-b": FakeProvider(), "lead-c": FakeProvider()},
        ))
        barrier.wait()
        try:
            return ("ok", local.respond_to_handoff(dec).lead_id)
        except ValueError as exc:
            return ("err", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(race, decisions))

    statuses = sorted(item[0] for item in results)
    assert statuses == ["err", "ok"]
    final = coordinator.journal.load(OBJECTIVE)
    assert final.lead_epoch == 2
    outcomes = {final.handoffs["offer-b"].outcome, final.handoffs["offer-c"].outcome}
    assert outcomes == {HandoffOutcome.ACCEPTED, HandoffOutcome.SUPERSEDED}


@pytest.mark.parametrize("case", [
    "decline",
    "expire_on_respond",
    "expire_on_advance",
    "unavailable_ready",
    "unavailable_quota",
    "unavailable_cost_unit",
])
def test_handoff_disagreement_expiry_and_unavailability_close_offer_and_pause(tmp_path, case):
    coordinator, clock, _, _, _ = build_governed_workflow(tmp_path, (task("work", SUMMARY),))
    expires = (clock() + timedelta(seconds=60)).isoformat()
    offered = coordinator.offer_handoff(
        OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Need handoff.",
        expires_at=expires, offer_id="offer-1",
    )

    if case == "decline":
        view = coordinator.respond_to_handoff(
            HandoffDecision("offer-1", OBJECTIVE, "lead-b", False, offered.sequence, "Busy on another task.")
        )
        expected_outcome = HandoffOutcome.DECLINED
    elif case == "expire_on_respond":
        clock.now += timedelta(seconds=60)
        view = coordinator.respond_to_handoff(
            HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence)
        )
        expected_outcome = HandoffOutcome.EXPIRED
    elif case == "expire_on_advance":
        clock.now += timedelta(seconds=60)
        view = coordinator.advance(OBJECTIVE)
        expected_outcome = HandoffOutcome.EXPIRED
    else:
        bad = {
            "unavailable_ready": FakeProvider(ready=None),
            "unavailable_quota": FakeProvider(quota_available=False),
            "unavailable_cost_unit": FakeProvider(cost_per_turn={"other_units": 1}),
        }[case]
        coordinator.host.providers["lead-b"] = bad
        view = coordinator.respond_to_handoff(
            HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence)
        )
        expected_outcome = HandoffOutcome.UNAVAILABLE

    assert view.state == WorkflowState.PAUSED
    assert view.lead_id == "lead-a" and view.lead_epoch == 1
    assert view.handoffs["offer-1"].outcome == expected_outcome
    assert coordinator.host.lookup(key("work")) is None
    assert view == replay(coordinator.journal.events(OBJECTIVE))

    # Owner can resume after resolving the transfer pause.
    resumed = coordinator.request_resume(OBJECTIVE, owner_id=OWNER)
    assert resumed.state == WorkflowState.ACTIVE


def test_stale_unsent_reservation_is_fenced_after_handoff(tmp_path):
    coordinator, clock, _, _, _ = build_governed_workflow(tmp_path, (task("work", SUMMARY),))

    class DropDeliveryHost(FakeHost):
        def submit(self, request):
            raise ConnectionError("lost connection before delivery")

    dropping_host = DropDeliveryHost(coordinator.journal, provider=coordinator.host.provider,
                                     providers=coordinator.host.providers)
    with pytest.raises(ConnectionError, match="lost connection"):
        WorkflowCoordinator(dropping_host).advance(OBJECTIVE)

    reserved_view = coordinator.journal.load(OBJECTIVE)
    epoch1_request = reserved_view.attempts[key("work")].request
    assert epoch1_request.lead_epoch == 1 and reserved_view.task_states["work"] == TaskState.DISPATCHING

    expires = (clock() + timedelta(seconds=120)).isoformat()
    offered = coordinator.offer_handoff(OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Switch lead.",
                                        expires_at=expires, offer_id="offer-1")
    coordinator.respond_to_handoff(HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence))

    # Late delivery of the epoch-1 reservation is fenced by the host; no duplicate job starts.
    assert coordinator.host.submit(epoch1_request) is False
    settlement = coordinator.host.lookup(key("work"))
    assert settlement.outcome == HostOutcome.REFUSED and settlement.job_id is None


def test_owner_override_lead_advances_epoch_supersedes_offers_and_preserves_state(tmp_path):
    coordinator, clock, _, _, mandate = build_governed_workflow(
        tmp_path, (task("first", SUMMARY), task("second", NOTES, depends_on=("first",))),
    )
    running = coordinator.advance(OBJECTIVE)
    job_id = running.attempts[key("first")].job_id
    offered = coordinator.offer_handoff(
        OBJECTIVE, "lead-c", outgoing_lead_id="lead-a", reason="Proposed C.",
        expires_at=(clock() + timedelta(seconds=120)).isoformat(), offer_id="offer-c",
    )
    assert offered.handoffs["offer-c"].outcome == HandoffOutcome.OPEN

    with pytest.raises(ValueError, match="authenticated workflow owner"):
        coordinator.override_lead(OBJECTIVE, "lead-b", owner_id="lead-a", decision_id="ovr-bad")
    with pytest.raises(ValueError, match="not eligible"):
        coordinator.override_lead(OBJECTIVE, "unknown-lead", owner_id=OWNER, decision_id="ovr-bad2")

    overridden = coordinator.override_lead(OBJECTIVE, "lead-b", owner_id=OWNER, decision_id="ovr-1")
    assert overridden.lead_id == "lead-b" and overridden.lead_epoch == 2
    assert overridden.handoffs["offer-c"].outcome == HandoffOutcome.SUPERSEDED
    assert overridden.mandate == mandate
    assert overridden.budgets == running.budgets
    assert overridden.attempts[key("first")].job_id == job_id

    with pytest.raises(ValueError, match="decision already used"):
        coordinator.override_lead(OBJECTIVE, "lead-c", owner_id=OWNER, decision_id="ovr-1")

    coordinator.host.finish(key("first"), usage={"fake_units": 1})
    next_view = coordinator.advance(OBJECTIVE)
    assert next_view.attempts[key("second")].request.lead_epoch == 2


def test_bounded_in_mandate_amendment_recovers_failed_branch_without_new_approval(tmp_path):
    limits = BudgetLimits(6, 3, 1, 2, 2, 30, {"fake_units": 20})
    tasks = (
        task("broken", replace(SOURCE, scope="src/a.py")),
        task("downstream", replace(SOURCE, scope="src/b.py"), depends_on=("broken",)),
        task("parallel", SUMMARY),
    )
    coordinator, clock, _, _, mandate = build_governed_workflow(
        tmp_path, tasks, required=("downstream", "parallel"), limits=limits, allowed_replanning=True,
    )
    running = coordinator.advance(OBJECTIVE)
    assert running.task_states == {
        "broken": TaskState.IN_FLIGHT, "downstream": TaskState.PENDING, "parallel": TaskState.IN_FLIGHT,
    }
    parallel_job = running.attempts[key("parallel")].job_id

    coordinator.host.finish(key("broken"), HostOutcome.FAILED, usage={"fake_units": 3})
    after_fail = coordinator.advance(OBJECTIVE)
    assert after_fail.task_states == {
        "broken": TaskState.FAILED, "downstream": TaskState.BLOCKED, "parallel": TaskState.IN_FLIGHT,
    }
    assert after_fail.budgets == {"fake_units": BudgetBalance(spent=3, reserved=4)}

    # Handoff to lead-b, then lead-b proposes a bounded in-mandate recovery amendment at epoch 2.
    offered = coordinator.offer_handoff(
        OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Bring in lead-b to recover.",
        expires_at=(clock() + timedelta(seconds=120)).isoformat(), offer_id="offer-1",
    )
    handed_off = coordinator.respond_to_handoff(
        HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence)
    )
    assert handed_off.lead_id == "lead-b" and handed_off.lead_epoch == 2

    recovery = task("recovery", replace(SOURCE, scope="src/a_fix.py"))
    final_v2 = task("final_v2", NOTES, depends_on=("recovery", "parallel"))
    amendment = Plan(
        OBJECTIVE,
        2,
        "lead-b",
        2,
        (tasks[0], tasks[2], recovery, final_v2),
        (CriterionOutputs("coverage", (TaskOutput("final_v2", "draft"),)),),
        parent_revision=1,
    )
    amended = coordinator.propose_amendment(amendment, reason="Replace blocked downstream with recovery path.")
    assert amended.plan_revision == 2
    assert amended.mandate_revision == 1 and amended.mandate == mandate
    assert amended.budgets == {"fake_units": BudgetBalance(spent=3, reserved=4)}
    assert amended.attempts[key("parallel")].job_id == parallel_job
    assert amended.task_states == {
        "broken": TaskState.FAILED,
        "parallel": TaskState.IN_FLIGHT,
        "recovery": TaskState.PENDING,
        "final_v2": TaskState.PENDING,
    }

    # Restart from disk after amendment, run recovery + parallel + final_v2 to completion.
    reopened_journal = WorkflowJournal(coordinator.journal.db_path, clock=clock)
    reopened_host = FakeHost(
        reopened_journal,
        provider=FakeProvider(cost_per_turn={"fake_units": 2}),
        providers={"lead-a": FakeProvider(), "lead-b": FakeProvider(), "lead-c": FakeProvider()},
    )
    reopened = WorkflowCoordinator(reopened_host)
    progressed = reopened.advance(OBJECTIVE)
    assert progressed.task_states["recovery"] == TaskState.IN_FLIGHT
    assert progressed.attempts[key("recovery")].request.plan_revision == 2
    assert progressed.attempts[key("recovery")].request.lead_epoch == 2

    reopened_host.finish(key("parallel"), usage={"fake_units": 2})
    reopened_host.finish(key("recovery"), usage={"fake_units": 2})
    step2 = reopened.advance(OBJECTIVE)
    assert step2.task_states["final_v2"] == TaskState.IN_FLIGHT
    assert step2.attempts[key("final_v2")].request.plan_revision == 2

    reopened_host.finish(key("final_v2"), usage={"fake_units": 1})
    done = reopened.advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.budgets == {"fake_units": BudgetBalance(spent=8, reserved=0)}
    assert done == replay(reopened_journal.events(OBJECTIVE))
    assert sum(event.kind == EventKind.ATTEMPT_RESERVED for event in reopened_journal.events(OBJECTIVE)) == 4


def test_stale_and_out_of_mandate_amendments_are_rejected_and_logged(tmp_path):
    t1 = task("first", replace(SOURCE, scope="src/a.py"))
    t2 = task("second", SUMMARY, depends_on=("first",))
    limits = BudgetLimits(3, 2, 2, 2, 2, 30, {"fake_units": 20})
    coordinator, clock, _, plan1, _ = build_governed_workflow(
        tmp_path, (t1, t2), required=("second",), limits=limits, allowed_replanning=True,
    )
    coordinator.advance(OBJECTIVE)
    # Handoff from lead-a (epoch 1) to lead-b (epoch 2).
    offered = coordinator.offer_handoff(
        OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Rotate.",
        expires_at=(clock() + timedelta(seconds=120)).isoformat(), offer_id="offer-1",
    )
    coordinator.respond_to_handoff(HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence))

    fresh = task("second_v2", NOTES, depends_on=("first",))
    comp = (CriterionOutputs("coverage", (TaskOutput("second_v2", "draft"),)),)

    invalid_cases = [
        # Stale outgoing lead proposing at old epoch.
        (Plan(OBJECTIVE, 2, "lead-a", 1, (t1, fresh), comp, parent_revision=1), "active lead"),
        # Current lead proposing with stale epoch.
        (Plan(OBJECTIVE, 2, "lead-b", 1, (t1, fresh), comp, parent_revision=1), "stale lead epoch"),
        # Wrong parent revision.
        (Plan(OBJECTIVE, 3, "lead-b", 2, (t1, fresh), comp, parent_revision=2), "current plan revision"),
        # Capability outside mandate grants.
        (Plan(OBJECTIVE, 2, "lead-b", 2, (t1, task("expand", replace(SOURCE, scope="tests/test_a.py"), depends_on=("first",))),
              (CriterionOutputs("coverage", (TaskOutput("expand", "draft"),)),), parent_revision=1),
         "Capability not granted"),
        # Excluded path.
        (Plan(OBJECTIVE, 2, "lead-b", 2, (t1, task("secret", replace(SOURCE, scope="src/.env"), depends_on=("first",))),
              (CriterionOutputs("coverage", (TaskOutput("secret", "draft"),)),), parent_revision=1),
         "excluded path"),
        # Cumulative task cap exceeded (first, second, extra_1, extra_2 = 4 > max_tasks=3).
        (Plan(OBJECTIVE, 2, "lead-b", 2, (t1, task("extra_1", NOTES), task("extra_2", SUMMARY)),
              (CriterionOutputs("coverage", (TaskOutput("extra_2", "draft"),)),), parent_revision=1),
         "Task limit exceeded"),
        # Dependency cycle.
        (Plan(OBJECTIVE, 2, "lead-b", 2, (t1, task("cyc_a", NOTES, depends_on=("cyc_b",)), task("cyc_b", SUMMARY, depends_on=("cyc_a",))),
              (CriterionOutputs("coverage", (TaskOutput("cyc_a", "draft"),)),), parent_revision=1),
         "dependency cycle"),
        # Mutating an existing task in place without fresh ID.
        (Plan(OBJECTIVE, 2, "lead-b", 2, (t1, replace(t2, instruction="Changed silently.")),
              plan1.completion, parent_revision=1),
         "fresh ID"),
        # Dropping an attempted task.
        (Plan(OBJECTIVE, 2, "lead-b", 2, (task("only_new", NOTES),),
              (CriterionOutputs("coverage", (TaskOutput("only_new", "draft"),)),), parent_revision=1),
         "retain accepted and attempted"),
    ]

    for proposal, expected_error in invalid_cases:
        before_notes = sum(e.kind == EventKind.NOTE for e in coordinator.journal.events(OBJECTIVE))
        with pytest.raises(ValueError, match=expected_error):
            coordinator.propose_amendment(proposal)
        events = coordinator.journal.events(OBJECTIVE)
        assert sum(e.kind == EventKind.NOTE for e in events) == before_notes + 1
        assert events[-1].kind == EventKind.NOTE
        assert events[-1].payload["rejected_proposal"] == "plan_amendment"
        view = coordinator.journal.load(OBJECTIVE)
        assert view.plan_revision == 1
        assert view.state == WorkflowState.ACTIVE

    # Revision cap check: admit rev 2 (within max_plan_revisions=2), then rev 3 is rejected.
    admitted = coordinator.propose_amendment(Plan(OBJECTIVE, 2, "lead-b", 2, (t1, fresh), comp, parent_revision=1))
    assert admitted.plan_revision == 2
    rev3 = Plan(OBJECTIVE, 3, "lead-b", 2, (t1, fresh), comp, parent_revision=2)
    with pytest.raises(ValueError, match="Plan revision limit exceeded"):
        coordinator.propose_amendment(rev3)
    assert coordinator.journal.load(OBJECTIVE).plan_revision == 2


def test_amendment_rejected_when_active_lead_becomes_unavailable(tmp_path):
    t1 = task("first", SUMMARY)
    t2 = task("second", NOTES, depends_on=("first",))
    coordinator, _, _, _, _ = build_governed_workflow(
        tmp_path, (t1, t2), required=("second",), allowed_replanning=True,
    )
    coordinator.advance(OBJECTIVE)
    coordinator.host.providers["lead-a"] = FakeProvider(ready=None)
    replacement = task("second_v2", NOTES, depends_on=("first",))
    amendment = Plan(
        OBJECTIVE, 2, "lead-a", 1, (t1, replacement),
        (CriterionOutputs("coverage", (TaskOutput("second_v2", "draft"),)),),
        parent_revision=1,
    )
    with pytest.raises(ValueError, match="readiness"):
        coordinator.propose_amendment(amendment)
    view = coordinator.journal.load(OBJECTIVE)
    assert view.plan_revision == 1
    assert coordinator.journal.events(OBJECTIVE)[-1].kind == EventKind.NOTE


def test_amendment_rejected_when_mandate_disallows_replanning(tmp_path):
    t1 = task("first", SUMMARY)
    t2 = task("second", NOTES, depends_on=("first",))
    coordinator, _, _, _, _ = build_governed_workflow(
        tmp_path, (t1, t2), required=("second",), allowed_replanning=False,
    )
    coordinator.advance(OBJECTIVE)
    replacement = task("second_v2", NOTES, depends_on=("first",))
    amendment = Plan(
        OBJECTIVE, 2, "lead-a", 1, (t1, replacement),
        (CriterionOutputs("coverage", (TaskOutput("second_v2", "draft"),)),),
        parent_revision=1,
    )
    with pytest.raises(ValueError, match="does not allow autonomous replanning"):
        coordinator.propose_amendment(amendment)
    view = coordinator.journal.load(OBJECTIVE)
    assert view.plan_revision == 1
    assert coordinator.journal.events(OBJECTIVE)[-1].kind == EventKind.NOTE


def test_concurrent_handoff_and_old_lead_amendment_never_both_commit(tmp_path):
    t1 = task("first", SUMMARY)
    t2 = task("second", NOTES, depends_on=("first",))
    coordinator, clock, _, _, _ = build_governed_workflow(
        tmp_path, (t1, t2), required=("second",), allowed_replanning=True,
    )
    coordinator.advance(OBJECTIVE)
    offered = coordinator.offer_handoff(
        OBJECTIVE, "lead-b", outgoing_lead_id="lead-a", reason="Rotate.",
        expires_at=(clock() + timedelta(seconds=120)).isoformat(), offer_id="offer-1",
    )
    replacement = task("second_v2", NOTES, depends_on=("first",))
    amendment = Plan(
        OBJECTIVE, 2, "lead-a", 1, (t1, replacement),
        (CriterionOutputs("coverage", (TaskOutput("second_v2", "draft"),)),),
        parent_revision=1,
    )
    decision = HandoffDecision("offer-1", OBJECTIVE, "lead-b", True, offered.sequence)
    barrier = Barrier(2, timeout=10)

    def run_handoff():
        local = WorkflowCoordinator(FakeHost(
            WorkflowJournal(coordinator.journal.db_path, clock=clock),
            providers={"lead-a": FakeProvider(), "lead-b": FakeProvider(), "lead-c": FakeProvider()},
        ))
        barrier.wait()
        try:
            local.respond_to_handoff(decision)
            return "handoff-ok"
        except ValueError:
            return "handoff-err"

    def run_amendment():
        local = WorkflowCoordinator(FakeHost(
            WorkflowJournal(coordinator.journal.db_path, clock=clock),
            providers={"lead-a": FakeProvider(), "lead-b": FakeProvider(), "lead-c": FakeProvider()},
        ))
        barrier.wait()
        try:
            local.propose_amendment(amendment)
            return "amend-ok"
        except ValueError:
            return "amend-err"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(run_handoff)
        f2 = pool.submit(run_amendment)
        outcomes = {f1.result(), f2.result()}

    # Whichever commits first must fence the other cleanly (never both succeeding).
    assert outcomes in ({"handoff-ok", "amend-err"}, {"amend-ok", "handoff-err"})
    final = coordinator.journal.load(OBJECTIVE)
    assert final == replay(coordinator.journal.events(OBJECTIVE))
    if outcomes == {"handoff-ok", "amend-err"}:
        assert final.lead_epoch == 2 and final.plan_revision == 1
    else:
        assert final.lead_epoch == 1 and final.plan_revision == 2
        assert final.handoffs["offer-1"].outcome == HandoffOutcome.SUPERSEDED
