import json

import pytest

from townhall.adapter import DemoAdapter
from townhall.cli import default_core_participants, main
from townhall.engine import TownHallEngine
from townhall.models import SessionConfig
from townhall.store import TownHallStore
from townhall.workflow import ResourceKind, TaskState, WorkflowState
from townhall.workflow_demo import export_workflow_trace, run_offline_demo
from townhall.workflow_store import EventKind, WorkflowJournal, replay


def _normalized_trace(trace: dict) -> dict:
    """Strip per-run opaque job/result UUID tokens so two runs compare deterministically."""
    summary = dict(trace["summary"])
    events = [
        {
            "sequence": ev["sequence"],
            "timestamp": ev["timestamp"],
            "kind": ev["kind"],
            "actor_id": ev["actor_id"],
            "reason": ev["reason"],
        }
        for ev in trace["events"]
    ]
    return {"version": trace["version"], "objective": trace["objective"], "summary": summary, "events": events}


def test_offline_demo_is_deterministic_across_repo_and_non_repo_scenarios(tmp_path):
    first = run_offline_demo(tmp_path / "run1.sqlite3")
    second = run_offline_demo(tmp_path / "run2.sqlite3")

    assert [r.name for r in first] == ["repo", "folder"]
    for left, right in zip(first, second, strict=True):
        assert _normalized_trace(left.trace) == _normalized_trace(right.trace)

    repo_res, folder_res = first

    # Scenario 1: repository objective with retry recovery, denied expansion, and agreed handoff.
    assert repo_res.view.state == WorkflowState.COMPLETED
    assert [r.kind for r in repo_res.view.objective.resources] == [ResourceKind.REPOSITORY]
    assert repo_res.view.lead_recommendation.lead_id == "lead-a"
    assert "lead-offline" in repo_res.view.lead_recommendation.reason
    assert repo_res.view.active_lead_id == "lead-b" and repo_res.view.active_lead_epoch == 2
    assert repo_res.view.plan_revision == 1 and repo_res.view.mandate_revision == 1
    assert repo_res.view.task_states == {
        "fix_rounding": TaskState.ACCEPTED,
        "update_notes": TaskState.ACCEPTED,
        "run_tests": TaskState.ACCEPTED,
    }
    assert repo_res.trace["summary"]["budgets"] == {"fake_units": {"spent": 8, "reserved": 0}}
    assert len(repo_res.trace["summary"]["handoffs"]) == 1
    assert repo_res.trace["summary"]["handoffs"][0]["outcome"] == "accepted"
    assert len(repo_res.trace["summary"]["rejected_proposals"]) == 1
    assert "Capability not granted" in repo_res.trace["summary"]["rejected_proposals"][0]["reason"]
    repo_attempts = repo_res.trace["summary"]["attempts"]
    assert [(a["task_id"], a["number"], a["lead_epoch"], a["outcome"]) for a in repo_attempts] == [
        ("fix_rounding", 1, 1, "failed"),
        ("update_notes", 1, 1, "succeeded"),
        ("fix_rounding", 2, 2, "succeeded"),
        ("run_tests", 1, 2, "succeeded"),
    ]

    # Scenario 2: non-repository work-folder objective with bounded in-mandate replanning recovery.
    assert folder_res.view.state == WorkflowState.COMPLETED
    assert [r.kind for r in folder_res.view.objective.resources] == [ResourceKind.WORK_FOLDER]
    assert folder_res.view.lead_recommendation.lead_id == "lead-b"
    assert folder_res.view.active_lead_id == "lead-a" and folder_res.view.active_lead_epoch == 2
    assert folder_res.view.plan_revision == 2 and folder_res.view.mandate_revision == 1
    assert folder_res.view.task_states == {
        "parse_counts": TaskState.FAILED,
        "write_notes": TaskState.ACCEPTED,
        "fallback_sum": TaskState.ACCEPTED,
        "summary_v2": TaskState.ACCEPTED,
    }
    assert folder_res.trace["summary"]["budgets"] == {"fake_units": {"spent": 7, "reserved": 0}}
    assert len(folder_res.trace["summary"]["handoffs"]) == 1
    assert folder_res.trace["summary"]["handoffs"][0]["outcome"] == "accepted"
    rejected_reasons = [item["reason"] for item in folder_res.trace["summary"]["rejected_proposals"]]
    assert len(rejected_reasons) == 2
    assert any("excluded path" in reason for reason in rejected_reasons)
    assert any("active lead" in reason for reason in rejected_reasons)

    # Full SQLite replay matches both final projections with zero duplicate reservations.
    journal = WorkflowJournal(tmp_path / "run1.sqlite3")
    for res in first:
        events = journal.events(res.objective_id)
        assert replay(events) == res.view
        assert sum(ev.kind == EventKind.ATTEMPT_RESERVED for ev in events) == len(res.view.attempts)
        assert sum(ev.kind == EventKind.ATTEMPT_SETTLED for ev in events) == len(res.view.attempts)


def test_workflow_demo_cli_exports_auditable_json_and_markdown_traces(tmp_path, capsys):
    out_dir = tmp_path / "traces"
    db_path = tmp_path / "demo.sqlite3"
    rc = main(["--db", str(db_path), "workflow-demo", "--output-dir", str(out_dir)])
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "demo-repo-rounding" in stdout
    assert "demo-folder-brief" in stdout

    journal = WorkflowJournal(db_path)
    for objective_id in ("demo-repo-rounding", "demo-folder-brief"):
        json_file = out_dir / f"{objective_id}.trace.json"
        md_file = out_dir / f"{objective_id}.trace.md"
        assert json_file.is_file() and md_file.is_file()
        loaded = json.loads(json_file.read_text(encoding="utf-8"))
        assert loaded == export_workflow_trace(journal, objective_id)
        assert loaded["version"] == 1
        assert loaded["summary"]["state"] == "completed"
        md = md_file.read_text(encoding="utf-8")
        for heading in ("## Budgets", "## Tasks", "## Handoffs", "## Rejected Proposals", "## Event Timeline"):
            assert heading in md


def test_offline_demo_rejects_unknown_scenario_and_coexists_with_deliberation_store(tmp_path):
    with pytest.raises(ValueError, match="unknown demo scenario"):
        run_offline_demo(scenario="invalid")

    db_path = tmp_path / "shared.sqlite3"
    store = TownHallStore(db_path)
    config = SessionConfig(
        topic="Confirm read-only deliberation stays unaffected.",
        participants=default_core_participants(),
        mode="council",
        debate_rounds=1,
    )
    record = TownHallEngine(DemoAdapter()).run(config)
    store.save(record)

    results = run_offline_demo(db_path, scenario="folder")
    assert len(results) == 1 and results[0].view.state == WorkflowState.COMPLETED

    # Deliberation session in the shared SQLite file remains completely intact.
    loaded_session = store.get(record.id)
    assert loaded_session is not None
    assert loaded_session.status == "completed"
    assert loaded_session.conclusion is not None and record.conclusion is not None
    assert loaded_session.conclusion.summary == record.conclusion.summary
    assert loaded_session.conclusion.conclusion == record.conclusion.conclusion
