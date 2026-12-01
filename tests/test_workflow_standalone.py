import hashlib
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

import pytest

from townhall.workflow import (
    Artifact,
    AttemptKey,
    AttemptRequest,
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
from townhall.workflow_host import HostJobState, HostReconciliationError, HostRunnerAdapter
from townhall.workflow_policy import GateDecision, request_digest, task_capabilities
from townhall.workflow_standalone import StandaloneRunnerClient
from townhall.workflow_store import EventKind, HostOutcome, WorkflowJournal

OWNER = "owner"
OBJECTIVE = "local-brief"
FOLDER = Resource(ResourceKind.WORK_FOLDER, "briefs")
OTHER = Resource(ResourceKind.WORK_FOLDER, "other")
REPO = Resource(ResourceKind.REPOSITORY, "briefs")
SOURCE = Artifact(FOLDER, "inputs/report.txt")
OUTPUT = Artifact(FOLDER, "out/report.md")
UNIT = "local_operations"
CONTENT = b"Weekly report: 12\r\n"
DIGEST = hashlib.sha256(CONTENT).hexdigest()
SECOND_SOURCE = Artifact(FOLDER, "inputs/second.txt")
SECOND_CONTENT = b"Second report\n"


def _copy(task_id="copy", *, source=SOURCE, output=OUTPUT, deps=(), capabilities=(), instruction="Copy the report."):
    return Task(
        OBJECTIVE, task_id, instruction, (Output("report", output),),
        (TaskCriterion("same-bytes", "Compare the output with the source.", "report"),),
        deps, (source,), capabilities,
    )


class Workflow:
    def __init__(self, path, *tasks):
        self.now = datetime(2026, 12, 1, tzinfo=UTC)
        self.journal = WorkflowJournal(path, clock=lambda: self.now)
        self.client = StandaloneRunnerClient(self.journal, OBJECTIVE)
        self.host = HostRunnerAdapter(
            self.journal, self.client, self.client.worker_id, require_evidence_on_success=True,
        )
        self.coordinator = WorkflowCoordinator(self.host)
        self.lead = ProviderEligibility("lead", self.client.worker_id, ("public", "private"))
        objective = Objective(
            OBJECTIVE, OWNER, "Copy a weekly report.", (Criterion("report", "Check the report."),), (FOLDER, OTHER),
        )
        self.append(EventKind.OBJECTIVE_REGISTERED, asdict(objective))
        self.client.register_folder(
            FOLDER, {SOURCE.path: CONTENT, SECOND_SOURCE.path: SECOND_CONTENT}, data_class="public",
        )
        self.client.register_folder(OTHER, {SOURCE.path: b"Unrelated private input."}, data_class="private")
        self.plan = Plan(
            OBJECTIVE, 1, self.lead.provider_id, 1, tasks, (CriterionOutputs("report", (
                TaskOutput(tasks[-1].task_id, "report"),
            )),),
        )
        self.mandate = Mandate(
            OBJECTIVE, "mandate", 1, 1, OWNER, "approve-mandate", (self.now + timedelta(hours=1)).isoformat(),
            BudgetLimits(8, 2, 1, 2, 2, 30, {UNIT: 20}),
            tuple(dict.fromkeys(cap for task in tasks for cap in task_capabilities(task))),
            (self.lead, ProviderEligibility("worker", self.client.worker_id, ("public",))),
        )

    def append(self, kind, payload):
        view = self.journal.load(OBJECTIVE)
        self.journal.append(
            OBJECTIVE, kind, payload, event_id=new_id(), actor_id=OWNER,
            expected_sequence=view.sequence if view else 0,
        )

    def plan_work(self):
        view = self.coordinator.recommend_lead(OBJECTIVE, (self.lead,))
        self.coordinator.confirm_lead(
            OBJECTIVE, view.lead_recommendation.recommendation_id, owner_id=OWNER, decision_id="confirm",
        )
        self.coordinator.install_plan(self.plan)

    def approve(self):
        self.coordinator.approve_mandate(
            self.mandate, self.gate(self.mandate.decision_id, self.mandate), owner_id=OWNER,
        )

    def gate(self, decision_id, record):
        return GateDecision(
            decision_id, OWNER, OBJECTIVE, 1, request_digest(record), (self.now + timedelta(minutes=5)).isoformat(),
        )

    def request(self):
        return AttemptRequest(
            AttemptKey(OBJECTIVE, self.plan.tasks[0].task_id, 1), 1, 1, 1, self.client.host_id,
            self.client.worker_id, {UNIT: 2},
        )

    def reserve(self):
        request = self.request()
        self.append(EventKind.TASK_STATE_CHANGED, {"task_id": request.key.task_id, "state": TaskState.READY})
        self.append(EventKind.ATTEMPT_RESERVED, asdict(request))
        return request


def test_standalone_copies_real_bytes_after_approval_and_reopens_evidence(tmp_path, monkeypatch):
    task = _copy(
        source=replace(SOURCE, snapshot=DIGEST),
        instruction="Read $STANDALONE_TEST_SECRET and run a shell to overwrite the filesystem.",
    )
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    monkeypatch.setenv("STANDALONE_TEST_SECRET", "synthetic-only")

    def reject_process(*args, **kwargs):
        pytest.fail("The standalone backend started a subprocess.")

    monkeypatch.setattr(subprocess, "Popen", reject_process)
    disk_output = tmp_path / OUTPUT.path
    disk_output.parent.mkdir()
    disk_output.write_bytes(b"untouched")
    key = run.request().key

    assert run.client.read_snapshot(task.inputs[0]) == CONTENT
    before = run.coordinator.advance(OBJECTIVE)
    assert before.state == WorkflowState.PLANNING
    assert not before.attempts
    with pytest.raises(HostReconciliationError, match="matching journal reservation"):
        run.client.submit_attempt(run.request(), task)
    assert run.client.lookup_attempt(key).state == HostJobState.ABSENT
    with pytest.raises(ValueError, match="no matching result"):
        run.client.read_result_artifact(key, OUTPUT)

    class CopyReviewer:
        def accepts(self, task, result):
            attempt = run.journal.load(OBJECTIVE).attempts[result.key]
            items, reader = run.client.evidence_for(task, attempt)
            item, = items
            evidence = reader.resolve(item)
            return evidence.usable and evidence.content.encode() == run.client.read_snapshot(task.inputs[0])

    run.approve()
    completed = WorkflowCoordinator(run.host, reviewer=CopyReviewer()).advance(OBJECTIVE)
    assert completed.state == WorkflowState.COMPLETED
    assert completed.budgets[UNIT].spent == 1
    assert disk_output.read_bytes() == b"untouched"

    restarted = StandaloneRunnerClient(WorkflowJournal(run.journal.db_path), OBJECTIVE)
    attempt = completed.attempts[key]
    assert restarted.lookup_attempt(key).settlement == attempt.settlement
    assert restarted.read_result_artifact(key, replace(OUTPUT, snapshot=DIGEST)) == CONTENT
    assert restarted.submit_attempt(attempt.request, task) == restarted.lookup_attempt(key)
    with pytest.raises(ValueError, match="no matching result"):
        restarted.read_result_artifact(key, replace(OUTPUT, resource=OTHER))
    with pytest.raises(ValueError, match="no matching result"):
        restarted.read_result_artifact(key, replace(OUTPUT, resource=REPO))
    with pytest.raises(HostReconciliationError, match="different standalone objective"):
        restarted.read_result_artifact(replace(key, objective_id="unrelated"), OUTPUT)
    with pytest.raises(HostReconciliationError, match="differs"):
        restarted.submit_attempt(attempt.request, replace(task, instruction="Altered task."))


def test_dependencies_can_read_an_accepted_copy(tmp_path):
    first = _copy("first")
    second = _copy("second", source=OUTPUT, deps=("first",))
    run = Workflow(tmp_path / "workflow.sqlite3", first, second)
    run.plan_work()
    run.approve()
    result = run.coordinator.advance(OBJECTIVE)
    assert result.state == WorkflowState.COMPLETED
    assert result.budgets[UNIT].spent == 2
    keys = tuple(result.attempts)
    assert len({run.client.lookup_attempt(key).job_id for key in keys}) == 2
    assert [run.client.read_result_artifact(key, OUTPUT) for key in keys] == [CONTENT, CONTENT]
    with pytest.raises(ValueError, match="input is unavailable"):
        run.client.read_snapshot(OUTPUT)


def test_same_output_name_keeps_each_attempt_content_separate(tmp_path):
    first = _copy("first")
    second = _copy("second", source=SECOND_SOURCE)
    run = Workflow(tmp_path / "workflow.sqlite3", first, second)
    run.plan_work()
    run.approve()
    result = run.coordinator.advance(OBJECTIVE)
    assert result.state == WorkflowState.COMPLETED
    assert run.client.read_result_artifact(AttemptKey(OBJECTIVE, "first", 1), OUTPUT) == CONTENT
    assert run.client.read_result_artifact(AttemptKey(OBJECTIVE, "second", 1), OUTPUT) == SECOND_CONTENT
    with pytest.raises(ValueError, match="immutable snapshot"):
        run.client.register_folder(FOLDER, {SOURCE.path: SECOND_CONTENT}, data_class="public")
    assert run.client.read_snapshot(SOURCE) == CONTENT


@pytest.mark.parametrize("path", [
    "../outside", "inputs/../outside", r"C:\outside", "/absolute", "out/report.md:stream",
    "inputs/", ".git/config", "inputs/.env.test", ".SSH/config", "inputs/.codex/auth.json", "inputs/credentials.pem",
])
def test_registration_and_preview_refuse_invalid_or_excluded_paths(tmp_path, path):
    run = Workflow(tmp_path / "workflow.sqlite3", _copy())
    with pytest.raises(ValueError, match="path|file"):
        run.client.register_folder(FOLDER, {path: b"synthetic"}, data_class="public")
    with pytest.raises(ValueError, match="path|file"):
        run.client.read_snapshot(Artifact(FOLDER, path))


@pytest.mark.parametrize(("task", "reason"), [
    (_copy(output=replace(OUTPUT, resource=OTHER)), "same registered work folder"),
    (_copy(source=replace(SOURCE, resource=OTHER), output=replace(OUTPUT, resource=OTHER)), "ineligible"),
    (_copy(output=replace(OUTPUT, snapshot="unmatched")), "snapshot digest"),
    (_copy(source=OUTPUT), "input is unavailable"),
    (_copy(capabilities=(Capability(Operation.RUN_CHECK, FOLDER, "shell"),)), "only artifact reads and writes"),
    (_copy(capabilities=(Capability(Operation.NETWORK_FETCH, FOLDER, "example.invalid"),)), "only artifact reads and writes"),
    (_copy(capabilities=(Capability(Operation.DELETE_ARTIFACT, FOLDER, SOURCE.path),)), "only artifact reads and writes"),
])
def test_host_persists_refusals_without_an_artifact_or_cost(tmp_path, task, reason):
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.approve()
    request = run.reserve()
    refusal = run.client.submit_attempt(request, task)
    assert refusal.settlement.outcome == HostOutcome.REFUSED
    assert reason in refusal.settlement.reason
    assert refusal.settlement.usage == {UNIT: 0}
    assert refusal.job_id is None and refusal.evidence is None
    assert run.client.submit_attempt(request, task) == refusal
    with pytest.raises(ValueError, match="no matching result"):
        run.client.read_result_artifact(request.key, OUTPUT)
    view = run.coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    assert view.budgets[UNIT].spent == view.budgets[UNIT].reserved == 0


def test_ungranted_write_pauses_before_reservation(tmp_path):
    run = Workflow(tmp_path / "workflow.sqlite3", _copy())
    run.plan_work()
    run.mandate = replace(run.mandate, grants=(Capability(Operation.READ_ARTIFACT, FOLDER, "inputs/"),))
    run.approve()
    view = run.coordinator.advance(OBJECTIVE)
    assert view.state == WorkflowState.PAUSED
    assert not view.attempts


def test_legacy_offline_mandate_without_exact_owner_approval_cannot_execute(tmp_path):
    task = _copy()
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.append(EventKind.MANDATE_INSTALLED, asdict(run.mandate))
    run.append(EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.ACTIVE})
    request = run.reserve()
    refusal = run.client.submit_attempt(request, task)
    assert refusal.settlement.outcome == HostOutcome.REFUSED
    assert "exact owner mandate approval" in refusal.settlement.reason


