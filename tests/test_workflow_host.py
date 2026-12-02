"""Tests for HU-02: versioned host runner adapter and result reconciliation."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from townhall.adapter import CallableAdapter, DemoAdapter
from townhall.engine import TownHallEngine
from townhall.models import Participant, SessionConfig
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
from townhall.workflow_demo import run_offline_demo
from townhall.workflow_host import (
    HostEvidencePayload,
    HostJobState,
    HostObservation,
    HostReconciliationError,
    HostRunnerAdapter,
    HuoBridgeClient,
    ProviderSignals,
)
from townhall.workflow_policy import GateDecision, request_digest
from townhall.workflow_review import (
    EvidenceReviewer,
    EvidenceReviewerAdapter,
    FileEvidenceReader,
    StaticEvidenceReader,
)
from townhall.workflow_store import AttemptSettlement, EventKind, HostOutcome, WorkflowJournal

OWNER = "owner"
OBJECTIVE = "hu-02-obj"
REPO = Resource(ResourceKind.REPOSITORY, "demo/app")
BRIEFS = Resource(ResourceKind.WORK_FOLDER, "briefs")
REVIEWER_CLAUDE = Participant(id="claude", name="Claude", provider="claude-code", model="claude-opus", role="core")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 16, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MockHuoClient:
    """In-memory mock of a versioned host runner (HU-01 / Huo queue)."""

    def __init__(
        self,
        host_id: str = "huo-mock",
        *,
        signals: dict[str, ProviderSignals] | None = None,
        resource_classes: dict[Resource, str] | None = None,
    ) -> None:
        self.host_id = host_id
        self.signals = dict(signals or {
            "lead-a": ProviderSignals(True, True, True, True, {"quota_percent:lead-a": 1}),
            "codex": ProviderSignals(True, True, True, True, {"quota_percent:codex": 1}),
            "claude-code": ProviderSignals(True, True, True, True, {"quota_percent:claude-code": 1}),
        })
        self.resource_classes = dict(resource_classes or {})
        self.observations: dict[AttemptKey, HostObservation] = {}
        self.submit_calls: list[AttemptKey] = []
        self.cancel_calls: list[AttemptKey] = []
        self._seq = 0

    def get_provider_signals(self, provider_id: str) -> ProviderSignals | None:
        return self.signals.get(provider_id)

    def get_resource_class(self, resource: Resource) -> str | None:
        return self.resource_classes.get(resource, "public")

    def submit_attempt(self, request: AttemptRequest, task: Task, *, gate: GateDecision | None = None) -> HostObservation:
        self.submit_calls.append(request.key)
        existing = self.observations.get(request.key)
        if existing is not None:
            return existing
        self._seq += 1
        obs = HostObservation(self.host_id, request.key, HostJobState.QUEUED, job_id=f"huo-job-{self._seq}")
        self.observations[request.key] = obs
        return obs

    def lookup_attempt(self, key: AttemptKey) -> HostObservation:
        return self.observations.get(key, HostObservation(self.host_id, key, HostJobState.ABSENT))

    def cancel_attempt(
        self, key: AttemptKey, *, request: AttemptRequest | None = None, task: Task | None = None, reason: str = "",
    ) -> HostObservation:
        self.cancel_calls.append(key)
        existing = self.observations.get(key)
        if existing is None or existing.state == HostJobState.ABSENT:
            usage = dict.fromkeys(request.reservation, 0) if request else {}
            obs = HostObservation(
                self.host_id,
                key,
                HostJobState.TERMINAL,
                job_id=None,
                settlement=AttemptSettlement(
                    key, HostOutcome.REFUSED, f"obs:cancel-{key.task_id}-{key.number}",
                    usage=usage, job_id=None, result_id=None, reason=reason or "Fenced on Stop.",
                ),
            )
            self.observations[key] = obs
            return obs
        if existing.state == HostJobState.TERMINAL:
            return existing
        obs = HostObservation(
            self.host_id,
            key,
            HostJobState.TERMINAL,
            job_id=existing.job_id,
            settlement=AttemptSettlement(
                key, HostOutcome.CANCELLED, f"obs:cancelled-{existing.job_id}",
                usage=None, job_id=existing.job_id, result_id=f"res:{existing.job_id}",
                reason=reason or "Cancelled on host.",
            ),
        )
        self.observations[key] = obs
        return obs

    def mark_running(self, key: AttemptKey) -> None:
        cur = self.observations[key]
        self.observations[key] = HostObservation(self.host_id, key, HostJobState.RUNNING, job_id=cur.job_id)

    def finish(
        self,
        key: AttemptKey,
        outcome: HostOutcome,
        *,
        evidence: HostEvidencePayload | None = None,
        usage: dict[str, int] | None = None,
        reason: str = "",
    ) -> HostObservation:
        cur = self.observations[key]
        job_id = cur.job_id
        assert job_id is not None
        res_id = f"res:{job_id}"
        settlement = AttemptSettlement(
            key, outcome, f"obs:done-{job_id}",
            usage=usage, job_id=job_id, result_id=res_id, reason=reason,
        )
        obs = HostObservation(
            self.host_id, key, HostJobState.TERMINAL, job_id=job_id, settlement=settlement, evidence=evidence,
        )
        self.observations[key] = obs
        return obs


def _bootstrap_workflow(
    tmp_path: Path,
    client: MockHuoClient,
    *,
    resource: Resource = BRIEFS,
    task: Task | None = None,
    worker_id: str = "codex",
    require_evidence_on_success: bool = False,
    reviewer=None,
):
    clock = Clock()
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=clock)
    adapter = HostRunnerAdapter(
        journal, client, worker_id=worker_id, require_evidence_on_success=require_evidence_on_success,
    )
    t_work = task or Task(
        OBJECTIVE,
        "write_summary",
        "Write Total: 12 into summary.md.",
        (Output("summary", Artifact(BRIEFS, "summary.md")),),
        (TaskCriterion("exact_total", "Confirm Total: 12 in summary.md.", "summary"),),
        capabilities=(Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md"),),
    )
    objective = Objective(
        OBJECTIVE, OWNER, "Produce verified output.",
        (Criterion("done", "Verified output exists."),),
        (resource,),
    )
    plan = Plan(
        OBJECTIVE, 1, "lead-a", 1, (t_work,),
        (CriterionOutputs("done", (TaskOutput(t_work.task_id, t_work.outputs[0].output_id),)),),
    )
    grants = tuple(dict.fromkeys(
        Capability(c.operation, c.resource, c.scope)
        for c in t_work.capabilities
    ))
    mandate = Mandate(
        OBJECTIVE, "m-1", 1, 1, OWNER, "mg-1", (clock() + timedelta(minutes=30)).isoformat(),
        BudgetLimits(4, 2, 3, 2, 2, 60, {f"quota_percent:{worker_id}": 20, "quota_percent:lead-a": 10}),
        grants,
        (
            ProviderEligibility("lead", "lead-a", ("public",)),
            ProviderEligibility("worker", worker_id, ("public",)),
        ),
    )
    journal.append(
        OBJECTIVE, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
        event_id=new_id(), actor_id=OWNER, expected_sequence=0,
    )
    coord = WorkflowCoordinator(adapter, reviewer=reviewer)
    coord.recommend_lead(OBJECTIVE, (ProviderEligibility("lead", "lead-a", ("public",)),), recommendation_id="r-1")
    coord.confirm_lead(OBJECTIVE, "r-1", owner_id=OWNER, decision_id="c-1")
    coord.install_plan(plan, actor_id="lead-a")
    gate = GateDecision("mg-1", OWNER, OBJECTIVE, 1, request_digest(mandate), (clock() + timedelta(minutes=5)).isoformat())
    coord.approve_mandate(mandate, gate, owner_id=OWNER)
    return clock, journal, adapter, coord, t_work


def test_enqueue_is_never_completion_and_work_folder_reconciles_with_ai02_reviewer(tmp_path):
    folder = tmp_path / "briefs"
    folder.mkdir()
    client = MockHuoClient()
    _, journal, adapter, _, task = _bootstrap_workflow(tmp_path, client)

    reviewer_model = CallableAdapter(lambda req: json.dumps({
        "summary": "Verified summary.md digest and content.",
        "findings": [
            {
                "criterion_id": "exact_total",
                "passed": True,
                "evidence_ids": ["ev:artifact:res:huo-job-1:1"],
                "summary": "File contains Total: 12.",
            }
        ],
    }), prompt_only=True)
    ev_bridge = EvidenceReviewerAdapter(
        EvidenceReviewer(reviewer_model),
        REVIEWER_CLAUDE,
        journal,
        adapter.build_evidence_provider(lambda _res: FileEvidenceReader(folder)),
        require_distinct_family=True,
        worker_provider="codex",
    )
    coord = WorkflowCoordinator(adapter, reviewer=ev_bridge)

    # 1. Enqueue transitions task to IN_FLIGHT — NEVER completed or accepted.
    v1 = coord.advance(OBJECTIVE)
    assert v1.state == WorkflowState.ACTIVE
    assert v1.task_states["write_summary"] == TaskState.IN_FLIGHT
    key = AttemptKey(OBJECTIVE, "write_summary", 1)
    assert v1.attempts[key].job_id == "huo-job-1"
    assert v1.attempts[key].settlement is None

    # 2. Moving host job to RUNNING and advancing again still does not complete or resubmit.
    client.mark_running(key)
    v2 = coord.advance(OBJECTIVE)
    assert v2.task_states["write_summary"] == TaskState.IN_FLIGHT
    assert client.submit_calls == [key]

    # 3. Host finishes with real artifact bytes + verified SHA-256 -> AI-02 reviewer accepts -> COMPLETED.
    content = b"Total: 12\n"
    (folder / "summary.md").write_bytes(content)
    ev_payload = HostEvidencePayload(
        result_id="res:huo-job-1",
        job_id="huo-job-1",
        key=key,
        artifacts=({"kind": "artifact", "path": "summary.md", "sha256": _sha256_bytes(content), "bytes": len(content)},),
    )
    client.finish(key, HostOutcome.SUCCEEDED, evidence=ev_payload, usage={"quota_percent:codex": 1})

    done = coord.advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.task_states["write_summary"] == TaskState.ACCEPTED
    assert ev_bridge.verdicts["res:huo-job-1"].accepted is True


def test_repo_reconciliation_validates_commit_sha_artifacts_and_checks(tmp_path):
    client = MockHuoClient()
    repo_task = Task(
        OBJECTIVE,
        "fix_rounding",
        "Fix rounding in src/app.py.",
        (Output("code", Artifact(REPO, "src/app.py")),),
        (TaskCriterion("tests_pass", "Rounding tests pass on resulting commit.", "code"),),
        capabilities=(
            Capability(Operation.READ_ARTIFACT, REPO, "src/"),
            Capability(Operation.WRITE_ARTIFACT, REPO, "src/"),
        ),
    )
    _, journal, adapter, _, _ = _bootstrap_workflow(tmp_path, client, resource=REPO, task=repo_task)

    code_bytes = b"def round1(x):\n    return round(x + 1e-9, 1)\n"
    check_text = "12 passed"
    commit_sha = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
    reader = StaticEvidenceReader(
        {
            "ev:commit:res:huo-job-1": commit_sha,
            "ev:artifact:res:huo-job-1:1": code_bytes.decode("utf-8"),
            "ev:check:res:huo-job-1:1": check_text,
        },
        expected_revision=commit_sha,
    )
    reviewer_model = CallableAdapter(lambda _: json.dumps({
        "summary": "Commit, diff, and unit-tests verified.",
        "findings": [
            {
                "criterion_id": "tests_pass",
                "passed": True,
                "evidence_ids": ["ev:commit:res:huo-job-1", "ev:artifact:res:huo-job-1:1", "ev:check:res:huo-job-1:1"],
                "summary": "Rounding tests passed on head commit.",
            }
        ],
    }), prompt_only=True)
    ev_bridge = EvidenceReviewerAdapter(
        EvidenceReviewer(reviewer_model),
        REVIEWER_CLAUDE,
        journal,
        adapter.build_evidence_provider(lambda _res: reader),
    )
    coord = WorkflowCoordinator(adapter, reviewer=ev_bridge)
    coord.advance(OBJECTIVE)

    key = AttemptKey(OBJECTIVE, "fix_rounding", 1)
    payload = HostEvidencePayload.from_host_evidence(
        result_id="res:huo-job-1",
        job_id="huo-job-1",
        key=key,
        raw_entries=[
            {"kind": "commit", "sha": commit_sha, "branch": "baton/job-1"},
            {"kind": "pull_request", "url": "https://github.com/demo/app/pull/7"},
            {"kind": "artifact", "path": "src/app.py", "sha256": _sha256_bytes(code_bytes)},
            {
                "kind": "check",
                "check_name": "unit-tests",
                "input_revision": commit_sha,
                "observed_outcome": "pass",
                "digest": _sha256_bytes(check_text.encode("utf-8")),
                "locator": "pytest",
            },
        ],
    )
    client.finish(key, HostOutcome.SUCCEEDED, evidence=payload, usage={"quota_percent:codex": 2})

    done = coord.advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.task_states["fix_rounding"] == TaskState.ACCEPTED


def test_observation_validation_rejects_version_mismatch_enqueue_settlement_and_tampered_ids():
    key = AttemptKey(OBJECTIVE, "t1", 1)
    good_settle = AttemptSettlement(key, HostOutcome.SUCCEEDED, "obs-1", job_id="j1", result_id="r1")

    with pytest.raises(HostReconciliationError, match="unsupported workflow version"):
        HostObservation("huo-mock", key, HostJobState.ABSENT, version=2)
    with pytest.raises(HostReconciliationError, match="cannot include a terminal settlement"):
        HostObservation("huo-mock", key, HostJobState.QUEUED, job_id="j1", settlement=good_settle)
    with pytest.raises(HostReconciliationError, match="does not match settlement result_id"):
        bad_ev = HostEvidencePayload(result_id="r-other", job_id="j1", key=key)
        HostObservation("huo-mock", key, HostJobState.TERMINAL, job_id="j1", settlement=good_settle, evidence=bad_ev)
    with pytest.raises(HostReconciliationError, match="Invalid commit SHA"):
        HostEvidencePayload(result_id="r1", job_id="j1", key=key, commit_sha="not-a-sha!")
    with pytest.raises(HostReconciliationError, match="Invalid artifact SHA-256"):
        HostEvidencePayload(result_id="r1", job_id="j1", key=key, artifacts=({"path": "a.txt", "sha256": "xyz"},))


@pytest.mark.parametrize("tamper_mode", [
    "lost_bound_job",
    "conflicting_job_id",
    "wrong_host_id",
    "missing_required_evidence",
])
def test_reconciliation_conflict_pauses_workflow_fail_closed(tmp_path, tamper_mode):
    client = MockHuoClient()
    _, journal, adapter, coord, _ = _bootstrap_workflow(
        tmp_path,
        client,
        require_evidence_on_success=(tamper_mode == "missing_required_evidence"),
    )
    v1 = coord.advance(OBJECTIVE)
    key = AttemptKey(OBJECTIVE, "write_summary", 1)
    assert v1.attempts[key].job_id == "huo-job-1"

    if tamper_mode == "lost_bound_job":
        client.observations.pop(key)
    elif tamper_mode == "conflicting_job_id":
        client.observations[key] = HostObservation("huo-mock", key, HostJobState.RUNNING, job_id="huo-job-999")
    elif tamper_mode == "wrong_host_id":
        client.observations[key] = HostObservation("other-host", key, HostJobState.RUNNING, job_id="huo-job-1")
    else:
        client.finish(key, HostOutcome.SUCCEEDED, evidence=None)

    paused = coord.advance(OBJECTIVE)
    assert paused.state == WorkflowState.PAUSED
    assert paused.task_states["write_summary"] == TaskState.IN_FLIGHT


def test_restart_reconciles_lost_reply_and_host_crash_retry_without_duplicate_dispatch(tmp_path):
    folder = tmp_path / "briefs"
    folder.mkdir()
    client = MockHuoClient()
    _, journal, adapter, coord, _ = _bootstrap_workflow(tmp_path, client)

    # Simulate lost reply: coordinator reserves attempt #1, host admits it, process crashes before ATTEMPT_BOUND.
    key1 = AttemptKey(OBJECTIVE, "write_summary", 1)
    # Pre-populate host with the already-admitted job before the restarted coordinator runs.
    pre_obs = HostObservation("huo-mock", key1, HostJobState.QUEUED, job_id="huo-preexisting-1")
    client.observations[key1] = pre_obs

    # Fresh adapter & coordinator after restart reconcile the preexisting job WITHOUT calling submit_attempt!
    restarted_adapter = HostRunnerAdapter(WorkflowJournal(tmp_path / "workflow.sqlite3", clock=journal.clock), client, worker_id="codex")
    restarted_coord = WorkflowCoordinator(restarted_adapter)
    v_rebound = restarted_coord.advance(OBJECTIVE)
    assert v_rebound.attempts[key1].job_id == "huo-preexisting-1"
    assert client.submit_calls == []  # Never duplicated the already-queued job!

    # Host crashes while running -> runner.recover() settles attempt #1 as FAILED -> coordinator retries as #2.
    client.finish(key1, HostOutcome.FAILED, reason="Host restarted while task was running.")
    v_retry = restarted_coord.advance(OBJECTIVE)
    key2 = AttemptKey(OBJECTIVE, "write_summary", 2)
    assert key2 in v_retry.attempts
    assert v_retry.attempts[key2].job_id == "huo-job-1"
    assert client.submit_calls == [key2]

    # Finish attempt #2 with evidence; restart AGAIN with a fresh adapter (empty in-memory cache!) and verify evidence re-fetch.
    content = b"Total: 12\n"
    (folder / "summary.md").write_bytes(content)
    ev2 = HostEvidencePayload(
        result_id="res:huo-job-1",
        job_id="huo-job-1",
        key=key2,
        artifacts=({"kind": "artifact", "path": "summary.md", "sha256": _sha256_bytes(content)},),
    )
    client.finish(key2, HostOutcome.SUCCEEDED, evidence=ev2)

    fresh_journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=journal.clock)
    fresh_adapter = HostRunnerAdapter(fresh_journal, client, worker_id="codex")
    reviewer_model = CallableAdapter(lambda _: json.dumps({
        "summary": "Verified after restart.",
        "findings": [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev:artifact:res:huo-job-1:1"], "summary": "12."}
        ],
    }), prompt_only=True)
    ev_bridge = EvidenceReviewerAdapter(
        EvidenceReviewer(reviewer_model),
        REVIEWER_CLAUDE,
        fresh_journal,
        fresh_adapter.build_evidence_provider(lambda _r: FileEvidenceReader(folder)),
    )
    done = WorkflowCoordinator(fresh_adapter, reviewer=ev_bridge).advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.task_states["write_summary"] == TaskState.ACCEPTED


def test_stop_cancels_running_job_and_fences_unseen_reservation(tmp_path):
    client = MockHuoClient()
    _, _, _, coord, _ = _bootstrap_workflow(tmp_path, client)
    coord.advance(OBJECTIVE)
    key1 = AttemptKey(OBJECTIVE, "write_summary", 1)
    client.mark_running(key1)

    coord.request_stop(OBJECTIVE, owner_id=OWNER)
    cancelled = coord.advance(OBJECTIVE)
    assert cancelled.state == WorkflowState.CANCELLED
    assert cancelled.task_states["write_summary"] == TaskState.CANCELLED
    assert client.cancel_calls == [key1]
    assert cancelled.attempts[key1].settlement.outcome == HostOutcome.CANCELLED


def test_huo_bridge_client_duck_types_policy_execution_bridge_without_importing_baton(tmp_path):
    """Verify HuoBridgeClient works with PolicyExecutionBridge's exact duck-typed surface."""
    assert "baton" not in sys.modules or "baton" not in str(Path(sys.modules["townhall.workflow_host"].__file__).read_text(encoding="utf-8"))

    @dataclass
    class FakeBridgeRecord:
        key: AttemptKey
        queue_task_id: str | None
        status: str
        outcome: HostOutcome | None = None
        observation_id: str = "obs-bridge-1"
        result_id: str | None = None
        reason: str = ""
        usage: dict[str, int] | None = None
        evidence: tuple[dict[str, Any], ...] = ()

        def to_settlement(self) -> AttemptSettlement | None:
            if self.outcome is None:
                return None
            return AttemptSettlement(
                self.key, self.outcome, self.observation_id,
                usage=self.usage, job_id=self.queue_task_id, result_id=self.result_id, reason=self.reason,
            )

    class FakePolicyBridge:
        host_id = "huo-local"

        def __init__(self) -> None:
            self.records: dict[AttemptKey, FakeBridgeRecord] = {}

        def automation_allowed(self, agent: str) -> bool:
            return agent in ("lead-a", "codex")

        def sandbox_ready(self, agent: str) -> bool:
            return True

        def quota_available(self, agent: str) -> bool:
            return True

        def cost_unit(self, agent: str) -> str:
            return f"quota_percent:{agent}"

        def resource_class(self, _res: Resource) -> str:
            return "public"

        def submit_attempt(self, request, task_spec, *, gate=None, chat_thread_id="", model="", effort=""):
            rec = FakeBridgeRecord(request.key, "queue-101", "queued")
            self.records[request.key] = rec
            return rec

        def get_attempt(self, key: AttemptKey):
            return self.records.get(key)

        def cancel_attempt(self, key: AttemptKey, *, request=None, task_spec=None, reason=""):
            rec = self.records.get(key)
            if rec is None:
                rec = FakeBridgeRecord(key, None, "refused", HostOutcome.REFUSED, reason=reason)
                self.records[key] = rec
                return rec
            rec.status = "cancelled"
            rec.outcome = HostOutcome.CANCELLED
            rec.result_id = f"result:{rec.queue_task_id}"
            rec.reason = reason
            return rec

    folder = tmp_path / "briefs"
    folder.mkdir()
    bridge = FakePolicyBridge()
    huo_client = HuoBridgeClient(bridge, default_cost_per_turn=1)
    _, journal, adapter, _, _ = _bootstrap_workflow(tmp_path, huo_client)  # type: ignore[arg-type]

    reviewer_model = CallableAdapter(lambda _: json.dumps({
        "summary": "Verified via HuoBridgeClient.",
        "findings": [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev:artifact:result:queue-101:1"], "summary": "ok"}
        ],
    }), prompt_only=True)
    ev_bridge = EvidenceReviewerAdapter(
        EvidenceReviewer(reviewer_model),
        REVIEWER_CLAUDE,
        journal,
        adapter.build_evidence_provider(lambda _r: FileEvidenceReader(folder)),
    )
    coord = WorkflowCoordinator(adapter, reviewer=ev_bridge)
    v1 = coord.advance(OBJECTIVE)
    assert v1.task_states["write_summary"] == TaskState.IN_FLIGHT

    # Complete on the mocked PolicyExecutionBridge with artifact SHA-256 evidence.
    key = AttemptKey(OBJECTIVE, "write_summary", 1)
    data = b"Total: 12\n"
    (folder / "summary.md").write_bytes(data)
    bridge.records[key] = FakeBridgeRecord(
        key,
        "queue-101",
        "succeeded",
        HostOutcome.SUCCEEDED,
        observation_id="obs-bridge-done",
        result_id="result:queue-101",
        usage={"quota_percent:codex": 1},
        evidence=({"kind": "artifact", "path": "summary.md", "sha256": _sha256_bytes(data), "bytes": len(data)},),
    )

    done = coord.advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.task_states["write_summary"] == TaskState.ACCEPTED


