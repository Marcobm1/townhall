import json
from datetime import UTC, datetime, timedelta

import pytest

from townhall.adapter import CallableAdapter
from townhall.cli import main
from townhall.models import Participant, TurnRequest
from townhall.workflow import Capability, Criterion, Objective, Operation, Resource, ResourceKind
from townhall.workflow_lead import ReadOnlyLeadAdapter
from townhall.workflow_pilot import model_family, run_readonly_pilot, write_pilot_outputs
from townhall.workflow_store import EventKind, WorkflowJournal

REPO = Resource(ResourceKind.REPOSITORY, "demo")
GRANTS = (Capability(Operation.READ_ARTIFACT, REPO, "docs/"),)
CLAUDE = Participant(id="claude", name="Claude", provider="claude-code", model="sonnet")
CODEX = Participant(id="codex", name="Codex", provider="codex", model="gpt-6-luna")


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 13, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def _objective(oid: str = "pilot-test") -> Objective:
    return Objective(oid, "owner", "Review docs/ for stale claims.", (Criterion("findings", "Cite files."),), (REPO,))


def _plan(scope: str = "docs/guide.md", operation: str = "read_artifact") -> str:
    return json.dumps({
        "rationale": "One read task is enough.",
        "tasks": [{
            "task_id": "read_docs",
            "instruction": "Read the guide and list stale claims.",
            "depends_on": [],
            "inputs": [],
            "capabilities": [{"operation": operation, "resource": {"kind": "repository", "key": "demo"}, "scope": scope}],
            "outputs": [{"output_id": "findings"}],
            "criteria": [{"criterion_id": "cited", "verify": "Each finding cites a file.", "output_id": "findings"}],
        }],
        "completion": [{"criterion_id": "findings", "outputs": [{"task_id": "read_docs", "output_id": "findings"}]}],
    })


def _scripted(responses: dict[tuple[str, str], str], seen: list[TurnRequest]) -> CallableAdapter:
    def fn(request: TurnRequest) -> str:
        seen.append(request)
        reply = responses[(request.participant.id, request.phase)]
        if reply == "RAISE":
            raise RuntimeError("quota exhausted (429)")
        return reply
    return CallableAdapter(fn)


def _happy(accept: bool = True, handoff: bool = True) -> dict[tuple[str, str], str]:
    return {
        ("claude", "lead_recommend"): json.dumps({"recommended_lead_id": "codex", "rationale": "Codex reads code fast."}),
        ("codex", "lead_plan"): _plan(),
        ("codex", "lead_handoff_offer"): json.dumps({
            "should_handoff": handoff, "incoming_lead_id": "claude" if handoff else None,
            "reason": "Independent cross-check by another family.", "ttl_seconds": 300,
        }),
        ("claude", "lead_handoff_decide"): json.dumps({"accepted": accept, "reason": "Checkpoint looks consistent."}),
    }


def _run(tmp_path, responses, *, confirm=lambda rec, why, cands: rec, approve=lambda m, p: True, oid="pilot-test"):
    seen: list[TurnRequest] = []
    adapter = ReadOnlyLeadAdapter(_scripted(responses, seen), isolate_workspace=False)
    result = run_readonly_pilot(
        _objective(oid), (CLAUDE, CODEX), GRANTS, db_path=tmp_path / "pilot.sqlite3",
        confirm_lead=confirm, approve_mandate=approve, adapter=adapter, clock=Clock(),
    )
    return result, seen


def test_agreed_handoff_commits_without_owner_click(tmp_path):
    owner_calls: list[str] = []

    def confirm(rec, why, cands):
        owner_calls.append("confirm")
        return rec

    def approve(mandate, plan):
        owner_calls.append("mandate")
        assert all(g.operation == Operation.READ_ARTIFACT for g in mandate.grants)
        return True

    result, seen = _run(tmp_path, _happy(), confirm=confirm, approve=approve)
    assert result.succeeded, result.failure
    assert owner_calls == ["confirm", "mandate"]  # no owner involvement in the handoff
    assert (result.recommended_lead_id, result.confirmed_lead_id) == ("codex", "codex")
    assert result.handoff_outcome == "accepted"
    assert (result.final_lead_id, result.final_lead_epoch) == ("claude", 2)
    assert result.final_state == "cancelled"  # pilot closes the workflow; nothing is dispatched
    assert [c.phase for c in result.calls] == ["lead_recommend", "lead_plan", "lead_handoff_offer", "lead_handoff_decide"]
    assert {r.participant.id for r in seen} == {"claude", "codex"}
    kinds = [e["kind"] for e in result.trace["events"]]
    assert "attempt_requested" not in kinds and "attempt_reserved" not in kinds
    handoff = result.trace["summary"]["handoffs"][0]
    assert handoff["outcome"] == "accepted" and handoff["committed_epoch"] == 2
    resolved = next(e for e in result.trace["events"] if e["kind"] == str(EventKind.HANDOFF_RESOLVED))
    assert resolved["actor_id"] == "claude"


def test_declined_handoff_keeps_lead_and_is_not_success(tmp_path):
    result, _ = _run(tmp_path, _happy(accept=False))
    assert not result.succeeded
    assert result.handoff_outcome == "declined"
    assert (result.final_lead_id, result.final_lead_epoch) == ("codex", 1)


