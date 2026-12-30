import hashlib
import json
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

import pytest

from townhall.adapter import CallableAdapter, DemoAdapter
from townhall.models import Participant, TurnRequest, TurnResult
from townhall.prompts import MAX_COMBINED_PROMPT_CHARS
from townhall.store import TownHallStore
from townhall.workflow import (
    Artifact,
    AttemptKey,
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
from townhall.workflow_review import (
    CriterionFinding,
    EvidenceItem,
    EvidenceKind,
    EvidenceReviewer,
    EvidenceReviewerAdapter,
    FileEvidenceReader,
    FindingStatus,
    ResolvedEvidence,
    ReviewVerdict,
    StaticEvidenceReader,
    _render_evidence,
    record_review_verdict,
)
from townhall.workflow_store import EventKind, HostOutcome, WorkflowJournal

OWNER = "owner"
OBJECTIVE = "ai-02-review"
REPO = Resource(ResourceKind.REPOSITORY, "demo")
BRIEFS = Resource(ResourceKind.WORK_FOLDER, "briefs")

REVIEWER_CLAUDE = Participant(id="claude", name="Claude", provider="claude-code", model="claude-opus", role="core")
REVIEWER_CODEX = Participant(id="codex", name="Codex", provider="codex", model="gpt-5.6-astra", role="core")
REVIEWER_GEMINI = Participant(id="gemini", name="Gemini", provider="gemini", model="gemini-4-neon", role="core")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _setup_single_task_workflow(tmp_path):
    clock = Clock()
    journal = WorkflowJournal(tmp_path / "workflow.sqlite3", clock=clock)
    host = FakeHost(journal, providers={"lead-a": FakeProvider()})
    objective = Objective(
        OBJECTIVE,
        OWNER,
        "Compute total in summary.md.",
        (Criterion("brief_ready", "Total matches counts.csv."),),
        (BRIEFS,),
    )
    t_summary = Task(
        OBJECTIVE,
        "write_summary",
        "Write Total: 12 into summary.md.",
        (Output("summary", Artifact(BRIEFS, "summary.md")),),
        (
            TaskCriterion("exact_total", "Confirm Total: 12 in summary.md.", "summary"),
            TaskCriterion("no_extra_noise", "Confirm summary is concise.", "summary"),
        ),
        capabilities=(Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md"),),
    )
    plan = Plan(
        OBJECTIVE, 1, "lead-a", 1, (t_summary,),
        (CriterionOutputs("brief_ready", (TaskOutput("write_summary", "summary"),)),),
    )
    mandate = Mandate(
        OBJECTIVE, "m-1", 1, 1, OWNER, "mg-1", (clock() + timedelta(minutes=30)).isoformat(),
        BudgetLimits(3, 2, 2, 1, 2, 60, {"fake_units": 10}),
        (Capability(Operation.WRITE_ARTIFACT, BRIEFS, "summary.md"),),
        (
            ProviderEligibility("lead", "lead-a", ("public",)),
            ProviderEligibility("worker", FakeHost.worker_id, ("public",)),
        ),
    )
    journal.append(OBJECTIVE, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
                   event_id=new_id(), actor_id=OWNER, expected_sequence=0)
    coordinator = WorkflowCoordinator(host)
    coordinator.recommend_lead(OBJECTIVE, (ProviderEligibility("lead", "lead-a", ("public",)),), recommendation_id="r-1")
    coordinator.confirm_lead(OBJECTIVE, "r-1", owner_id=OWNER, decision_id="c-1")
    coordinator.install_plan(plan, actor_id="lead-a")
    gate = GateDecision("mg-1", OWNER, OBJECTIVE, 1, request_digest(mandate), (clock() + timedelta(minutes=5)).isoformat())
    coordinator.approve_mandate(mandate, gate, owner_id=OWNER)
    coordinator.advance(OBJECTIVE)
    attempt_key = AttemptKey(OBJECTIVE, "write_summary", 1)
    host.finish(attempt_key, HostOutcome.SUCCEEDED, usage={"fake_units": 0})
    # Reconcile host settlement so task enters REVIEWING without accepting yet.
    journal.append(
        OBJECTIVE, EventKind.ATTEMPT_SETTLED, asdict(host.lookup(attempt_key)),
        event_id=new_id(), actor_id="coordinator", expected_sequence=journal.load(OBJECTIVE).sequence,
    )
    view = journal.load(OBJECTIVE)
    return journal, host, objective, plan, mandate, t_summary, view.attempts[attempt_key]


def test_evidence_reviewer_accepts_verified_file_evidence_and_records_verdict(tmp_path):
    journal, host, _, _, _, task, attempt = _setup_single_task_workflow(tmp_path)
    folder = tmp_path / "briefs"
    folder.mkdir()
    content = "Total: 12\n"
    (folder / "summary.md").write_bytes(content.encode("utf-8"))

    ev = EvidenceItem(
        "ev-summary", EvidenceKind.ARTIFACT, "summary.md", _sha256(content),
        producer_id="fake-host", resource=BRIEFS, attempt_key=attempt.request.key,
    )
    reader = FileEvidenceReader(folder)
    adapter = CallableAdapter(lambda _: json.dumps({
        "summary": "Verified summary.md digest and content.",
        "disagreements": [],
        "findings": [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev-summary"], "summary": "Total is 12."},
            {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": ["ev-summary"], "summary": "One line."},
        ],
    }), prompt_only=True)
    reviewer = EvidenceReviewer(adapter)

    bridge = EvidenceReviewerAdapter(reviewer, REVIEWER_CLAUDE, journal, lambda _t, _a: ((ev,), reader))
    coordinator = WorkflowCoordinator(host, reviewer=bridge)
    done = coordinator.advance(OBJECTIVE)
    assert done.state == WorkflowState.COMPLETED
    assert done.task_states["write_summary"] == TaskState.ACCEPTED

    verdict = bridge.verdicts[attempt.settlement.result_id]
    assert verdict.accepted is True
    assert all(f.passed for f in verdict.findings)
    event = record_review_verdict(journal, verdict)
    assert event.kind == EventKind.NOTE
    assert event.payload["review_verdict"]["accepted"] is True
    assert event.cause_id == attempt.settlement.result_id


@pytest.mark.parametrize("scenario", [
    "no_evidence",
    "stale_check_base_revision",
    "digest_mismatch",
    "unresolvable_missing_file",
    "path_escape",
    "wrong_attempt_key",
    "failed_check_outcome",
])
def test_false_success_evidence_cases_always_reject(tmp_path, scenario):
    _, _, _, _, _, task, attempt = _setup_single_task_workflow(tmp_path)
    folder = tmp_path / "briefs"
    folder.mkdir()
    (folder / "summary.md").write_bytes(b"Total: 13\n")

    # Even a gullible reviewer that always tries to approve cannot override unusable evidence.
    gullible = EvidenceReviewer(CallableAdapter(lambda _: json.dumps({
        "summary": "Looks fine!",
        "findings": [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev-1"], "summary": "ok"},
            {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": ["ev-1"], "summary": "ok"},
        ],
    }), prompt_only=True))

    if scenario == "no_evidence":
        items, reader, expected_status = (), StaticEvidenceReader({}), FindingStatus.MISSING_EVIDENCE
    elif scenario == "stale_check_base_revision":
        ev = EvidenceItem(
            "ev-1", EvidenceKind.CHECK, "rounding-tests", _sha256("pass"),
            producer_id="host", resource=REPO, attempt_key=attempt.request.key,
            check_name="unit-tests", input_revision="base-sha", observed_outcome="pass",
        )
        items = (ev,)
        reader = StaticEvidenceReader({"ev-1": "pass"}, expected_revision="head-sha")
        expected_status = FindingStatus.STALE_EVIDENCE
    elif scenario == "digest_mismatch":
        ev = EvidenceItem(
            "ev-1", EvidenceKind.ARTIFACT, "summary.md", _sha256("Total: 12\n"),
            producer_id="host", resource=BRIEFS, attempt_key=attempt.request.key,
        )
        items, reader, expected_status = (ev,), FileEvidenceReader(folder), FindingStatus.CONTRADICTORY_EVIDENCE
    elif scenario == "unresolvable_missing_file":
        ev = EvidenceItem(
            "ev-1", EvidenceKind.ARTIFACT, "missing.md", _sha256("Total: 12\n"),
            producer_id="host", resource=BRIEFS, attempt_key=attempt.request.key,
        )
        items, reader, expected_status = (ev,), FileEvidenceReader(folder), FindingStatus.UNRESOLVABLE_EVIDENCE
    elif scenario == "path_escape":
        ev = EvidenceItem(
            "ev-1", EvidenceKind.ARTIFACT, "../escape.txt", _sha256("x"),
            producer_id="host", resource=BRIEFS, attempt_key=attempt.request.key,
        )
        items, reader, expected_status = (ev,), FileEvidenceReader(folder), FindingStatus.UNRESOLVABLE_EVIDENCE
    elif scenario == "wrong_attempt_key":
        ev = EvidenceItem(
            "ev-1", EvidenceKind.ARTIFACT, "summary.md", _sha256("Total: 13\n"),
            producer_id="host", resource=BRIEFS, attempt_key=AttemptKey(OBJECTIVE, "write_summary", 2),
        )
        items, reader, expected_status = (ev,), FileEvidenceReader(folder), FindingStatus.STALE_EVIDENCE
    else:
        ev = EvidenceItem(
            "ev-1", EvidenceKind.CHECK, "unit-tests", _sha256("1 failed"),
            producer_id="host", resource=REPO, attempt_key=attempt.request.key,
            check_name="unit-tests", input_revision="head-sha", observed_outcome="fail",
        )
        items = (ev,)
        reader = StaticEvidenceReader({"ev-1": "1 failed"}, expected_revision="head-sha")
        expected_status = FindingStatus.FAILED

    verdict = gullible.review_result(REVIEWER_CLAUDE, task, attempt, items, reader=reader)
    assert verdict.accepted is False
    assert all(f.status == expected_status for f in verdict.findings)


@pytest.mark.parametrize(("findings_payload", "expected_statuses"), [
    # Model cites no evidence for exact_total despite usable evidence existing.
    (
        [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": [], "summary": "Trust worker."},
            {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": ["ev-ok"], "summary": "Short."},
        ],
        {FindingStatus.MISSING_EVIDENCE, FindingStatus.PASSED},
    ),
    # Model invents a nonexistent evidence ID.
    (
        [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev-fake"], "summary": "Claimed."},
            {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": ["ev-ok"], "summary": "Short."},
        ],
        {FindingStatus.UNRESOLVABLE_EVIDENCE, FindingStatus.PASSED},
    ),
    # Model cites a stale item alongside a usable item.
    (
        [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev-stale"], "summary": "Old check."},
            {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": ["ev-ok"], "summary": "Short."},
        ],
        {FindingStatus.STALE_EVIDENCE, FindingStatus.PASSED},
    ),
    # Model omits a required criterion completely.
    (
        [
            {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev-ok"], "summary": "Total ok."},
        ],
        {FindingStatus.PASSED, FindingStatus.MISSING_EVIDENCE},
    ),
])
def test_reviewer_cannot_rubber_stamp_missing_or_unusable_citations(tmp_path, findings_payload, expected_statuses):
    _, _, _, _, _, task, attempt = _setup_single_task_workflow(tmp_path)
    ev_ok = EvidenceItem("ev-ok", EvidenceKind.ARTIFACT, "summary.md", _sha256("Total: 12\n"), "host", BRIEFS, attempt.request.key)
    ev_stale = EvidenceItem(
        "ev-stale", EvidenceKind.CHECK, "tests", _sha256("pass"), "host", BRIEFS, attempt.request.key,
        check_name="unit-tests", input_revision="base", observed_outcome="pass",
    )
    reader = StaticEvidenceReader({
        "ev-ok": ResolvedEvidence(ev_ok, content="Total: 12\n", verified_digest=True),
        "ev-stale": ResolvedEvidence(ev_stale, content="pass", verified_digest=True, expected_revision="head"),
    })
    reviewer = EvidenceReviewer(CallableAdapter(lambda _: json.dumps({"summary": "Done.", "findings": findings_payload}), prompt_only=True))
    verdict = reviewer.review_result(REVIEWER_CLAUDE, task, attempt, (ev_ok, ev_stale), reader=reader)
    assert verdict.accepted is False
    assert {f.status for f in verdict.findings} == expected_statuses


@pytest.mark.parametrize("failure_mode", [
    "provider_error",
    "empty_output",
    "bad_json",
    "exception",
    "filesystem_capable_transport",
])
def test_reviewer_failure_always_fails_closed(tmp_path, failure_mode):
    _, _, _, _, _, task, attempt = _setup_single_task_workflow(tmp_path)
    ev_ok = EvidenceItem("ev-ok", EvidenceKind.ARTIFACT, "summary.md", _sha256("Total: 12\n"), "host", BRIEFS, attempt.request.key)
    reader = StaticEvidenceReader({"ev-ok": "Total: 12\n"})
    workspace = ""
    participant = REVIEWER_CLAUDE

    if failure_mode == "provider_error":
        class ErrAdapter:
            prompt_only = True

            def run_turn(self, req: TurnRequest) -> TurnResult:
                return TurnResult(req.participant.id, req.participant.name, req.participant.model, req.phase, 1, "", error="CLI timeout")
        adapter = ErrAdapter()
    elif failure_mode == "empty_output":
        adapter = CallableAdapter(lambda _: "   ", prompt_only=True)
    elif failure_mode == "bad_json":
        adapter = CallableAdapter(lambda _: "I think it looks great!", prompt_only=True)
    elif failure_mode == "exception":
        class BoomAdapter:
            prompt_only = True

            def run_turn(self, req: TurnRequest) -> TurnResult:
                raise OSError("broken pipe")
        adapter = BoomAdapter()
    else:
        plain_dir = tmp_path / "plain_folder"
        plain_dir.mkdir()
        workspace = str(plain_dir)
        participant = REVIEWER_GEMINI
        adapter = CallableAdapter(lambda _: pytest.fail("unconfined provider launched"), prompt_only=False)

    verdict = EvidenceReviewer(adapter).review_result(participant, task, attempt, (ev_ok,), reader=reader, workspace=workspace)
    assert verdict.accepted is False
    assert all(f.status == FindingStatus.REVIEWER_ERROR for f in verdict.findings)


def test_reviewer_independence_and_verdict_invariants(tmp_path):
    _, _, objective, plan, _, task, attempt = _setup_single_task_workflow(tmp_path)
    same_actor = Participant(id=FakeHost.worker_id, name="Worker", provider="codex", model="m", role="core")
    reviewer = EvidenceReviewer(CallableAdapter(lambda _: "{}", prompt_only=True))

    with pytest.raises(ValueError, match="different actor"):
        reviewer.review_result(same_actor, task, attempt, (), reader=StaticEvidenceReader({}))

    with pytest.raises(ValueError, match="must differ from worker provider"):
        reviewer.review_result(
            REVIEWER_CODEX, task, attempt, (), reader=StaticEvidenceReader({}),
            require_distinct_family=True, worker_provider="codex",
        )

    same_proposer = Participant(id="lead-a", name="Lead A", provider="claude-code", model="m", role="core")
    with pytest.raises(ValueError, match="independent of proposer"):
        reviewer.review_plan(same_proposer, objective, plan)

    with pytest.raises(ValueError, match="every criterion finding to pass"):
        ReviewVerdict(
            "v1", OBJECTIVE, "result", "res-1", "claude", True,
            (CriterionFinding("c1", FindingStatus.FAILED, (), "failed"),),
        )


def test_plan_review_records_disagreements_and_fails_closed_on_error(tmp_path):
    journal, _, objective, plan, mandate, _, _ = _setup_single_task_workflow(tmp_path)
    adapter = CallableAdapter(lambda _: json.dumps({
        "summary": "Plan satisfies coverage with one minor caution.",
        "disagreements": ["Consider adding an explicit CSV header check."],
        "findings": [
            {
                "criterion_id": "brief_ready",
                "passed": True,
                "evidence_ids": ["write_summary"],
                "summary": "write_summary produces summary.md.",
                "disagreement": "Header validation is implicit.",
            }
        ],
    }), prompt_only=True)
    verdict = EvidenceReviewer(adapter).review_plan(REVIEWER_CODEX, objective, plan, mandate=mandate)
    assert verdict.accepted is True
    assert len(verdict.disagreements) == 2
    ev = record_review_verdict(journal, verdict)
    assert ev.payload["review_verdict"]["disagreements"] == list(verdict.disagreements)

    broken = EvidenceReviewer(CallableAdapter(lambda _: "not json", prompt_only=True)).review_plan(REVIEWER_CODEX, objective, plan)
    assert broken.accepted is False
    assert broken.findings[0].status == FindingStatus.REVIEWER_ERROR


def test_council_bridge_persists_session_records_disagreements_and_requires_task_evidence(tmp_path):
    journal, _, _, _, _, task, attempt = _setup_single_task_workflow(tmp_path)
    store = TownHallStore(tmp_path / "workflow.sqlite3")
    ev_summary = EvidenceItem(
        "ev-summary", EvidenceKind.ARTIFACT, "summary.md", _sha256("Total: 12\n"),
        producer_id="fake-host", resource=BRIEFS, attempt_key=attempt.request.key,
    )
    reader = StaticEvidenceReader({"ev-summary": "Total: 12\n"})
    demo = DemoAdapter()

    def council_and_verdict(req: TurnRequest) -> str:
        assert req.workspace == ""
        if req.phase == "review_result":
            return json.dumps({
                "summary": "Council verified summary.md with one dissent noted.",
                "disagreements": ["Prefer adding input row count in footer."],
                "findings": [
                    {"criterion_id": "exact_total", "passed": True, "evidence_ids": ["ev-summary"], "summary": "Total 12 verified."},
                    {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": ["ev-summary"], "summary": "Concise."},
                ],
            })
        return demo.run_turn(req).content

    reviewer = EvidenceReviewer(CallableAdapter(council_and_verdict, prompt_only=True))
    verdict, session = reviewer.review_result_with_council(
        (REVIEWER_CLAUDE, REVIEWER_CODEX),
        REVIEWER_CLAUDE,
        task,
        attempt,
        (ev_summary,),
        reader=reader,
        workspace=str(tmp_path),
        store=store,
    )
    assert session is not None and session.status == "completed"
    assert store.get(session.id) is not None
    assert verdict.council_session_id == session.id
    assert verdict.accepted is True
    assert len(verdict.disagreements) >= 2  # Includes DemoAdapter council disagreement + reviewer dissent.

    note = record_review_verdict(journal, verdict)
    assert note.payload["review_verdict"]["council_session_id"] == session.id

    # With reject_on_disagreement=True, recorded council dissent rejects acceptance.
    strict_verdict, _ = reviewer.review_result_with_council(
        (REVIEWER_CLAUDE, REVIEWER_CODEX),
        REVIEWER_CLAUDE,
        task,
        attempt,
        (ev_summary,),
        reader=reader,
        reject_on_disagreement=True,
    )
    assert strict_verdict.accepted is False
    assert strict_verdict.disagreements

    # Council citing only itself (no host-resolved task evidence) cannot accept the result.
    def council_only_citation(req: TurnRequest) -> str:
        if req.phase == "review_result":
            # Extract the council:<id> evidence ID from the prompt and cite ONLY it.
            marker = '"evidence_id": "council:'
            idx = req.user_prompt.find(marker)
            cid = req.user_prompt[idx + len('"evidence_id": "') :].split('"', 1)[0]
            return json.dumps({
                "summary": "Council agreed without citing task evidence.",
                "findings": [
                    {"criterion_id": "exact_total", "passed": True, "evidence_ids": [cid], "summary": "Council agrees."},
                    {"criterion_id": "no_extra_noise", "passed": True, "evidence_ids": [cid], "summary": "Council agrees."},
                ],
            })
        return demo.run_turn(req).content

    rubber_stamp_verdict, _ = EvidenceReviewer(CallableAdapter(council_only_citation, prompt_only=True)).review_result_with_council(
        (REVIEWER_CLAUDE, REVIEWER_CODEX),
        REVIEWER_CLAUDE,
        task,
        attempt,
        (ev_summary,),
        reader=reader,
    )
    assert rubber_stamp_verdict.accepted is False
    assert all(f.status == FindingStatus.MISSING_EVIDENCE for f in rubber_stamp_verdict.findings)


def _evidence(attempt, **contents):
    items = [
        EvidenceItem(name, EvidenceKind.ARTIFACT, f"{name}.md", _sha256(text), producer_id="fake-host",
                     resource=BRIEFS, attempt_key=attempt.request.key)
        for name, text in contents.items()
    ]
    reader = StaticEvidenceReader({i.evidence_id: ResolvedEvidence(i, content=contents[i.evidence_id]) for i in items})
    return items, reader


def _approve_everything(seen, *cited):
    def reply(req: TurnRequest) -> str:
        seen.append(req)
        if req.phase != "review_result":
            return DemoAdapter().run_turn(req).content
        return json.dumps({"summary": "Fine.", "findings": [
            {"criterion_id": c, "passed": True, "evidence_ids": list(cited), "summary": "ok"}
            for c in ("exact_total", "no_extra_noise")
        ]})
    return EvidenceReviewer(CallableAdapter(reply, prompt_only=True))


def test_a_reviewer_cannot_approve_evidence_that_was_cut(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    log = "ok line\n" * 5000 + "FATAL: the total is wrong\n"
    items, reader = _evidence(attempt, log=log, summary="Total: 12")

    seen: list[TurnRequest] = []
    verdict = _approve_everything(seen, "log").review_result(REVIEWER_CODEX, task, attempt, items, reader=reader)
    assert verdict.accepted is False
    assert all(f.status == FindingStatus.MISSING_EVIDENCE and "was cut to fit" in f.summary for f in verdict.findings)
    prompt = seen[0].user_prompt
    assert "Total: 12" in prompt, "a large file must not push another one out of sight"
    assert '"truncated": true' in prompt and "FATAL" not in prompt
    assert len(seen[0].system_prompt) + len(prompt) <= MAX_COMBINED_PROMPT_CHARS

    # The item that was shown whole is still enough on its own.
    assert _approve_everything([], "summary").review_result(
        REVIEWER_CODEX, task, attempt, items, reader=reader).accepted is True


def test_evidence_that_fits_is_shown_whole_up_to_the_prompt_limit(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, log="x" * 12000 + " END-A", notes="y" * 3000 + " END-B")
    seen: list[TurnRequest] = []
    verdict = _approve_everything(seen, "log", "notes").review_result(REVIEWER_CODEX, task, attempt, items, reader=reader)
    assert verdict.accepted is True
    assert "END-A" in seen[0].user_prompt and "END-B" in seen[0].user_prompt


def test_long_evidence_is_shown_whole_to_an_adapter_with_room(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, log="ok line\n" * 5000 + "Total: 12 END-LOG", notes="y" * 9000 + " END-NOTES")
    seen: list[TurnRequest] = []
    engine = _approve_everything(seen, "log", "notes")
    engine._adapters.max_prompt_chars = 200_000
    assert engine.review_result(REVIEWER_CODEX, task, attempt, items, reader=reader).accepted is True
    engine.review_result_with_council(
        (REVIEWER_CLAUDE, REVIEWER_CODEX), REVIEWER_CLAUDE, task, attempt, items, reader=reader)
    assert len(seen) > 4 and all("END-LOG" in t.user_prompt and "END-NOTES" in t.user_prompt for t in seen)


@pytest.mark.parametrize("cut_by_host", [False, True])
def test_no_model_is_called_when_no_evidence_can_be_shown_whole(tmp_path, cut_by_host):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, log="Total: 12" if cut_by_host else "z" * 40000)
    if cut_by_host:
        reader = StaticEvidenceReader({"log": ResolvedEvidence(items[0], content="Total: 12", truncated=True)})
    seen: list[TurnRequest] = []
    verdict = _approve_everything(seen, "log").review_result(REVIEWER_CODEX, task, attempt, items, reader=reader)
    assert verdict.accepted is False and seen == []
    assert "Split it into smaller items" in verdict.summary


def test_a_council_sees_which_evidence_was_cut(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, log="ok line\n" * 5000, summary="Total: 12")
    seen: list[TurnRequest] = []
    council = (REVIEWER_CLAUDE, REVIEWER_CODEX), REVIEWER_CLAUDE, task, attempt
    accepted, _ = _approve_everything(seen, "summary").review_result_with_council(*council, items, reader=reader)
    assert accepted.accepted is True
    opening = next(r for r in seen if r.phase == "independent").user_prompt
    assert '"truncated": true' in opening and "Total: 12" in opening
    assert "exact_total: Confirm Total: 12" in opening
    assert all(len(r.system_prompt) + len(r.user_prompt) <= MAX_COMBINED_PROMPT_CHARS for r in seen)

    # The moderator sees 12,000 characters whole at the end, but the council that debated them did not.
    items, reader = _evidence(attempt, log="x" * 12000, summary="Total: 12")
    refused, _ = _approve_everything([], "log").review_result_with_council(*council, items, reader=reader)
    assert refused.accepted is False
    assert all(f.status == FindingStatus.MISSING_EVIDENCE and "did not see log whole" in f.summary
               for f in refused.findings)

    # With nothing whole to discuss there is no debate to pay for.
    items, reader = _evidence(attempt, log="x" * 40000)
    calls: list[TurnRequest] = []
    empty, session = _approve_everything(calls, "log").review_result_with_council(*council, items, reader=reader)
    assert empty.accepted is False and session is None and calls == []


def test_a_council_is_told_which_evidence_is_unusable(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, _ = _evidence(attempt, summary="Total: 12", old="Total: 9")
    reader = StaticEvidenceReader({
        "summary": "Total: 12", "old": ResolvedEvidence(items[1], content="Total: 9", stale=True)})
    seen: list[TurnRequest] = []
    _approve_everything(seen, "summary").review_result_with_council(
        (REVIEWER_CLAUDE, REVIEWER_CODEX), REVIEWER_CLAUDE, task, attempt, items, reader=reader)
    for turn in seen:
        assert '"status": "stale_evidence"' in turn.user_prompt and "Total: 9" not in turn.user_prompt


@pytest.mark.parametrize("broken", ["synthesis", "debate"])
def test_a_council_that_did_not_finish_cannot_approve(tmp_path, broken):
    """A report without JSON hides its disagreements, and a missing reply hides an objection."""
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, summary="Total: 12")
    seen: list[TurnRequest] = []
    approve = _approve_everything(seen, "summary")._adapters

    class Broken:
        prompt_only = True

        def run_turn(self, request):
            result = approve.run_turn(request)
            if request.phase != broken or request.participant.id != REVIEWER_CLAUDE.id:
                return result
            if broken == "synthesis":
                return replace(result, content="Codex objects: the total is wrong. We could not agree.")
            return replace(result, content="", error="provider failed")

    verdict, session = EvidenceReviewer(Broken()).review_result_with_council(
        (REVIEWER_CLAUDE, REVIEWER_CODEX), REVIEWER_CLAUDE, task, attempt, items, reader=reader,
        reject_on_disagreement=True)
    assert session.status == "completed" and verdict.council_session_id == session.id
    assert verdict.accepted is False
    assert all(f.status == FindingStatus.REVIEWER_ERROR for f in verdict.findings)
    assert not any(turn.phase == "review_result" for turn in seen)


def test_a_file_longer_than_the_reader_limit_cannot_prove_anything(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    text = "Total: 12\n" + "." * 200 + "\nTotal: 13\n"
    (tmp_path / "log.md").write_bytes(text.encode())
    items, _ = _evidence(attempt, log=text)
    review = _approve_everything([], "log").review_result
    assert review(REVIEWER_CODEX, task, attempt, items, reader=FileEvidenceReader(tmp_path)).accepted is True
    cut = review(REVIEWER_CODEX, task, attempt, items, reader=FileEvidenceReader(tmp_path, max_bytes=100))
    assert cut.accepted is False and cut.findings[0].status == FindingStatus.MISSING_EVIDENCE


def test_two_items_with_the_same_id_prove_nothing(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, log="Total: 12", summary="Total: 12")
    repeated = [*items, replace(items[0], evidence_id=" log ", locator="other.md")]
    verdict = _approve_everything([], "log").review_result(REVIEWER_CODEX, task, attempt, repeated, reader=reader)
    assert {f.status for f in verdict.findings} == {FindingStatus.CONTRADICTORY_EVIDENCE}
    assert _approve_everything([], "summary").review_result(
        REVIEWER_CODEX, task, attempt, repeated, reader=reader).accepted is True

    # Spaces around an ID are not part of it, because the reviewer's citation loses them.
    spaced = [replace(items[0], evidence_id=" log ")]
    reader = StaticEvidenceReader({" log ": "Total: 12"})
    assert _approve_everything([], "log").review_result(
        REVIEWER_CODEX, task, attempt, spaced, reader=reader).accepted is True


def test_a_criterion_judged_twice_is_refused(tmp_path):
    *_, task, attempt = _setup_single_task_workflow(tmp_path)
    items, reader = _evidence(attempt, summary="Total: 12")
    rows = [{"criterion_id": c, "passed": ok, "evidence_ids": ["summary"], "summary": "x"}
            for c, ok in (("exact_total", False), ("no_extra_noise", True), ("exact_total", True))]
    reviewer = EvidenceReviewer(CallableAdapter(lambda _: json.dumps({"findings": rows}), prompt_only=True))
    verdict = reviewer.review_result(REVIEWER_CODEX, task, attempt, items, reader=reader)
    assert verdict.accepted is False and "more than one finding" in verdict.summary


def test_rendered_evidence_fits_and_names_what_was_left_out(tmp_path):
    *_, attempt = _setup_single_task_workflow(tmp_path)
    items, _ = _evidence(attempt, **{f"item{n:03}": "x" for n in range(200)})
    crowd = {i.evidence_id: ResolvedEvidence(i, content="x") for i in items}
    text, cut = _render_evidence(crowd, 20_000)
    assert len(text) <= 20_000 and cut
    note = json.loads(text.splitlines()[-1])
    shown = {json.loads(line)["evidence_id"] for line in text.splitlines()[:-1]}
    assert note["omitted_count"] == len(crowd) - len(shown) and set(note["omitted_evidence"]) <= cut

    # Quotes and line breaks take twice the room, and long names count too.
    check = EvidenceItem("tests", EvidenceKind.CHECK, "ci/" + "p" * 300, "d", producer_id="host",
                         check_name="pytest", input_revision="r1", observed_outcome="pass")
    mixed = {"quotes": ResolvedEvidence(replace(items[0], evidence_id="quotes"), content='"\n' * 40_000),
             "tests": ResolvedEvidence(check, content="ok")}
    text, cut = _render_evidence(mixed, 5000)
    lines = [json.loads(line) for line in text.splitlines()]
    assert len(text) <= 5000 and cut == {"quotes"}
    assert len(lines[0]["content"]) > 1000 and lines[0]["truncated"] is True
    assert lines[1]["check_name"] == "pytest" and lines[1]["truncated"] is False


def test_a_plan_too_long_to_show_whole_is_not_reviewed(tmp_path):
    _, _, objective, plan, *_ = _setup_single_task_workflow(tmp_path)
    huge = replace(plan, tasks=(replace(plan.tasks[0], instruction="Write it. " * 4000),))
    calls = []
    verdict = EvidenceReviewer(CallableAdapter(lambda r: calls.append(r) or "{}", prompt_only=True)).review_plan(
        REVIEWER_CODEX, objective, huge)
    assert verdict.accepted is False and calls == []
    assert "does not fit" in verdict.summary