def test_standalone_demo_and_deliberation_keep_working(tmp_path):
    # Standalone offline workflow demo (zero Huo) stays completely functional.
    runs = run_offline_demo(tmp_path / "demo.sqlite3", scenario="folder")
    assert runs and runs[0].view.state == WorkflowState.COMPLETED

    # Existing read-only deliberation engine stays completely unaffected.
    cfg = SessionConfig(
        topic="Keep standalone deliberation read-only",
        participants=[
            Participant(id="p1", name="Alpha", provider="claude-code", model="m1", role="core"),
            Participant(id="p2", name="Beta", provider="codex", model="m2", role="core"),
        ],
        mode="council",
        debate_rounds=1,
    )
    rec = TownHallEngine(DemoAdapter()).run(cfg)
    assert rec.status == "completed" and rec.conclusion is not None


def test_stop_fences_unseen_reserved_attempt_and_refuses_silent_close_on_conflict(tmp_path):
    client = MockHuoClient()
    _, journal, adapter, coord, _ = _bootstrap_workflow(tmp_path, client)
    view = journal.load(OBJECTIVE)
    # Manually reserve attempt #1 in the journal before host has seen it (simulates crash before delivery).
    key1 = AttemptKey(OBJECTIVE, "write_summary", 1)
    req = AttemptRequest(key1, 1, 1, 1, client.host_id, "codex", {"quota_percent:codex": 2})
    journal.append(
        OBJECTIVE, EventKind.TASK_STATE_CHANGED, {"task_id": "write_summary", "state": TaskState.READY},
        event_id=new_id(), actor_id="coordinator", expected_sequence=view.sequence, reason="Ready.",
    )
    view = journal.load(OBJECTIVE)
    journal.append(
        OBJECTIVE, EventKind.ATTEMPT_RESERVED, asdict(req),
        event_id=new_id(), actor_id="coordinator", expected_sequence=view.sequence, reason="Reserved.",
    )

    coord.request_stop(OBJECTIVE, owner_id=OWNER)
    cancelled = coord.advance(OBJECTIVE)
    assert cancelled.state == WorkflowState.CANCELLED
    assert client.submit_calls == []
    assert client.cancel_calls == [key1]
    assert cancelled.attempts[key1].settlement.outcome == HostOutcome.REFUSED
    assert cancelled.attempts[key1].settlement.job_id is None

    # During STOPPING, a host returning a conflicting job ID raises instead of closing silently as CANCELLED.
    client2 = MockHuoClient()
    _, _, _, coord2, _ = _bootstrap_workflow(tmp_path / "conflict_stop", client2)
    coord2.advance(OBJECTIVE)
    client2.observations[key1] = HostObservation("huo-mock", key1, HostJobState.RUNNING, job_id="huo-other-job")
    coord2.request_stop(OBJECTIVE, owner_id=OWNER)
    with pytest.raises(HostReconciliationError, match="conflicting with bound job_id"):
        coord2.advance(OBJECTIVE)