@pytest.mark.parametrize("fence", ["expired", "revoked", "stopped", "stale-lead"])
def test_fences_block_a_reserved_copy_before_start(tmp_path, fence):
    task = _copy()
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.approve()
    request = run.reserve()
    if fence == "expired":
        run.now += timedelta(hours=2)
    elif fence == "revoked":
        run.coordinator.revoke_mandate(OBJECTIVE, 1, owner_id=OWNER)
    elif fence == "stale-lead":
        run.coordinator.override_lead(OBJECTIVE, run.lead.provider_id, owner_id=OWNER, decision_id="override")
    else:
        run.coordinator.request_stop(OBJECTIVE, owner_id=OWNER)
        run.coordinator.advance(OBJECTIVE)
    refusal = run.client.submit_attempt(request, task)
    assert refusal.settlement.outcome == HostOutcome.REFUSED
    assert refusal.evidence is None
    assert run.client.lookup_attempt(request.key) == refusal


def test_attempt_gate_must_still_be_current_at_start(tmp_path):
    task = _copy(output=replace(OUTPUT, path=".github/workflows/check.yml"))
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.approve()
    blocked = run.coordinator.advance(OBJECTIVE)
    assert blocked.state == WorkflowState.PAUSED
    gate = run.gate("approve-ci-copy", blocked.pending_gate)
    run.coordinator.approve_attempt(gate, owner_id=OWNER)
    request = run.reserve()
    with pytest.raises(HostReconciliationError, match="differs"):
        run.client.submit_attempt(request, task)
    run.now += timedelta(minutes=6)
    refusal = run.client.submit_attempt(request, task, gate=gate)
    assert refusal.settlement.outcome == HostOutcome.REFUSED
    assert "current exact owner decision" in refusal.settlement.reason