def test_retained_lead_is_recorded(tmp_path):
    result, seen = _run(tmp_path, _happy(handoff=False))
    assert result.handoff_outcome == "retained" and not result.handoff_offered
    assert "lead_handoff_decide" not in [r.phase for r in seen]
    assert any("Lead retained leadership" in e["reason"] for e in result.trace["events"])


def test_owner_can_override_recommendation(tmp_path):
    responses = _happy()
    responses[("claude", "lead_plan")] = _plan()
    responses[("claude", "lead_handoff_offer")] = json.dumps({
        "should_handoff": True, "incoming_lead_id": "codex", "reason": "Cross-check.", "ttl_seconds": 300,
    })
    responses[("codex", "lead_handoff_decide")] = json.dumps({"accepted": True, "reason": "OK."})
    result, _ = _run(tmp_path, responses, confirm=lambda rec, why, cands: "claude")
    assert result.owner_override and result.confirmed_lead_id == "claude"
    assert (result.final_lead_id, result.final_lead_epoch) == ("codex", 2)


@pytest.mark.parametrize(
    ("scope", "operation", "needle"),
    [("src/app.py", "read_artifact", "outside the granted scopes"), ("docs/guide.md", "write_artifact", "read-only")],
)
def test_non_readonly_plan_is_refused_before_install(tmp_path, scope, operation, needle):
    responses = _happy()
    responses[("codex", "lead_plan")] = _plan(scope, operation)
    result, _ = _run(tmp_path, responses)
    assert result.failure_stage == "plan_policy" and needle in result.failure
    assert result.trace["summary"]["plan_revision"] is None
    assert result.trace["summary"]["rejected_proposals"][0]["proposal"] == "initial_plan"


def test_owner_refusals_stop_the_pilot(tmp_path):
    result, seen = _run(tmp_path, _happy(), confirm=lambda rec, why, cands: None, oid="p1")
    assert result.failure_stage == "lead_confirm" and len(seen) == 1
    result, seen = _run(tmp_path, _happy(), approve=lambda m, p: False, oid="p2")
    assert result.failure_stage == "mandate_approve" and len(seen) == 2
    assert result.final_state == "planning"


def test_provider_failure_and_invalid_output_fail_closed(tmp_path):
    responses = _happy()
    responses[("claude", "lead_recommend")] = "RAISE"
    result, _ = _run(tmp_path, responses, oid="p1")
    assert result.failure_stage == "lead_recommend"
    assert result.calls[0].error_kind == "provider_unavailable" and "429" in result.calls[0].error

    responses = _happy()
    responses[("claude", "lead_recommend")] = json.dumps({"recommended_lead_id": "gemini", "rationale": "x"})
    result, _ = _run(tmp_path, responses, oid="p2")
    assert result.calls[0].error_kind == "invalid_output"


def test_pilot_requires_two_families_and_read_grants(tmp_path):
    other_claude = Participant(id="claude2", name="Claude 2", provider="claude-code", model="opus")
    with pytest.raises(ValueError, match="different model families"):
        run_readonly_pilot(
            _objective(), (CLAUDE, other_claude), GRANTS, db_path=tmp_path / "x.sqlite3",
            confirm_lead=lambda *a: None, approve_mandate=lambda *a: False,
        )
    with pytest.raises(ValueError, match="read_artifact"):
        run_readonly_pilot(
            _objective(), (CLAUDE, CODEX), (Capability(Operation.WRITE_ARTIFACT, REPO, "docs/"),),
            db_path=tmp_path / "x.sqlite3", confirm_lead=lambda *a: None, approve_mandate=lambda *a: False,
        )
    assert model_family(Participant("a", "a", "opencode", "opencode-go/glm-5.3")) == "opencode:glm"


def test_reports_are_written_and_replay_from_journal(tmp_path):
    result, _ = _run(tmp_path, _happy())
    json_path, md_path = write_pilot_outputs(result, tmp_path / "out")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["report"]["succeeded"] is True
    assert data["report"]["per_provider"]["codex"]["calls"] == 2
    assert "Model calls" in md_path.read_text(encoding="utf-8")
    events = WorkflowJournal(tmp_path / "pilot.sqlite3").events("pilot-test")
    assert len(events) == data["trace"]["summary"]["events_total"]


def test_cli_rejects_same_family_without_calling_models(tmp_path, capsys):
    code = main([
        "--db", str(tmp_path / "cli.sqlite3"), "workflow-pilot", "--workspace", str(tmp_path),
        "--participant", "a=codex:gpt-6-luna", "--participant", "b=codex:gpt-6-sol",
        "--goal", "Review docs.", "--read-scope", "docs/",
    ])
    assert code == 2
    assert "different model families" in capsys.readouterr().err


def test_lead_prompts_state_plan_shapes_ttl_bound_and_checkpoint_semantics(tmp_path):
    # Regressions found by the real AI-03 runs: bare-string inputs, tasks without
    # outputs, a TTL range wider than the validator, and offers misread as stale.
    result, seen = _run(tmp_path, _happy())
    prompts = {r.phase: r.system_prompt for r in seen}
    assert "never a bare string" in prompts["lead_plan"]
    assert "at least one output" in prompts["lead_plan"]
    assert "<integer 30..600>" in prompts["lead_handoff_offer"]
    assert "advances the workflow sequence" in prompts["lead_handoff_decide"]