def test_host_adapter_lead_denial_and_quote_fail_closed_on_unknown_signals(tmp_path):
    bad_client = MockHuoClient(
        signals={
            "lead-a": ProviderSignals(automation=True, ready=True, isolated=True, quota_available=None, cost_per_turn={"quota_percent:lead-a": 1}),
            "codex": ProviderSignals(automation=True, ready=True, isolated=False, quota_available=True, cost_per_turn={"quota_percent:codex": 1}),
        }
    )
    journal = WorkflowJournal(tmp_path / "failclosed.sqlite3", clock=Clock())
    adapter = HostRunnerAdapter(journal, bad_client, worker_id="codex")
    obj = Objective(OBJECTIVE, OWNER, "Goal", (Criterion("c1", "Done"),), (BRIEFS,))
    denial = adapter.lead_denial("lead-a", obj, candidate=ProviderEligibility("lead", "lead-a", ("public",)))
    assert denial is not None and "quota" in denial.lower()

    task = Task(
        OBJECTIVE, "t1", "Work",
        (Output("s", Artifact(BRIEFS, "summary.md")),),
        (TaskCriterion("c1", "Verify", "s"),),
        capabilities=(Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md"),),
    )
    mandate = Mandate(
        OBJECTIVE, "m-1", 1, 1, OWNER, "mg-1", (Clock()() + timedelta(minutes=30)).isoformat(),
        BudgetLimits(4, 2, 3, 2, 2, 60, {"quota_percent:codex": 20}),
        (Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md"),),
        (ProviderEligibility("worker", "codex", ("public",)),),
    )
    with pytest.raises(ValueError, match="isolation"):
        adapter.quote(mandate, task)