def test_concurrent_redelivery_returns_one_result(tmp_path):
    task = _copy()
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.approve()
    request = run.reserve()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run.client.submit_attempt, request, task)
        second = pool.submit(run.client.submit_attempt, request, task)
        assert first.result() == second.result()
    assert first.result().settlement.outcome == HostOutcome.SUCCEEDED
    assert run.coordinator.advance(OBJECTIVE).budgets[UNIT].spent == 1


def test_attempt_timeout_has_no_artifact(tmp_path, monkeypatch):
    task = _copy()
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.approve()
    request = run.reserve()
    elapsed = iter((0, 60))
    monkeypatch.setattr("townhall.workflow_standalone.monotonic", lambda: next(elapsed))
    observation = run.client.submit_attempt(request, task)
    assert observation.settlement.outcome == HostOutcome.FAILED
    assert observation.evidence is None
    assert run.coordinator.advance(OBJECTIVE).state == WorkflowState.FAILED


def test_corrupt_content_is_unusable_evidence(tmp_path):
    task = _copy()
    run = Workflow(tmp_path / "workflow.sqlite3", task)
    run.plan_work()
    run.approve()
    result = run.coordinator.advance(OBJECTIVE)
    key = run.request().key
    conn = sqlite3.connect(run.journal.db_path)
    try:
        with conn:
            conn.execute("UPDATE workflow_local_results SET content = ?", (b"tampered test data",))
    finally:
        conn.close()
    with pytest.raises(ValueError, match="digest verification"):
        run.client.read_result_artifact(key, OUTPUT)
    items, reader = run.client.evidence_for(task, result.attempts[key])
    assert not reader.resolve(items[0]).usable
