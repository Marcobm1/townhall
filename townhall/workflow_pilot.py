"""Read-only orchestration pilot with two real model families (AI-03).

Drives the governance loop of `WorkflowCoordinator` with real read-only
colleagues through `ReadOnlyLeadAdapter`:

1. a colleague recommends the initial lead from the eligible pair;
2. the owner confirms (or overrides) that lead through an explicit callback;
3. the confirmed lead proposes a plan, which must be strictly read-only and
   covered by the read grants before it is installed;
4. the owner approves a read-only mandate through an explicit callback;
5. the active lead decides whether to offer a handoff to the colleague from the
   other model family, and that colleague accepts or declines it. The handoff is
   committed by the coordinator without any human click.

No task is dispatched: the pilot never executes, edits or commits anything.
Every model call is measured (wall time, tokens when the CLI reports them,
errors) and the whole run is exported as an auditable trace plus a pilot
report. Provider failures and invalid outputs stop the run fail-closed and are
recorded as findings instead of being retried or papered over.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .models import Participant
from .workflow import (
    BudgetLimits,
    Capability,
    Mandate,
    Objective,
    Operation,
    Plan,
    ProviderEligibility,
    WorkflowState,
    new_id,
)
from .workflow_coordinator import WorkflowCoordinator
from .workflow_demo import export_workflow_trace, render_workflow_trace_markdown
from .workflow_fake import FakeHost
from .workflow_host import ProviderSignals
from .workflow_lead import (
    LeadAdapterError,
    LeadProviderUnavailableError,
    LeadTurnRefusedError,
    ReadOnlyLeadAdapter,
    TurnWorkspace,
)
from .workflow_policy import GateDecision, covers, request_digest, task_capabilities
from .workflow_store import EventKind, WorkflowJournal

PILOT_REPORT_VERSION = 2
MAX_PILOT_CALLS = 4
LEAD_TURN_UNIT = "lead_turns"
_DATA_CLASS = "public"


class _PilotHost(FakeHost):
    """Use the offline governance journal with live facts supplied by the embedding host."""

    def __init__(self, journal: WorkflowJournal, signals: Callable[[str], ProviderSignals | None] | None):
        super().__init__(journal)
        self.signals = signals

    def provider_facts(self, provider_id: str) -> ProviderSignals | None:
        try:
            facts = self.signals(provider_id) if self.signals else None
        except Exception as exc:
            raise ValueError(f"Provider signals unavailable for {provider_id!r}.") from exc

        if facts is not None and facts.isolated is not True:
            raise ValueError(f"Provider isolation unavailable for {provider_id!r}.")
        if facts is not None and facts.cost_per_turn != {LEAD_TURN_UNIT: 1}:
            raise ValueError("Pilot reservation must be exactly one lead_turns unit per call.")
        return facts


class PilotError(RuntimeError):
    """The pilot stopped fail-closed at a named stage."""

    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage


@dataclass(frozen=True)
class PilotCall:
    """One measured read-only model call made during the pilot."""

    phase: str
    participant_id: str
    provider: str
    model: str
    ok: bool
    duration_seconds: float
    tokens_in: int | None = None
    tokens_out: int | None = None
    error: str = ""
    error_kind: str = ""
    rationale: str = ""


@dataclass
class PilotResult:
    """Outcome of one pilot run, its measured calls and exported trace."""

    objective_id: str
    participants: tuple[Participant, ...]
    calls: list[PilotCall] = field(default_factory=list)
    stage_reached: str = "registered"
    failure_stage: str = ""
    failure: str = ""
    recommended_lead_id: str = ""
    confirmed_lead_id: str = ""
    owner_override: bool = False
    plan_rationale: str = ""
    plan_task_ids: tuple[str, ...] = ()
    handoff_offered: bool = False
    handoff_outcome: str = ""
    final_lead_id: str = ""
    final_lead_epoch: int | None = None
    final_state: str = ""
    wall_seconds: float = 0.0
    trace: dict[str, Any] = field(default_factory=dict)

    @property
    def succeeded(self) -> bool:
        return not self.failure_stage and self.handoff_outcome == "accepted"

    def to_dict(self) -> dict[str, Any]:
        per_provider: dict[str, dict[str, Any]] = {}
        for call in self.calls:
            bucket = per_provider.setdefault(
                call.provider,
                {"calls": 0, "failures": 0, "seconds": 0.0, "tokens_in": 0, "tokens_out": 0},
            )
            bucket["calls"] += 1
            bucket["failures"] += 0 if call.ok else 1
            bucket["seconds"] = round(bucket["seconds"] + call.duration_seconds, 3)
            for metric in ("tokens_in", "tokens_out"):
                value = getattr(call, metric)
                if value is None:
                    bucket[metric] = None
                elif bucket[metric] is not None:
                    bucket[metric] += value
        return {
            "version": PILOT_REPORT_VERSION,
            "objective_id": self.objective_id,
            "participants": [p.to_dict() for p in self.participants],
            "succeeded": self.succeeded,
            "stage_reached": self.stage_reached,
            "failure_stage": self.failure_stage,
            "failure": self.failure,
            "recommended_lead_id": self.recommended_lead_id,
            "confirmed_lead_id": self.confirmed_lead_id,
            "owner_override": self.owner_override,
            "plan_rationale": self.plan_rationale,
            "plan_task_ids": list(self.plan_task_ids),
            "handoff_offered": self.handoff_offered,
            "handoff_outcome": self.handoff_outcome,
            "final_lead_id": self.final_lead_id,
            "final_lead_epoch": self.final_lead_epoch,
            "final_state": self.final_state,
            "wall_seconds": round(self.wall_seconds, 3),
            "reservation_unit": LEAD_TURN_UNIT,
            "turn_limit": MAX_PILOT_CALLS,
            "calls": [asdict(call) for call in self.calls],
            "per_provider": per_provider,
        }


def model_family(participant: Participant) -> str:
    """Coarse model family used to require two different families in the pilot."""
    if participant.provider == "opencode":
        # OpenCode routes many vendors; use the model name's vendor prefix.
        name = participant.model.split("/")[-1].casefold()
        return "opencode:" + name.split("-")[0]
    return participant.provider.casefold()


def readonly_plan_denial(plan: Plan, grants: Sequence[Capability]) -> str | None:
    """Fail-closed check that every task capability is a granted artifact read."""
    for task in plan.tasks:
        for capability in task_capabilities(task):
            if capability.operation != Operation.READ_ARTIFACT:
                return (
                    f"Task {task.task_id!r} requests {capability.operation} on "
                    f"{capability.resource.key}:{capability.scope}; the pilot is read-only."
                )
            try:
                granted = any(covers(grant, capability) for grant in grants)
            except ValueError as exc:
                return f"Task {task.task_id!r} has an invalid capability: {exc}."
            if not granted:
                return f"Task {task.task_id!r} reads {capability.scope!r} outside the granted scopes."
    return None


def _plan_context(grants: Sequence[Capability], max_tasks: int) -> str:
    allowed = [
        {"operation": str(g.operation), "resource": {"kind": str(g.resource.kind), "key": g.resource.key}, "scope": g.scope}
        for g in grants
    ]
    return (
        "This is a read-only pilot. Every task capability MUST be one of these grants or a narrower "
        "read_artifact scope inside them (a file or sub-folder path). Do not request any other "
        "operation. Outputs must NOT include an 'artifact' field (that would imply a write). "
        f"Use at most {max_tasks} tasks. Every objective criterion must appear in 'completion'. "
        f"Allowed grants: {json.dumps(allowed)}"
    )


def _handoff_context(successor: Participant, lead: Participant) -> str:
    return (
        "Pilot context: the plan is installed under an owner-approved read-only mandate. "
        f"The colleague {successor.id!r} belongs to a different model family "
        f"({model_family(successor)}) than you ({model_family(lead)}). Handing off is useful when "
        "the next phase benefits from an independent perspective, such as cross-checking the "
        "findings. Decide on the merits and explain why."
    )


def run_readonly_pilot(
    objective: Objective,
    participants: Sequence[Participant],
    grants: Sequence[Capability],
    *,
    db_path: Path | str,
    confirm_lead: Callable[[str, str, tuple[str, ...]], str | None],
    approve_mandate: Callable[[Mandate, Plan], bool],
    adapter: ReadOnlyLeadAdapter | None = None,
    workspace: TurnWorkspace = "",
    provider_signals: Callable[[str], ProviderSignals | None] | None = None,
    advisor_id: str | None = None,
    max_tasks: int = 4,
    mandate_minutes: int = 30,
    handoff_ttl_seconds: int = 600,
    clock: Callable[[], datetime] | None = None,
) -> PilotResult:
    """Run the read-only governance pilot and return measured, auditable results.

    `confirm_lead(recommended_id, rationale, candidates)` returns the lead the owner
    confirms (the recommended one or another candidate) or `None` to stop.
    `approve_mandate(mandate, plan)` returns whether the owner approves the read-only
    mandate. Neither callback is used for the handoff, which the colleagues agree on.
    """
    pair = tuple(participants)
    if len(pair) != 2:
        raise ValueError("the pilot needs exactly two participants")
    if len({p.id for p in pair}) != 2:
        raise ValueError("participant IDs must differ")
    if model_family(pair[0]) == model_family(pair[1]):
        raise ValueError("the pilot needs two different model families")
    grants = tuple(grants)
    if not grants or any(g.operation != Operation.READ_ARTIFACT for g in grants):
        raise ValueError("pilot grants must be a nonempty set of read_artifact capabilities")
    for grant in grants:
        if grant.resource not in objective.resources:
            raise ValueError("pilot grant resource must be declared on the objective")
        covers(grant, grant)  # Validate even when the host supplies an empty snapshot.
    by_id = {p.id: p for p in pair}
    advisor = by_id[advisor_id] if advisor_id is not None else pair[0]

    lead_adapter = adapter if adapter is not None else ReadOnlyLeadAdapter(timeout_seconds=300.0, clock=clock)
    journal = WorkflowJournal(db_path, clock=clock)
    host = _PilotHost(journal, provider_signals)
    coordinator = WorkflowCoordinator(host, actor_id="pilot-coordinator")
    candidates = tuple(ProviderEligibility("lead", p.id, (_DATA_CLASS,)) for p in pair)
    oid = objective.objective_id
    owner = objective.owner_id
    result = PilotResult(oid, pair)
    started = time.monotonic()

    def call(phase: str, who: Participant, fn: Callable[[], Any]) -> Any:
        candidate = next(c for c in candidates if c.provider_id == who.id)
        try:
            denial = host.lead_denial(who.id, objective, candidate=candidate)
        except ValueError as exc:
            raise PilotError(phase, str(exc)) from exc
        if denial:
            raise PilotError(phase, denial)
        if len(result.calls) >= MAX_PILOT_CALLS:
            raise PilotError(phase, "Pilot turn limit reached.")
        t0 = time.monotonic()
        try:
            proposal = fn()
        except LeadTurnRefusedError as exc:
            raise PilotError(phase, str(exc)) from exc
        except LeadAdapterError as exc:
            kind = "provider_unavailable" if isinstance(exc, LeadProviderUnavailableError) else "invalid_output"
            result.calls.append(PilotCall(
                phase, who.id, who.provider, who.model, False, round(time.monotonic() - t0, 3),
                tokens_in=exc.turn.tokens_in if exc.turn else None,
                tokens_out=exc.turn.tokens_out if exc.turn else None,
                error=str(exc)[:600], error_kind=kind,
            ))
            raise PilotError(phase, f"{who.id} failed during {phase}: {exc}") from exc
        result.calls.append(PilotCall(
            phase, who.id, who.provider, who.model, True, round(proposal.duration_seconds, 3),
            proposal.tokens_in, proposal.tokens_out,
            rationale=_rationale_of(proposal),
        ))
        return proposal

    try:
        journal.append(
            oid, EventKind.OBJECTIVE_REGISTERED, asdict(objective),
            event_id=f"{oid}:register", actor_id=owner, expected_sequence=0,
            reason="Owner registered the read-only pilot objective.",
        )

        # 1. Real colleague recommends the initial lead.
        rec = call("lead_recommend", advisor, lambda: lead_adapter.recommend_initial_lead(
            advisor, objective, [p.id for p in pair], workspace=workspace, grants=grants,
        ))
        result.recommended_lead_id = rec.recommended_lead_id
        view = coordinator.recommend_lead(
            oid, candidates, preferred_lead_id=rec.recommended_lead_id,
            reason=f"{advisor.id} recommended {rec.recommended_lead_id}: {rec.rationale}",
            recommendation_id=f"{oid}:rec-1",
        )
        result.stage_reached = "lead_recommended"

        # 2. Owner confirmation (human decision through the callback).
        chosen = confirm_lead(rec.recommended_lead_id, rec.rationale, tuple(p.id for p in pair))
        if chosen is None:
            raise PilotError("lead_confirm", "Owner did not confirm a lead.")
        if chosen not in by_id:
            raise PilotError("lead_confirm", f"Owner chose unknown lead {chosen!r}.")
        view = coordinator.confirm_lead(
            oid, view.lead_recommendation.recommendation_id, owner_id=owner,
            decision_id=f"{oid}:confirm-1", lead_id=chosen, candidates=candidates,
        )
        result.confirmed_lead_id = chosen
        result.owner_override = chosen != rec.recommended_lead_id
        result.stage_reached = "lead_confirmed"
        lead = by_id[chosen]
        successor = next(p for p in pair if p.id != lead.id)

        # 3. Confirmed lead proposes a plan; it must be read-only before installation.
        proposal = call("lead_plan", lead, lambda: lead_adapter.propose_plan(
            lead, objective, lead_epoch=1, workspace=workspace, grants=grants,
            context=_plan_context(grants, max_tasks),
        ))
        plan = proposal.plan
        denial = readonly_plan_denial(plan, grants)
        if denial is None and len(plan.tasks) > max_tasks:
            denial = f"Plan has {len(plan.tasks)} tasks; the pilot allows {max_tasks}."
        if denial is not None:
            coordinator._record_rejection(oid, "initial_plan", plan, denial, lead.id)
            raise PilotError("plan_policy", denial)
        coordinator.install_plan(plan, actor_id=lead.id, reason=f"Lead rationale: {proposal.rationale}")
        result.plan_rationale = proposal.rationale
        result.plan_task_ids = tuple(task.task_id for task in plan.tasks)
        result.stage_reached = "plan_installed"

        # 4. Owner approves a read-only mandate (exact digest-bound gate).
        now = journal.clock()
        mandate = Mandate(
            oid, f"{oid}:mandate", 1, plan.revision, owner, f"{oid}:mandate-gate-1",
            (now + timedelta(minutes=mandate_minutes)).isoformat(),
            BudgetLimits(max_tasks, 2, 1, 1, 1, 600, {LEAD_TURN_UNIT: MAX_PILOT_CALLS}),
            tuple(grants), candidates, allowed_replanning=False,
        )
        if not approve_mandate(mandate, plan):
            raise PilotError("mandate_approve", "Owner did not approve the read-only mandate.")
        gate = GateDecision(
            mandate.decision_id, owner, oid, mandate.revision, request_digest(mandate),
            (now + timedelta(minutes=10)).isoformat(),
        )
        view = coordinator.approve_mandate(mandate, gate, owner_id=owner)
        if view.state != WorkflowState.ACTIVE:
            raise PilotError("mandate_approve", f"Mandate did not activate the workflow (state={view.state}).")
        result.stage_reached = "mandate_active"

        # 5. Lead decides on a handoff; the successor accepts or declines. No human click.
        handoff = call("lead_handoff_offer", lead, lambda: lead_adapter.propose_handoff(
            lead, view, [successor.id], workspace=workspace,
            context=_handoff_context(successor, lead), max_ttl_seconds=handoff_ttl_seconds,
        ))
        if not handoff.should_handoff:
            result.handoff_outcome = "retained"
            result.stage_reached = "handoff_retained"
            journal.append(
                oid, EventKind.NOTE, {"handoff_retained": True, "lead_id": lead.id},
                event_id=f"{oid}:handoff-retained", actor_id=lead.id,
                expected_sequence=view.sequence, reason=f"Lead retained leadership: {handoff.reason}",
            )
        else:
            result.handoff_offered = True
            ttl = min(handoff.ttl_seconds, handoff_ttl_seconds)
            view = coordinator.offer_handoff(
                oid, successor.id, outgoing_lead_id=lead.id, reason=handoff.reason,
                expires_at=(journal.clock() + timedelta(seconds=ttl)).isoformat(),
                offer_id=f"{oid}:handoff-1",
            )
            offer = view.handoffs[f"{oid}:handoff-1"].offer
            result.stage_reached = "handoff_offered"
            review = call("lead_handoff_decide", successor, lambda: lead_adapter.decide_handoff(
                successor, view, offer, workspace=workspace,
            ))
            view = coordinator.respond_to_handoff(review.decision)
            result.handoff_outcome = str(view.handoffs[offer.offer_id].outcome)
            result.stage_reached = "handoff_resolved"
    except PilotError as exc:
        result.failure_stage, result.failure = exc.stage, str(exc)
    except ValueError as exc:
        # Coordinator refusals (stale state, ineligible lead, invalid plan) are findings too.
        result.failure_stage, result.failure = result.stage_reached or "coordinator", f"Coordinator refused: {exc}"
    finally:
        _close(coordinator, journal, oid, owner)
        result.wall_seconds = time.monotonic() - started

    final = coordinator._load(oid) if journal.events(oid) else None
    if final is not None:
        result.final_lead_id = final.active_lead_id or ""
        result.final_lead_epoch = final.active_lead_epoch
        result.final_state = str(final.state)
        result.trace = export_workflow_trace(journal, oid)
    return result


def _rationale_of(proposal: Any) -> str:
    for attr in ("rationale", "reason"):
        value = getattr(proposal, attr, "")
        if isinstance(value, str) and value:
            return value[:600]
    return ""


def _close(coordinator: WorkflowCoordinator, journal: WorkflowJournal, oid: str, owner: str) -> None:
    """Stop the pilot workflow so nothing can be dispatched later from this journal."""
    if not journal.events(oid):
        return
    view = coordinator._load(oid)
    if view.state in (WorkflowState.NEW, WorkflowState.PLANNING):
        return
    try:
        coordinator.request_stop(oid, owner_id=owner)
        coordinator.advance(oid)
    except ValueError:
        pass


def render_pilot_markdown(report: Mapping[str, Any]) -> str:
    """Render a pilot report (from `PilotResult.to_dict()`) as concise Markdown."""
    def tokens(row: Mapping[str, Any], calls: Sequence[Mapping[str, Any]]) -> str:
        values = []
        for key in ("tokens_in", "tokens_out"):
            legacy_gap = report.get("version", 1) == 1 and any(c[key] == 0 for c in calls)
            values.append("unknown" if row[key] is None or legacy_gap else str(row[key]))
        return "/".join(values)

    lines = [
        f"# Read-only pilot: `{report['objective_id']}`",
        "",
        f"- **Succeeded:** {report['succeeded']} (stage reached: `{report['stage_reached']}`)",
        "- **Participants:** " + ", ".join(
            f"`{p['id']}` ({p['provider']}, `{p['model'] or 'default'}`)" for p in report["participants"]
        ),
        f"- **Recommended / confirmed lead:** `{report['recommended_lead_id']}` / "
        f"`{report['confirmed_lead_id']}`" + (" (owner override)" if report["owner_override"] else ""),
        f"- **Plan tasks:** {', '.join(f'`{t}`' for t in report['plan_task_ids']) or 'none'}",
        f"- **Handoff:** offered={report['handoff_offered']}, outcome=`{report['handoff_outcome'] or 'n/a'}`",
        f"- **Final lead / epoch / state:** `{report['final_lead_id']}` / `{report['final_lead_epoch']}` / "
        f"`{report['final_state']}`",
        f"- **Wall time:** {report['wall_seconds']} s",
    ]
    if "reservation_unit" in report:
        lines.append(f"- **Turn budget:** {len(report['calls'])}/{report['turn_limit']} {report['reservation_unit']}")
    if report["failure_stage"]:
        lines.append(f"- **Stopped at:** `{report['failure_stage']}` — {report['failure']}")
    lines.extend(["", "## Model calls", "", "| Phase | Participant | Model | OK | Seconds | Tokens in/out | Note |",
                  "|---|---|---|---|---|---|---|"])
    for c in report["calls"]:
        note = (c["error_kind"] + ": " + c["error"]) if not c["ok"] else c["rationale"]
        note = note.replace("|", "/").replace("\n", " ")[:220]
        lines.append(
            f"| `{c['phase']}` | `{c['participant_id']}` | `{c['model'] or 'default'}` | {c['ok']} | "
            f"{c['duration_seconds']} | {tokens(c, [c])} | {note} |"
        )
    lines.extend(["", "## Per provider", ""])
    for provider, stats in report["per_provider"].items():
        calls = [c for c in report["calls"] if c["provider"] == provider]
        lines.append(
            f"- `{provider}`: {stats['calls']} calls, {stats['failures']} failed, {stats['seconds']} s, "
            f"tokens {tokens(stats, calls)}"
        )
    lines.append("")
    return "\n".join(lines)


def write_pilot_outputs(result: PilotResult, output_dir: Path | str) -> tuple[Path, Path]:
    """Write `<id>.pilot.json` (report + trace) and `<id>.pilot.md` (report + trace timeline)."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = result.to_dict()
    json_path = out / f"{result.objective_id}.pilot.json"
    md_path = out / f"{result.objective_id}.pilot.md"
    json_path.write_text(
        json.dumps({"report": report, "trace": result.trace}, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    markdown = render_pilot_markdown(report)
    if result.trace:
        markdown += "\n" + render_workflow_trace_markdown(result.trace)
    md_path.write_text(markdown, encoding="utf-8")
    return json_path, md_path


def default_pilot_id(now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%S")
    return f"pilot-{stamp}-{new_id()[:6]}"
