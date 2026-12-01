"""Drive an admitted workflow against a versioned host or the offline simulator."""

from dataclasses import asdict
from datetime import datetime
from typing import Iterable, Protocol

from .workflow import (
    AttemptKey,
    AttemptRequest,
    HandoffDecision,
    HandoffOffer,
    HandoffOutcome,
    LeadRecommendation,
    Mandate,
    Plan,
    ProviderEligibility,
    Task,
    TaskState,
    WorkflowState,
    new_id,
    require_text,
    validate_plan,
)
from .workflow_fake import FakeReviewer
from .workflow_host import HostReconciliationError, WorkflowHost
from .workflow_policy import GateDecision, amendment_denial, needs_attempt_gate, write_conflict
from .workflow_store import (
    AttemptRecord,
    AttemptSettlement,
    EventKind,
    HostOutcome,
    JournalConflict,
    MandateUnavailable,
    WorkflowView,
)

_CLOSED_WORKFLOWS = {WorkflowState.COMPLETED, WorkflowState.FAILED, WorkflowState.CANCELLED}
_FAILED_TASKS = {TaskState.FAILED, TaskState.BLOCKED, TaskState.CANCELLED}
_CLOSED_TASKS = _FAILED_TASKS | {TaskState.ACCEPTED}


class TaskReviewer(Protocol):
    def accepts(self, task: Task, result: AttemptSettlement) -> bool: ...


