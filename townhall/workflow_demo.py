"""Deterministic offline orchestration demo and auditable trace export (CO-05).

Exercises the complete offline orchestration core with two representative objectives:
  1. ``repo``   — a code fix inside a repository resource (with retry recovery).
  2. ``folder`` — a document brief inside a work-folder resource, with no git
                  repository (with bounded in-mandate replanning recovery).

Both runs demonstrate initial lead recommendation and owner confirmation,
autonomous in-scope work, denied out-of-mandate expansion, colleague-agreed
handoff across in-flight work, failure and recovery, restart replay consistency,
and exported JSON/Markdown traces. No external models, network calls or real
filesystem edits are performed.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .workflow import (
    VERSION,
    Artifact,
    AttemptKey,
    BudgetLimits,
    Capability,
    Criterion,
    CriterionOutputs,
    HandoffDecision,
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
    WorkflowState,
)
from .workflow_coordinator import WorkflowCoordinator
from .workflow_fake import FakeHost, FakeProvider
from .workflow_policy import GateDecision, request_digest
from .workflow_store import EventKind, HostOutcome, WorkflowJournal, WorkflowView, replay

OWNER = "owner"
DEMO_EPOCH_START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class _DemoClock:
    """Monotonic deterministic UTC clock advancing one second per read."""

    def __init__(self, start: datetime = DEMO_EPOCH_START) -> None:
        self._now = start

    def __call__(self) -> datetime:
        current = self._now
        self._now = current + timedelta(seconds=1)
        return current

    @property
    def current(self) -> datetime:
        return self._now


@dataclass(frozen=True)
class DemoScenarioResult:
    """Outcome and exported auditable trace for one deterministic demo scenario."""

    name: str
    objective_id: str
    view: WorkflowView
    trace: dict[str, Any]
    markdown: str


def _gate(record: Mandate, clock: _DemoClock, decision_id: str, *, revision: int = 1) -> GateDecision:
    return GateDecision(
        decision_id,
        OWNER,
        record.objective_id,
        revision,
        request_digest(record),
        (clock.current + timedelta(minutes=10)).isoformat(),
    )


def _task(
    objective_id: str,
    task_id: str,
    instruction: str,
    *caps: Capability,
    depends_on: tuple[str, ...] = (),
    inputs: tuple[Artifact, ...] = (),
    output_artifact: Artifact | None = None,
) -> Task:
    return Task(
        objective_id,
        task_id,
        instruction,
        (Output("deliverable", output_artifact),),
        (TaskCriterion("verified", f"Verify {task_id} deliverable.", "deliverable"),),
        depends_on,
        inputs,
        caps,
    )


def export_workflow_trace(journal: WorkflowJournal, objective_id: str) -> dict[str, Any]:
    """Build a versioned, JSON-serializable audit trace from the SQLite journal."""
    events = journal.events(objective_id)
    view = replay(events)
    if view is None:
        raise ValueError(f"unknown objective: {objective_id!r}")
    rejected_proposals = [
        {
            "sequence": ev.sequence,
            "actor_id": ev.actor_id,
            "proposal": ev.payload.get("rejected_proposal"),
            "proposer_id": ev.payload.get("proposer_id"),
            "lead_epoch": ev.payload.get("lead_epoch"),
            "proposed_revision": ev.payload.get("proposed_revision"),
            "reason": ev.reason,
        }
        for ev in events
        if ev.kind == EventKind.NOTE and "rejected_proposal" in ev.payload
    ]
    handoffs = [
        {
            "offer_id": record.offer.offer_id,
            "outgoing_lead_id": record.offer.outgoing_lead_id,
            "incoming_lead_id": record.offer.incoming_lead_id,
            "expected_epoch": record.offer.expected_epoch,
            "committed_epoch": record.committed_epoch,
            "outcome": str(record.outcome),
            "checkpoint_sequence": record.offer.checkpoint_sequence,
            "reason": record.offer.reason,
            "closed_reason": record.closed_reason,
        }
        for record in view.handoffs.values()
    ]
    attempts = [
        {
            "task_id": record.request.key.task_id,
            "number": record.request.key.number,
            "plan_revision": record.request.plan_revision,
            "mandate_revision": record.request.mandate_revision,
            "lead_epoch": record.request.lead_epoch,
            "outcome": str(record.settlement.outcome) if record.settlement is not None else None,
            "usage": dict(record.settlement.usage) if record.settlement and record.settlement.usage is not None else None,
            "reason": record.settlement.reason if record.settlement is not None else "",
        }
        for record in view.attempts.values()
    ]
    trace = {
        "version": VERSION,
        "objective": asdict(view.objective),
        "summary": {
            "state": str(view.state),
            "lead_id": view.active_lead_id,
            "lead_epoch": view.active_lead_epoch,
            "lead_recommendation": asdict(view.lead_recommendation) if view.lead_recommendation is not None else None,
            "plan_revision": view.plan_revision,
            "mandate_revision": view.mandate_revision,
            "task_states": {task_id: str(state) for task_id, state in view.task_states.items()},
            "budgets": {unit: asdict(balance) for unit, balance in view.budgets.items()},
            "handoffs": handoffs,
            "rejected_proposals": rejected_proposals,
            "attempts": attempts,
            "events_total": len(events),
        },
        "events": [
            {
                "sequence": ev.sequence,
                "timestamp": ev.timestamp,
                "kind": str(ev.kind),
                "actor_id": ev.actor_id,
                "cause_id": ev.cause_id,
                "reason": ev.reason,
                "payload": ev.payload,
            }
            for ev in events
        ],
    }
    return json.loads(json.dumps(trace, sort_keys=True))


def render_workflow_trace_markdown(trace: dict[str, Any]) -> str:
    """Render an exported workflow trace into a concise, auditable Markdown report."""
    objective = trace["objective"]
    summary = trace["summary"]
    resources = ", ".join(f"{r['kind']}:{r['key']}" for r in objective["resources"]) or "none"
    lines = [
        f"# Workflow Trace: `{objective['objective_id']}`",
        "",
        f"- **Goal:** {objective['goal']}",
        f"- **Owner:** `{objective['owner_id']}`",
        f"- **Resources:** {resources}",
        f"- **Final state:** `{summary['state']}`",
        f"- **Active lead / epoch:** `{summary['lead_id']}` (epoch `{summary['lead_epoch']}`)",
        f"- **Plan / mandate revision:** `v{summary['plan_revision']}` / `m{summary['mandate_revision']}`",
        f"- **Journal events:** {summary['events_total']}",
        "",
        "## Budgets",
        "",
    ]
    for unit, balance in summary["budgets"].items():
        lines.append(f"- `{unit}`: spent={balance['spent']}, reserved={balance['reserved']}")
    lines.extend(["", "## Tasks", ""])
    for task_id, state in summary["task_states"].items():
        lines.append(f"- `{task_id}`: `{state}`")
    lines.extend(["", "## Handoffs", ""])
    if summary["handoffs"]:
        for h in summary["handoffs"]:
            lines.append(
                f"- `{h['offer_id']}`: `{h['outgoing_lead_id']}` -> `{h['incoming_lead_id']}` "
                f"(epoch {h['expected_epoch']} -> {h['committed_epoch']}, outcome=`{h['outcome']}`): {h['reason']}"
            )
    else:
        lines.append("- None.")
    lines.extend(["", "## Rejected Proposals", ""])
    if summary["rejected_proposals"]:
        for r in summary["rejected_proposals"]:
            lines.append(
                f"- seq {r['sequence']} (`{r['actor_id']}`, epoch {r['lead_epoch']}, rev {r['proposed_revision']}): "
                f"{r['reason']}"
            )
    else:
        lines.append("- None.")
    lines.extend(["", "## Event Timeline", ""])
    for ev in trace["events"]:
        reason = f" — {ev['reason']}" if ev["reason"] else ""
        lines.append(f"{ev['sequence']}. `{ev['timestamp']}` `{ev['kind']}` by `{ev['actor_id']}`{reason}")
    lines.append("")
    return "\n".join(lines)


def write_workflow_trace(journal: WorkflowJournal, objective_id: str, output_dir: Path) -> tuple[Path, Path]:
    """Export both JSON and Markdown audit traces for one objective."""
    output_dir.mkdir(parents=True, exist_ok=True)
    trace = export_workflow_trace(journal, objective_id)
    markdown = render_workflow_trace_markdown(trace)
    json_path = output_dir / f"{objective_id}.trace.json"
    md_path = output_dir / f"{objective_id}.trace.md"
    json_path.write_text(json.dumps(trace, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    return json_path, md_path


def _run_repo_scenario(db_path: Path) -> DemoScenarioResult:
    """Repository objective: confirmation, autonomy, denied expansion, handoff, retry recovery."""
    objective_id = "demo-repo-rounding"
    clock = _DemoClock(DEMO_EPOCH_START)
    journal = WorkflowJournal(db_path, clock=clock)
    repo = Resource(ResourceKind.REPOSITORY, "demo")
    read_src = Capability(Operation.READ_ARTIFACT, repo, "src/")
    write_src = Capability(Operation.WRITE_ARTIFACT, repo, "src/")
    run_tests = Capability(Operation.RUN_CHECK, repo, "unit-tests")

    providers = {
        "lead-offline": FakeProvider(ready=None),
        "lead-a": FakeProvider(cost_per_turn={"fake_units": 0}),
        "lead-b": FakeProvider(cost_per_turn={"fake_units": 0}),
    }
    worker_provider = FakeProvider(cost_per_turn={"fake_units": 2})
    host = FakeHost(journal, provider=worker_provider, providers=providers)
    coordinator = WorkflowCoordinator(host)

    objective = Objective(
        objective_id,
        OWNER,
        "Fix decimal rounding in repository:demo and verify unit tests.",
        (Criterion("rounding_verified", "Rounding patch and unit-tests pass within src/ scope."),),
        (repo,),
        ("No writes outside src/ without owner approval.",),
    )
    journal.append(
        objective_id, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
        event_id=f"{objective_id}:register", actor_id=OWNER, expected_sequence=0,
        reason="Owner registered repository objective.",
    )

    candidates = (
        ProviderEligibility("lead", "lead-offline", ("public",)),
        ProviderEligibility("lead", "lead-a", ("public",)),
        ProviderEligibility("lead", "lead-b", ("public",)),
    )
    rec_view = coordinator.recommend_lead(
        objective_id, candidates, recommendation_id=f"{objective_id}:rec-1",
    )
    coordinator.confirm_lead(
        objective_id, rec_view.lead_recommendation.recommendation_id,
        owner_id=OWNER, decision_id=f"{objective_id}:confirm-1",
    )

    t_fix = _task(
        objective_id, "fix_rounding", "Update src/rounding.py to round half up.",
        replace(read_src, scope="src/rounding.py"),
        replace(write_src, scope="src/rounding.py"),
    )
    t_notes = _task(
        objective_id, "update_notes", "Record rounding behavior in src/NOTES.md.",
        replace(write_src, scope="src/NOTES.md"),
    )
    t_tests = _task(
        objective_id, "run_tests", "Run unit-tests against updated src/rounding.py.",
        run_tests, depends_on=("fix_rounding",),
    )
    plan1 = Plan(
        objective_id, 1, "lead-a", 1, (t_fix, t_notes, t_tests),
        (CriterionOutputs("rounding_verified", (TaskOutput("run_tests", "deliverable"), TaskOutput("update_notes", "deliverable"))),),
    )
    coordinator.install_plan(plan1, actor_id="lead-a")

    mandate = Mandate(
        objective_id, f"{objective_id}:mandate", 1, 1, OWNER, f"{objective_id}:mandate-gate-1",
        (clock.current + timedelta(hours=1)).isoformat(),
        BudgetLimits(6, 3, 2, 2, 2, 60, {"fake_units": 30}),
        (read_src, write_src, run_tests),
        (
            ProviderEligibility("lead", "lead-a", ("public",)),
            ProviderEligibility("lead", "lead-b", ("public",)),
            ProviderEligibility("worker", FakeHost.worker_id, ("public",)),
        ),
        allowed_replanning=True,
    )
    coordinator.approve_mandate(mandate, _gate(mandate, clock, mandate.decision_id), owner_id=OWNER)

    # Autonomous dispatch of fix_rounding and update_notes (disjoint scopes under src/).
    coordinator.advance(objective_id)

    # Out-of-mandate expansion (writing tests/ outside src/) is rejected and audited.
    t_expand = _task(
        objective_id, "edit_tests", "Attempt to edit tests/test_rounding.py outside grant.",
        replace(write_src, scope="tests/test_rounding.py"), depends_on=("fix_rounding",),
    )
    expanded_plan = Plan(
        objective_id, 2, "lead-a", 1, (t_fix, t_notes, t_expand),
        (CriterionOutputs("rounding_verified", (TaskOutput("edit_tests", "deliverable"),)),),
        parent_revision=1,
    )
    try:
        coordinator.propose_amendment(expanded_plan, actor_id="lead-a")
    except ValueError:
        pass

    # Colleague-agreed handoff from lead-a (epoch 1) to lead-b (epoch 2) while jobs are in flight.
    offered = coordinator.offer_handoff(
        objective_id, "lead-b", outgoing_lead_id="lead-a",
        reason="Hand off verification phase to lead-b.",
        expires_at=(clock.current + timedelta(minutes=5)).isoformat(),
        offer_id=f"{objective_id}:handoff-1",
    )
    coordinator.respond_to_handoff(
        HandoffDecision(
            f"{objective_id}:handoff-1", objective_id, "lead-b", True, offered.sequence,
            "Checkpoint inspected; taking over at epoch 2.",
        )
    )

    # Worker failure on fix_rounding attempt 1 -> autonomous retry under epoch 2 -> recovery.
    host.finish(AttemptKey(objective_id, "fix_rounding", 1), HostOutcome.FAILED, usage={"fake_units": 2})
    coordinator.advance(objective_id)

    # Reopen from SQLite to verify restart continuity without duplicate dispatch.
    reopened_journal = WorkflowJournal(db_path, clock=clock)
    reopened_host = FakeHost(reopened_journal, provider=worker_provider, providers=providers)
    reopened = WorkflowCoordinator(reopened_host)
    reopened_host.finish(AttemptKey(objective_id, "fix_rounding", 2), HostOutcome.SUCCEEDED, usage={"fake_units": 3})
    reopened_host.finish(AttemptKey(objective_id, "update_notes", 1), HostOutcome.SUCCEEDED, usage={"fake_units": 2})
    reopened.advance(objective_id)

    reopened_host.finish(AttemptKey(objective_id, "run_tests", 1), HostOutcome.SUCCEEDED, usage={"fake_units": 1})
    final_view = reopened.advance(objective_id)
    assert final_view.state == WorkflowState.COMPLETED

    trace = export_workflow_trace(reopened_journal, objective_id)
    return DemoScenarioResult("repo", objective_id, final_view, trace, render_workflow_trace_markdown(trace))


def _run_folder_scenario(db_path: Path) -> DemoScenarioResult:
    """Non-repo work-folder objective: handoff, stale proposal rejection, replanning recovery."""
    objective_id = "demo-folder-brief"
    clock = _DemoClock(DEMO_EPOCH_START + timedelta(minutes=15))
    journal = WorkflowJournal(db_path, clock=clock)
    briefs = Resource(ResourceKind.WORK_FOLDER, "briefs")
    read_counts = Capability(Operation.READ_ARTIFACT, briefs, "counts.csv")
    write_summary = Capability(Operation.WRITE_ARTIFACT, briefs, "summary.md")
    write_notes = Capability(Operation.WRITE_ARTIFACT, briefs, "notes.md")

    providers = {
        "lead-a": FakeProvider(cost_per_turn={"fake_units": 0}),
        "lead-b": FakeProvider(cost_per_turn={"fake_units": 0}),
    }
    worker_provider = FakeProvider(cost_per_turn={"fake_units": 2})
    host = FakeHost(journal, provider=worker_provider, providers=providers)
    coordinator = WorkflowCoordinator(host)

    objective = Objective(
        objective_id,
        OWNER,
        "Compute the weekly total from work_folder:briefs/counts.csv and write summary.md.",
        (Criterion("brief_complete", "Summary total and notes verified without a git repository."),),
        (briefs,),
        ("Stay strictly inside work_folder:briefs.",),
    )
    journal.append(
        objective_id, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
        event_id=f"{objective_id}:register", actor_id=OWNER, expected_sequence=0,
        reason="Owner registered non-repository work-folder objective.",
    )

    candidates = (
        ProviderEligibility("lead", "lead-b", ("public",)),
        ProviderEligibility("lead", "lead-a", ("public",)),
    )
    rec_view = coordinator.recommend_lead(
        objective_id, candidates, recommendation_id=f"{objective_id}:rec-1",
    )
    coordinator.confirm_lead(
        objective_id, rec_view.lead_recommendation.recommendation_id,
        owner_id=OWNER, decision_id=f"{objective_id}:confirm-1",
    )

    t_parse = _task(
        objective_id, "parse_counts", "Parse counts.csv with strict CSV reader.",
        read_counts, inputs=(Artifact(briefs, "counts.csv", "week-48"),),
    )
    t_summary = _task(
        objective_id, "draft_summary", "Write summary.md from parsed counts.",
        write_summary, depends_on=("parse_counts",), output_artifact=Artifact(briefs, "summary.md"),
    )
    t_notes = _task(
        objective_id, "write_notes", "Write methodology notes in notes.md.",
        write_notes, output_artifact=Artifact(briefs, "notes.md"),
    )
    plan1 = Plan(
        objective_id, 1, "lead-b", 1, (t_parse, t_summary, t_notes),
        (CriterionOutputs("brief_complete", (TaskOutput("draft_summary", "deliverable"), TaskOutput("write_notes", "deliverable"))),),
    )
    coordinator.install_plan(plan1, actor_id="lead-b")

    mandate = Mandate(
        objective_id, f"{objective_id}:mandate", 1, 1, OWNER, f"{objective_id}:mandate-gate-1",
        (clock.current + timedelta(hours=1)).isoformat(),
        BudgetLimits(6, 3, 1, 2, 2, 60, {"fake_units": 30}),
        (read_counts, write_summary, write_notes),
        (
            ProviderEligibility("lead", "lead-b", ("public",)),
            ProviderEligibility("lead", "lead-a", ("public",)),
            ProviderEligibility("worker", FakeHost.worker_id, ("public",)),
        ),
        allowed_replanning=True,
    )
    coordinator.approve_mandate(mandate, _gate(mandate, clock, mandate.decision_id), owner_id=OWNER)

    coordinator.advance(objective_id)

    # parse_counts hits its attempt cap (1) -> FAILED; draft_summary -> BLOCKED; write_notes stays IN_FLIGHT.
    host.finish(AttemptKey(objective_id, "parse_counts", 1), HostOutcome.FAILED, usage={"fake_units": 2})
    coordinator.advance(objective_id)

    # Denied expansion: attempting to read an excluded secret path (.env) is rejected.
    t_secret = _task(
        objective_id, "read_secret", "Attempt to read .env inside briefs.",
        Capability(Operation.READ_ARTIFACT, briefs, ".env"),
    )
    try:
        coordinator.propose_amendment(
            Plan(
                objective_id, 2, "lead-b", 1, (t_parse, t_notes, t_secret),
                (CriterionOutputs("brief_complete", (TaskOutput("read_secret", "deliverable"),)),),
                parent_revision=1,
            ),
            actor_id="lead-b",
        )
    except ValueError:
        pass

    # Colleague-agreed handoff from lead-b (epoch 1) to lead-a (epoch 2) to design recovery.
    offered = coordinator.offer_handoff(
        objective_id, "lead-a", outgoing_lead_id="lead-b",
        reason="Transfer to lead-a for bounded fallback replanning.",
        expires_at=(clock.current + timedelta(minutes=5)).isoformat(),
        offer_id=f"{objective_id}:handoff-1",
    )
    coordinator.respond_to_handoff(
        HandoffDecision(
            f"{objective_id}:handoff-1", objective_id, "lead-a", True, offered.sequence,
            "Accepted handoff at epoch 2.",
        )
    )

    # Stale proposal from outgoing lead-b at epoch 1 is rejected and logged without pausing.
    t_fallback = _task(
        objective_id, "fallback_sum", "Recompute weekly total from counts.csv with tolerant parser.",
        read_counts, inputs=(Artifact(briefs, "counts.csv", "week-48"),),
    )
    t_summary_v2 = _task(
        objective_id, "summary_v2", "Write verified summary.md from fallback_sum and notes.",
        write_summary, depends_on=("fallback_sum", "write_notes"),
        output_artifact=Artifact(briefs, "summary.md"),
    )
    try:
        coordinator.propose_amendment(
            Plan(
                objective_id, 2, "lead-b", 1, (t_parse, t_notes, t_fallback, t_summary_v2),
                (CriterionOutputs("brief_complete", (TaskOutput("summary_v2", "deliverable"),)),),
                parent_revision=1,
            ),
            actor_id="lead-b",
        )
    except ValueError:
        pass

    # Active lead-a (epoch 2) admits bounded in-mandate recovery Plan v2 with no extra owner approval.
    coordinator.propose_amendment(
        Plan(
            objective_id, 2, "lead-a", 2, (t_parse, t_notes, t_fallback, t_summary_v2),
            (CriterionOutputs("brief_complete", (TaskOutput("summary_v2", "deliverable"),)),),
            parent_revision=1,
        ),
        actor_id="lead-a",
        reason="Replace blocked draft_summary with in-mandate fallback recovery path.",
    )

    # Restart from SQLite and drive recovery to completion.
    reopened_journal = WorkflowJournal(db_path, clock=clock)
    reopened_host = FakeHost(reopened_journal, provider=worker_provider, providers=providers)
    reopened = WorkflowCoordinator(reopened_host)
    reopened.advance(objective_id)

    reopened_host.finish(AttemptKey(objective_id, "write_notes", 1), HostOutcome.SUCCEEDED, usage={"fake_units": 2})
    reopened_host.finish(AttemptKey(objective_id, "fallback_sum", 1), HostOutcome.SUCCEEDED, usage={"fake_units": 2})
    reopened.advance(objective_id)

    reopened_host.finish(AttemptKey(objective_id, "summary_v2", 1), HostOutcome.SUCCEEDED, usage={"fake_units": 1})
    final_view = reopened.advance(objective_id)
    assert final_view.state == WorkflowState.COMPLETED

    trace = export_workflow_trace(reopened_journal, objective_id)
    return DemoScenarioResult("folder", objective_id, final_view, trace, render_workflow_trace_markdown(trace))


def run_offline_demo(
    db_path: Path | str | None = None,
    *,
    scenario: str = "all",
    output_dir: Path | str | None = None,
) -> tuple[DemoScenarioResult, ...]:
    """Run the deterministic offline orchestration demo (repo and/or non-repo folder)."""
    if scenario not in ("all", "repo", "folder"):
        raise ValueError(f"unknown demo scenario: {scenario!r}")
    selected = ("repo", "folder") if scenario == "all" else (scenario,)
    if db_path is not None:
        return _execute_scenarios(Path(db_path), selected, Path(output_dir) if output_dir is not None else None)
    with tempfile.TemporaryDirectory(prefix="townhall-workflow-demo-") as tmp:
        return _execute_scenarios(
            Path(tmp) / "workflow_demo.sqlite3",
            selected,
            Path(output_dir) if output_dir is not None else None,
        )


def _execute_scenarios(
    db_path: Path, selected: tuple[str, ...], output_dir: Path | None,
) -> tuple[DemoScenarioResult, ...]:
    runners = {"repo": _run_repo_scenario, "folder": _run_folder_scenario}
    results = tuple(runners[name](db_path) for name in selected)
    if output_dir is not None:
        journal = WorkflowJournal(db_path)
        for result in results:
            write_workflow_trace(journal, result.objective_id, output_dir)
    return results
