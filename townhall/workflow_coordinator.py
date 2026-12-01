"""Drive an admitted workflow using the durable offline simulator."""

from dataclasses import asdict

from .workflow import AttemptKey, AttemptRequest, TaskState, WorkflowState, new_id, require_text
from .workflow_fake import FakeHost, FakeReviewer
from .workflow_store import AttemptRecord, AttemptSettlement, EventKind, HostOutcome, JournalConflict, WorkflowView

_CLOSED_WORKFLOWS = {WorkflowState.COMPLETED, WorkflowState.FAILED, WorkflowState.CANCELLED}
_FAILED_TASKS = {TaskState.FAILED, TaskState.BLOCKED, TaskState.CANCELLED}
_CLOSED_TASKS = _FAILED_TASKS | {TaskState.ACCEPTED}


class WorkflowCoordinator:
    """Advance the journal until it needs another fake host observation."""

    def __init__(self, host: FakeHost, reviewer: FakeReviewer | None = None, *, actor_id: str = "coordinator"):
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
            except JournalConflict:
                # Another writer advanced the journal. Decide again from its latest state.
                continue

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
        *, cause_id: str | None = None, actor_id: str | None = None,
    ) -> bool:
        self.journal.append(
            view.objective.objective_id, kind, payload, event_id=new_id(), actor_id=actor_id or self.actor_id,
            expected_sequence=view.sequence, reason=reason, cause_id=cause_id,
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
            return self._schedule(view, len(outstanding))
        return False

    def _reconcile(self, view: WorkflowView, attempt: AttemptRecord) -> bool:
        request = attempt.request
        if request.host_id != self.host.host_id:
            raise ValueError("the offline coordinator can only reconcile fake host attempts")
        observation = self.host.lookup(request.key)
        if observation is None and attempt.job_id is not None:
            raise ValueError("the fake host lost a bound job")
        if view.state == WorkflowState.STOPPING and not isinstance(observation, AttemptSettlement):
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
                raise ValueError("the host observed a different attempt")
            return self._record(
                view, EventKind.ATTEMPT_SETTLED, asdict(observation), f"Fake host outcome: {observation.outcome}.",
                cause_id=observation.observation_id,
            )
        if isinstance(observation, str):
            if observation == attempt.job_id:
                return False
            return self._record(view, EventKind.ATTEMPT_BOUND, {"key": asdict(request.key), "job_id": observation},
                                "Observed the fake host job.")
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

    def _schedule(self, view: WorkflowView, outstanding: int) -> bool:
        plan = view.plan
        if plan is None:
            return False
        mandate = view.mandate
        has_slot = (
            mandate is not None and mandate.plan_revision == plan.revision
            and outstanding < mandate.limits.max_concurrent_attempts
        )
        attempts = {attempt.request.key.task_id: attempt for attempt in view.attempts.values()}
        for task in plan.tasks:
            task_id = task.task_id
            state = view.task_states[task_id]
            if state in (TaskState.REVIEWING, TaskState.UNSUCCESSFUL):
                result = attempts[task_id].settlement
                if state == TaskState.UNSUCCESSFUL:
                    return self._set_task(
                        view, task_id, TaskState.FAILED, "Unsuccessful task closed without a retry.",
                        cause_id=result.result_id if result.outcome == HostOutcome.SUCCEEDED else result.observation_id,
                    )
                accepted = self.reviewer.accepts(task, result)
                return self._set_task(
                    view, task_id, TaskState.ACCEPTED if accepted else TaskState.UNSUCCESSFUL,
                    "Accepted by fake reviewer." if accepted else "Rejected by fake reviewer.",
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
            if has_slot:
                request = AttemptRequest(
                    AttemptKey(view.objective.objective_id, task_id, 1),
                    plan.revision, mandate.revision, plan.lead_epoch,
                    self.host.host_id, self.host.worker_id, dict.fromkeys(mandate.limits.cost, 0),
                )
                return self._record(view, EventKind.ATTEMPT_RESERVED, asdict(request), "Reserved a fake worker slot.")

        if outstanding or any(state not in _CLOSED_TASKS for state in view.task_states.values()):
            return False
        unmet = [
            binding.criterion_id for binding in plan.completion
            if any(view.task_states[ref.task_id] != TaskState.ACCEPTED for ref in binding.outputs)
        ]
        state = WorkflowState.FAILED if unmet else WorkflowState.COMPLETED
        reason = "Unmet objective criteria: " + ", ".join(unmet) if unmet else "All required outputs passed fake review."
        return self._record(view, EventKind.WORKFLOW_STATE_CHANGED, {"state": state}, reason)