class WorkflowCoordinator:
    """Advance the journal against a FakeHost or versioned HostRunnerAdapter."""

    def __init__(self, host: WorkflowHost, reviewer: TaskReviewer | None = None, *, actor_id: str = "coordinator"):
        require_text(actor_id, "coordinator ID")
        self.host = host
        self.reviewer = reviewer if reviewer is not None else FakeReviewer()
        self.journal = host.journal
        self.actor_id = actor_id

    def advance(self, objective_id: str) -> WorkflowView:
        """Reconcile and schedule until no further progress is possible."""
        while True:
            view = self._load(objective_id)
            try:
                if not self._step(view):
                    return view
            except (JournalConflict, MandateUnavailable):
                # Another writer or the clock changed what can be reserved.
                continue

    def recommend_lead(
        self,
        objective_id: str,
        candidates: Iterable[ProviderEligibility],
        *,
        preferred_lead_id: str | None = None,
        reason: str | None = None,
        recommendation_id: str | None = None,
        event_id: str | None = None,
    ) -> WorkflowView:
        """Recommend an eligible initial lead and record why for owner confirmation."""
        candidate_list = tuple(candidates)
        if not candidate_list:
            raise ValueError("at least one lead candidate is required")
        while True:
            view = self._load(objective_id)
            if view.state != WorkflowState.NEW or view.lead_epoch is not None:
                raise ValueError("lead recommendation is only allowed before confirmation")
            eligible: list[str] = []
            skipped: list[str] = []
            lead_ids = {item.provider_id for item in candidate_list if item.role == "lead"}
            seen: set[tuple[str, str]] = set()
            for item in candidate_list:
                if item.role != "lead" and item.provider_id in lead_ids:
                    continue
                pair = (item.role, item.provider_id)
                if pair in seen:
                    continue
                seen.add(pair)
                denial = self.host.lead_denial(item.provider_id, view.objective, candidate=item)
                if denial is None:
                    eligible.append(item.provider_id)
                else:
                    skipped.append(f"{item.provider_id} ({denial})")
            if not eligible:
                raise ValueError("No eligible lead candidate: " + "; ".join(skipped))
            chosen = preferred_lead_id if preferred_lead_id is not None else eligible[0]
            if chosen not in eligible:
                raise ValueError(f"Preferred lead {chosen!r} is not eligible.")
            explanation = reason or (
                f"Recommended {chosen} from eligible lead candidates ({', '.join(eligible)})."
                + (f" Skipped ineligible: {', '.join(skipped)}." if skipped else "")
            )
            recommendation = LeadRecommendation(
                objective_id, recommendation_id or new_id(), chosen, explanation, tuple(eligible),
            )
            try:
                self._record(
                    view, EventKind.LEAD_RECOMMENDED, asdict(recommendation), explanation,
                    event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(objective_id)

    def confirm_lead(
        self,
        objective_id: str,
        recommendation_id: str,
        *,
        owner_id: str,
        decision_id: str,
        lead_id: str | None = None,
        candidates: Iterable[ProviderEligibility] = (),
        event_id: str | None = None,
    ) -> WorkflowView:
        """Record authenticated owner confirmation of the initial lead (epoch 1)."""
        candidate_map = {item.provider_id: item for item in candidates if item.role == "lead"}
        while True:
            view = self._load(objective_id)
            if owner_id != view.objective.owner_id:
                raise ValueError("only the authenticated workflow owner can confirm the initial lead")
            rec = view.lead_recommendation
            if view.state != WorkflowState.NEW or rec is None or view.lead_epoch is not None:
                raise ValueError("lead confirmation requires an open recommendation")
            if rec.recommendation_id != recommendation_id:
                raise ValueError("confirmation does not match the active lead recommendation")
            chosen = lead_id if lead_id is not None else rec.lead_id
            if chosen in candidate_map:
                denial = self.host.lead_denial(chosen, view.objective, candidate=candidate_map[chosen])
                if denial:
                    raise ValueError(denial)
            else:
                if rec.candidates and chosen not in rec.candidates:
                    raise ValueError(f"Confirmed lead {chosen!r} is not in the eligible candidates.")
                if self.host.provider_facts(chosen) is not None:
                    classes = tuple(dict.fromkeys(
                        c for r in view.objective.resources
                        if isinstance((c := self.host.resource_classes.get(r, "public")), str)
                    ))
                    denial = self.host.lead_denial(
                        chosen, view.objective,
                        candidate=ProviderEligibility("lead", chosen, classes),
                    )
                    if denial:
                        raise ValueError(denial)
            payload = {
                "recommendation_id": recommendation_id,
                "lead_id": chosen,
                "decision_id": decision_id,
                "epoch": 1,
            }
            try:
                self._record(
                    view, EventKind.LEAD_CONFIRMED, payload,
                    f"Owner confirmed initial lead {chosen} at epoch 1.",
                    actor_id=owner_id, cause_id=recommendation_id, event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(objective_id)

    def override_lead(
        self,
        objective_id: str,
        new_lead_id: str,
        *,
        owner_id: str,
        decision_id: str,
        reason: str = "Owner overrode the active lead.",
        candidate: ProviderEligibility | None = None,
        event_id: str | None = None,
    ) -> WorkflowView:
        """Record an authenticated owner lead override with a fresh epoch."""
        while True:
            view = self._load(objective_id)
            if owner_id != view.objective.owner_id:
                raise ValueError("only the authenticated workflow owner can override the lead")
            if view.state in _CLOSED_WORKFLOWS or view.state == WorkflowState.STOPPING:
                raise ValueError("cannot override the lead on a stopping or closed workflow")
            if view.active_lead_epoch is None:
                raise ValueError("cannot override lead before an initial lead exists")
            if view.mandate is not None:
                denial = self.host.lead_denial(new_lead_id, view.objective, mandate=view.mandate)
                if denial:
                    raise ValueError(denial)
            elif candidate is not None:
                denial = self.host.lead_denial(new_lead_id, view.objective, candidate=candidate)
                if denial:
                    raise ValueError(denial)
            payload = {
                "lead_id": new_lead_id,
                "previous_lead_id": view.active_lead_id,
                "decision_id": decision_id,
                "epoch": view.active_lead_epoch + 1,
            }
            try:
                self._record(
                    view, EventKind.LEAD_OVERRIDDEN, payload, reason,
                    actor_id=owner_id, event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(objective_id)

    def install_plan(
        self, plan: Plan, *, actor_id: str | None = None, reason: str = "Initial workflow plan.",
        event_id: str | None = None,
    ) -> WorkflowView:
        """Install the confirmed initial lead's validated plan before owner mandate approval."""
        actor = actor_id or plan.proposer_id
        while True:
            view = self._load(plan.objective_id)
            denial: str | None = None
            if view.state != WorkflowState.PLANNING or view.plan is not None:
                denial = "Initial plan installation requires a workflow in planning with no active plan."
            elif view.lead_id is None or view.lead_epoch is None:
                denial = "Initial lead must be confirmed by the owner before installing a plan."
            elif actor != plan.proposer_id or actor != view.lead_id:
                denial = "Only the confirmed active lead can propose the initial plan."
            elif plan.lead_epoch != view.lead_epoch:
                denial = "Initial plan references a stale lead epoch."
            elif plan.revision != 1 or plan.parent_revision is not None:
                denial = "Initial plan must be revision 1 with no parent."
            else:
                try:
                    validate_plan(view.objective, plan)
                except ValueError as exc:
                    denial = f"Invalid initial plan: {exc}."
            if denial is not None:
                self._record_rejection(view.objective.objective_id, "initial_plan", plan, denial, actor)
                raise ValueError(denial)
            try:
                self._record(
                    view, EventKind.PLAN_INSTALLED, asdict(plan), reason,
                    actor_id=actor, event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(plan.objective_id)

    def offer_handoff(
        self,
        objective_id: str,
        incoming_lead_id: str,
        *,
        outgoing_lead_id: str,
        reason: str,
        expires_at: str,
        offer_id: str | None = None,
        event_id: str | None = None,
    ) -> WorkflowView:
        """Offer leadership to an eligible successor against the current epoch and checkpoint."""
        while True:
            view = self._load(objective_id)
            if view.state != WorkflowState.ACTIVE:
                raise ValueError("handoff offers require an active workflow")
            if view.active_lead_id != outgoing_lead_id or view.active_lead_epoch is None:
                raise ValueError("only the outgoing active lead can offer a handoff")
            if view.plan_revision is None or view.mandate_revision is None:
                raise ValueError("handoff requires an active plan and mandate")
            offer = HandoffOffer(
                offer_id or new_id(),
                objective_id,
                outgoing_lead_id,
                incoming_lead_id,
                view.active_lead_epoch,
                view.plan_revision,
                view.mandate_revision,
                view.sequence,
                expires_at,
                reason,
            )
            try:
                self._record(
                    view, EventKind.HANDOFF_OFFERED, asdict(offer), reason,
                    actor_id=outgoing_lead_id, event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(objective_id)

    def respond_to_handoff(
        self,
        decision: HandoffDecision,
        *,
        actor_id: str | None = None,
        pause_on_failure: bool = True,
        event_id: str | None = None,
    ) -> WorkflowView:
        """Commit an agreed handoff by epoch, or close and pause on refusal, expiry or unavailability."""
        actor = actor_id or decision.successor_id
        while True:
            view = self._load(decision.objective_id)
            record = view.handoffs.get(decision.offer_id)
            if record is None:
                raise ValueError("unknown handoff offer")
            if record.outcome != HandoffOutcome.OPEN:
                if record.decision == decision:
                    return view
                raise ValueError(f"handoff offer is already {record.outcome}")
            offer = record.offer
            if actor != offer.incoming_lead_id or decision.successor_id != offer.incoming_lead_id:
                raise ValueError("only the named successor can respond to this handoff offer")
            if (
                offer.outgoing_lead_id, offer.expected_epoch, offer.plan_revision, offer.mandate_revision,
            ) != (
                view.active_lead_id, view.active_lead_epoch, view.plan_revision, view.mandate_revision,
            ):
                raise ValueError("handoff offer references a stale lead, epoch, plan or mandate")
            if decision.observed_sequence < offer.checkpoint_sequence or decision.observed_sequence > view.sequence:
                raise ValueError("successor must observe the handoff checkpoint")
            now = self.journal.clock()
            if now >= datetime.fromisoformat(offer.expires_at):
                payload = {
                    "offer_id": offer.offer_id,
                    "outcome": HandoffOutcome.EXPIRED,
                    "decision": asdict(decision),
                    "new_epoch": None,
                    "pause_workflow": pause_on_failure,
                }
                resolve_actor = self.actor_id
                reason = "Handoff offer expired before commit."
            elif not decision.accepted:
                payload = {
                    "offer_id": offer.offer_id,
                    "outcome": HandoffOutcome.DECLINED,
                    "decision": asdict(decision),
                    "new_epoch": None,
                    "pause_workflow": pause_on_failure,
                }
                resolve_actor = actor
                reason = decision.reason or "Successor declined the handoff offer."
            else:
                denial = "Workflow has an unresolved policy violation." if view.policy_hold else view.mandate_denial(now)
                if denial is None:
                    denial = self.host.lead_denial(offer.incoming_lead_id, view.objective, mandate=view.mandate)
                if denial is not None:
                    payload = {
                        "offer_id": offer.offer_id,
                        "outcome": HandoffOutcome.UNAVAILABLE,
                        "decision": asdict(decision),
                        "new_epoch": None,
                        "pause_workflow": pause_on_failure,
                    }
                    resolve_actor = self.actor_id
                    reason = denial
                else:
                    payload = {
                        "offer_id": offer.offer_id,
                        "outcome": HandoffOutcome.ACCEPTED,
                        "decision": asdict(decision),
                        "new_epoch": offer.expected_epoch + 1,
                        "pause_workflow": False,
                    }
                    resolve_actor = actor
                    reason = decision.reason or "Successor accepted the handoff offer."
            try:
                self._record(
                    view, EventKind.HANDOFF_RESOLVED, payload, reason,
                    actor_id=resolve_actor, cause_id=offer.offer_id, event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(decision.objective_id)

    def propose_amendment(
        self,
        plan: Plan,
        *,
        actor_id: str | None = None,
        reason: str = "In-mandate plan amendment.",
        event_id: str | None = None,
    ) -> WorkflowView:
        """Admit a bounded in-mandate amendment from the active lead, or record its rejection."""
        actor = actor_id or plan.proposer_id
        while True:
            view = self._load(plan.objective_id)
            now = self.journal.clock()
            denial: str | None = None
            if view.state != WorkflowState.ACTIVE:
                denial = "Plan amendments require an active workflow."
            elif actor != plan.proposer_id or actor != view.active_lead_id:
                denial = "Only the active lead can propose a plan amendment."
            else:
                historical_ids = {task.task_id for rev in view.plans.values() for task in rev.tasks}
                denial = amendment_denial(
                    view.objective, view.plan, plan, view.mandate, now, historical_ids,
                    active_lead_id=view.active_lead_id, active_lead_epoch=view.active_lead_epoch,
                    revoked=view.mandate_revoked, policy_hold=view.policy_hold,
                )
                if denial is None:
                    try:
                        view._check_plan_history(plan)
                    except ValueError as exc:
                        denial = str(exc)
                if denial is None:
                    denial = self.host.lead_denial(actor, view.objective, mandate=view.mandate)
            if denial is not None:
                self._record_rejection(plan.objective_id, "plan_amendment", plan, denial, actor)
                raise ValueError(denial)
            try:
                self._record(
                    view, EventKind.PLAN_INSTALLED, asdict(plan), reason,
                    actor_id=actor, event_id=event_id,
                )
            except JournalConflict:
                continue
            return self._load(plan.objective_id)

    def _record_rejection(self, objective_id: str, proposal_kind: str, plan: Plan, reason: str, actor_id: str) -> None:
        payload = {
            "rejected_proposal": proposal_kind,
            "proposer_id": plan.proposer_id,
            "proposed_revision": plan.revision,
            "parent_revision": plan.parent_revision,
            "lead_epoch": plan.lead_epoch,
        }
        while True:
            view = self._load(objective_id)
            try:
                self._record(view, EventKind.NOTE, payload, reason, actor_id=actor_id)
                return
            except JournalConflict:
                continue

    def approve_mandate(self, mandate: Mandate, decision: GateDecision, *, owner_id: str) -> WorkflowView:
        """Install the exact owner-approved mandate and reopen paused admission."""
        return self._owner_event(mandate.objective_id, owner_id, EventKind.MANDATE_INSTALLED,
                                 asdict(mandate) | {"gate_decision": asdict(decision)}, "Owner approved the mandate.")

    def approve_attempt(self, decision: GateDecision, *, owner_id: str) -> WorkflowView:
        """Resume with a single-use decision for the request in pending_gate."""
        return self._owner_event(decision.objective_id, owner_id, EventKind.ATTEMPT_APPROVED, asdict(decision),
                                 "Owner approved the pending attempt.")

    def revoke_mandate(self, objective_id: str, revision: int, *, owner_id: str) -> WorkflowView:
        """Fence the named mandate revision before cancelling simulated jobs."""
        return self._owner_event(objective_id, owner_id, EventKind.MANDATE_REVOKED, {"revision": revision},
                                 "Owner revoked the mandate.")

    def request_resume(self, objective_id: str, *, owner_id: str) -> WorkflowView:
        while True:
            view = self._load(objective_id)
            if owner_id != view.objective.owner_id:
                raise ValueError("only the workflow owner can resume it")
            if view.state != WorkflowState.PAUSED:
                return view
            if view.pending_gate is not None:
                raise ValueError("the pending attempt requires an exact owner decision")
            denial = view.mandate_denial(self.journal.clock())
            if denial or view.policy_hold:
                raise ValueError(denial or "workflow has an unresolved policy violation")
            try:
                self._record(view, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.ACTIVE},
                             "Owner resumed the workflow.", actor_id=owner_id)
            except JournalConflict:
                continue
            return self._load(objective_id)

    def _owner_event(self, objective_id: str, owner_id: str, kind: EventKind, payload: dict, reason: str) -> WorkflowView:
        while True:
            view = self._load(objective_id)
            if owner_id != view.objective.owner_id:
                raise ValueError("only the authenticated workflow owner can record this decision")
            try:
                self._record(view, kind, payload, reason, actor_id=owner_id)
            except JournalConflict:
                continue
            return self._load(objective_id)

    def request_stop(self, objective_id: str, *, owner_id: str) -> WorkflowView:
        """Record Stop before cancelling jobs. The caller supplies the authenticated owner."""
        while True:
            view = self._load(objective_id)
            if owner_id != view.objective.owner_id:
                raise ValueError("only the workflow owner can stop it")
            if view.state in _CLOSED_WORKFLOWS or view.state == WorkflowState.STOPPING:
                return view
            try:
                self._record(
                    view, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.STOPPING},
                    "Owner requested Stop.", actor_id=owner_id,
                )
            except JournalConflict:
                continue
            return self._load(objective_id)

    def _load(self, objective_id: str) -> WorkflowView:
        view = self.journal.load(objective_id)
        if view is None:
            raise ValueError(f"unknown objective: {objective_id!r}")
        return view

    def _record(
        self, view: WorkflowView, kind: EventKind, payload: dict, reason: str,
        *, cause_id: str | None = None, actor_id: str | None = None, event_id: str | None = None,
    ) -> bool:
        self.journal.append(
            view.objective.objective_id, kind, payload, event_id=event_id or new_id(),
            actor_id=actor_id or self.actor_id, expected_sequence=view.sequence, reason=reason, cause_id=cause_id,
        )
        return True

    def _set_task(
        self, view: WorkflowView, task_id: str, state: TaskState, reason: str, *, cause_id: str | None = None,
    ) -> bool:
        return self._record(view, EventKind.TASK_STATE_CHANGED, {"task_id": task_id, "state": state},
                            reason, cause_id=cause_id)

    def _step(self, view: WorkflowView) -> bool:
        if view.state not in (WorkflowState.ACTIVE, WorkflowState.PAUSED, WorkflowState.STOPPING):
            return False
        outstanding = [attempt for attempt in view.attempts.values() if attempt.settlement is None]
        for attempt in outstanding:
            if self._reconcile(view, attempt):
                return True
        if view.state == WorkflowState.STOPPING:
            return self._stop(view, outstanding)
        if view.state == WorkflowState.ACTIVE:
            return self._schedule(view, outstanding)
        return False

    def _reconcile(self, view: WorkflowView, attempt: AttemptRecord) -> bool:
        request = attempt.request
        if request.host_id != self.host.host_id:
            raise HostReconciliationError(
                f"Coordinator host {self.host.host_id!r} cannot reconcile attempt for {request.host_id!r}."
            )
        try:
            observation = self.host.lookup(request.key)
            if observation is None and attempt.job_id is not None:
                raise HostReconciliationError(f"Host {self.host.host_id!r} lost bound job {attempt.job_id!r}.")
            should_cancel = view.state == WorkflowState.STOPPING or request.mandate_revision in view.revoked_revisions
            if should_cancel and not isinstance(observation, AttemptSettlement):
                self.host.cancel(request)
                observation = self.host.lookup(request.key)
            elif observation is None and view.state == WorkflowState.ACTIVE:
                self.host.submit(request)
                observation = self.host.lookup(request.key)
                if observation is None:
                    # Admission may have raced with Pause or Stop. Reconcile from the new state.
                    return self._load(view.objective.objective_id).sequence != view.sequence
            if isinstance(observation, AttemptSettlement):
                if observation.key != request.key:
                    raise HostReconciliationError("Host settled a different attempt key.")
                if attempt.job_id is not None and observation.job_id != attempt.job_id:
                    raise HostReconciliationError(
                        f"Host settled job {observation.job_id!r} for attempt bound to {attempt.job_id!r}."
                    )
                return self._record(
                    view, EventKind.ATTEMPT_SETTLED, asdict(observation),
                    observation.reason or f"Host outcome ({self.host.host_id}): {observation.outcome}.",
                    cause_id=observation.observation_id,
                )
            if isinstance(observation, str):
                if attempt.job_id is not None and observation != attempt.job_id:
                    raise HostReconciliationError(
                        f"Host reported job {observation!r} conflicting with bound job {attempt.job_id!r}."
                    )
                if observation == attempt.job_id:
                    return False
                return self._record(
                    view, EventKind.ATTEMPT_BOUND, {"key": asdict(request.key), "job_id": observation},
                    f"Observed bound host job on {self.host.host_id}.",
                )
        except HostReconciliationError as exc:
            if view.state == WorkflowState.ACTIVE:
                return self._pause(view, f"Host reconciliation error: {exc}")
            if view.state == WorkflowState.PAUSED:
                return False
            raise
        return False

    def _stop(self, view: WorkflowView, outstanding: list[AttemptRecord]) -> bool:
        unsettled_tasks = {attempt.request.key.task_id for attempt in outstanding}
        for task_id, state in view.task_states.items():
            if state not in _CLOSED_TASKS and task_id not in unsettled_tasks:
                return self._set_task(view, task_id, TaskState.CANCELLED, "Withdrawn on Stop.")
        if outstanding:
            return False
        return self._record(view, EventKind.WORKFLOW_STATE_CHANGED, {"state": WorkflowState.CANCELLED},
                            "Stop reconciled all outstanding attempts.")

    def _pause(self, view: WorkflowView, reason: str, *, request: AttemptRequest | None = None) -> bool:
        payload = {"state": WorkflowState.PAUSED}
        if request is not None:
            payload["pending_gate"] = asdict(request)
        return self._record(view, EventKind.WORKFLOW_STATE_CHANGED, payload, reason)

    def _schedule(self, view: WorkflowView, outstanding: list[AttemptRecord]) -> bool:
        now = self.journal.clock()
        for record in view.handoffs.values():
            if record.outcome == HandoffOutcome.OPEN and now >= datetime.fromisoformat(record.offer.expires_at):
                return self._record(
                    view,
                    EventKind.HANDOFF_RESOLVED,
                    {
                        "offer_id": record.offer.offer_id,
                        "outcome": HandoffOutcome.EXPIRED,
                        "decision": None,
                        "new_epoch": None,
                        "pause_workflow": True,
                    },
                    "Handoff offer expired before commit.",
                    cause_id=record.offer.offer_id,
                )
        denial = view.mandate_denial(now)
        if denial or view.policy_hold:
            return self._pause(view, denial or "Workflow has an unresolved policy violation.")
        plan = view.plan
        mandate = view.mandate
        limits = mandate.limits
        has_slot = len(outstanding) < limits.max_concurrent_attempts
        attempts = {attempt.request.key.task_id: attempt for attempt in view.attempts.values()}
        approval = view.approved_attempt
        tasks = plan.tasks
        if approval is not None:
            # Results can make another task ready while the owner decides.
            approved_task_id = approval.request.key.task_id
            tasks = sorted(tasks, key=lambda task: task.task_id != approved_task_id)
        for task in tasks:
            task_id = task.task_id
            state = view.task_states[task_id]
            latest = attempts.get(task_id)
            if state in (TaskState.REVIEWING, TaskState.UNSUCCESSFUL):
                result = latest.settlement
                if state == TaskState.UNSUCCESSFUL:
                    retry = (
                        result.outcome in (HostOutcome.FAILED, HostOutcome.SUCCEEDED)
                        and result.key.number < limits.max_attempts_per_task
                    )
                    return self._set_task(
                        view, task_id, TaskState.READY if retry else TaskState.FAILED,
                        "Reconciled attempt can be retried." if retry else "Task failed with no permitted retry.",
                        cause_id=result.result_id if result.outcome == HostOutcome.SUCCEEDED else result.observation_id,
                    )
                accepted = self.reviewer.accepts(task, result)
                return self._set_task(
                    view, task_id, TaskState.ACCEPTED if accepted else TaskState.UNSUCCESSFUL,
                    "Accepted by reviewer." if accepted else "Rejected by reviewer.",
                    cause_id=result.result_id,
                )
            if state not in (TaskState.PENDING, TaskState.READY):
                continue
            prerequisites = [view.task_states[parent] for parent in task.depends_on]
            if _FAILED_TASKS.intersection(prerequisites):
                return self._set_task(view, task_id, TaskState.BLOCKED, "A prerequisite cannot be accepted.")
            if any(parent != TaskState.ACCEPTED for parent in prerequisites):
                continue
            if state == TaskState.PENDING:
                return self._set_task(view, task_id, TaskState.READY, "All prerequisites accepted.")
            number = latest.request.key.number + 1 if latest is not None else 1
            if number > limits.max_attempts_per_task:
                return self._set_task(view, task_id, TaskState.FAILED, "Attempt limit reached.")
            if not has_slot or any(
                write_conflict(task, view._active_task(attempt.request.key.task_id)) for attempt in outstanding
            ):
                continue
            try:
                quote = self.host.quote(mandate, task)
            except ValueError as exc:
                return self._pause(view, str(exc))
            if any(view.budgets[unit].spent + amount > limits.cost[unit] for unit, amount in quote.items()):
                return self._pause(view, "Cost limit reached.")
            if any(
                view.budgets[unit].spent + view.budgets[unit].reserved + amount > limits.cost[unit]
                for unit, amount in quote.items()
            ):
                continue  # Another job may release the capacity when it settles.
            request = AttemptRequest(
                AttemptKey(view.objective.objective_id, task_id, number),
                plan.revision, mandate.revision, view.active_lead_epoch, self.host.host_id, self.host.worker_id, quote,
            )
            if needs_attempt_gate(mandate, task):
                if approval is None or not approval.decision.matches(request, now):
                    return self._pause(view, "Exact owner approval required for this attempt.", request=request)
            return self._record(view, EventKind.ATTEMPT_RESERVED, asdict(request),
                                "Reserved worst-case cost and a worker slot.")

        if outstanding or any(state not in _CLOSED_TASKS for state in view.task_states.values()):
            return False
        unmet = [
            binding.criterion_id for binding in plan.completion
            if any(view.task_states[ref.task_id] != TaskState.ACCEPTED for ref in binding.outputs)
        ]
        state = WorkflowState.FAILED if unmet else WorkflowState.COMPLETED
        reason = "Unmet objective criteria: " + ", ".join(unmet) if unmet else "All required outputs passed review."
        return self._record(view, EventKind.WORKFLOW_STATE_CHANGED, {"state": state}, reason)
