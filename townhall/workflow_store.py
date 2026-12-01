"""SQLite journal and replay for the offline workflow core."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable, Iterable

from .workflow import (
    VERSION,
    AttemptKey,
    AttemptRequest,
    BudgetBalance,
    Mandate,
    Objective,
    Plan,
    Task,
    TaskState,
    WorkflowState,
    require_integer,
    require_text,
    require_version,
    validate_amounts,
    validate_plan,
)
from .workflow_policy import (
    GateDecision,
    mandate_denial,
    needs_attempt_gate,
    requires_mandate_gate,
    write_conflict,
)

_MIGRATIONS = (
    (
        """CREATE TABLE workflow_events (
            objective_id TEXT NOT NULL,
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            event_id TEXT NOT NULL UNIQUE,
            actor_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL,
            cause_id TEXT,
            reason TEXT NOT NULL,
            version INTEGER NOT NULL,
            PRIMARY KEY (objective_id, sequence)
        )""",
    ),
    (
        """CREATE TRIGGER workflow_events_no_update BEFORE UPDATE ON workflow_events
           BEGIN SELECT RAISE(ABORT, 'workflow events are append-only'); END""",
        """CREATE TRIGGER workflow_events_no_delete BEFORE DELETE ON workflow_events
           BEGIN SELECT RAISE(ABORT, 'workflow events are append-only'); END""",
        """CREATE TRIGGER workflow_events_no_replace BEFORE INSERT ON workflow_events
           WHEN EXISTS (SELECT 1 FROM workflow_events
                        WHERE event_id = NEW.event_id
                           OR (objective_id = NEW.objective_id AND sequence = NEW.sequence))
           BEGIN SELECT RAISE(ABORT, 'workflow events are append-only'); END""",
    ),
)


class EventKind(StrEnum):
    OBJECTIVE_REGISTERED = "objective_registered"
    PLAN_INSTALLED = "plan_installed"
    MANDATE_INSTALLED = "mandate_installed"
    MANDATE_REVOKED = "mandate_revoked"
    ATTEMPT_APPROVED = "attempt_approved"
    WORKFLOW_STATE_CHANGED = "workflow_state_changed"
    TASK_STATE_CHANGED = "task_state_changed"
    ATTEMPT_RESERVED = "attempt_reserved"
    ATTEMPT_BOUND = "attempt_bound"
    ATTEMPT_SETTLED = "attempt_settled"
    NOTE = "note"


class JournalConflict(ValueError):
    """The objective has advanced, or the event ID is bound to another change."""


class MandateUnavailable(ValueError):
    """The mandate stopped permitting work before the reservation committed."""


@dataclass(frozen=True)
class JournalEvent:
    objective_id: str
    sequence: int
    event_id: str
    actor_id: str
    timestamp: str
    kind: EventKind
    payload: dict[str, Any]
    cause_id: str | None = None
    reason: str = ""
    version: int = VERSION


class HostOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUSED = "refused"
    POLICY_VIOLATION = "policy_violation"


@dataclass(frozen=True)
class AttemptSettlement:
    key: AttemptKey
    outcome: HostOutcome
    observation_id: str
    usage: dict[str, int] | None = None
    job_id: str | None = None
    result_id: str | None = None
    version: int = VERSION
    reason: str = ""

    def __post_init__(self) -> None:
        require_version(self.version)
        outcome = HostOutcome(self.outcome)
        object.__setattr__(self, "outcome", outcome)
        require_text(self.observation_id, "observation ID")
        if not isinstance(self.reason, str):
            raise ValueError("observation reason must be text")
        if self.usage is not None:
            validate_amounts(self.usage)
        if outcome == HostOutcome.REFUSED:
            if self.job_id is not None or self.result_id is not None:
                raise ValueError("a no-job refusal cannot name a job or result")
        else:
            require_text(self.job_id, "job ID")
            require_text(self.result_id, "result ID")


@dataclass(frozen=True)
class AttemptRecord:
    request: AttemptRequest
    job_id: str | None = None
    settlement: AttemptSettlement | None = None
    gate: GateDecision | None = None


@dataclass(frozen=True)
class AttemptApproval:
    request: AttemptRequest
    decision: GateDecision


@dataclass
class WorkflowView:
    """A detached projection of one objective at a journal sequence."""

    objective: Objective
    sequence: int = 0
    state: WorkflowState = WorkflowState.NEW
    plan_revision: int | None = None
    mandate_revision: int | None = None
    plans: dict[int, Plan] = field(default_factory=dict)
    mandates: dict[int, Mandate] = field(default_factory=dict)
    task_states: dict[str, TaskState] = field(default_factory=dict)
    attempts: dict[AttemptKey, AttemptRecord] = field(default_factory=dict)
    budgets: dict[str, BudgetBalance] = field(default_factory=dict)
    revoked_revisions: set[int] = field(default_factory=set)
    used_decisions: set[str] = field(default_factory=set)
    pending_gate: AttemptRequest | None = None
    approved_attempt: AttemptApproval | None = None
    policy_hold: bool = False

    @property
    def plan(self) -> Plan | None:
        return self.plans.get(self.plan_revision)

    @property
    def mandate(self) -> Mandate | None:
        return self.mandates.get(self.mandate_revision)

    @property
    def mandate_revoked(self) -> bool:
        return self.mandate_revision in self.revoked_revisions

    def mandate_denial(self, now: datetime, mandate: Mandate | None = None) -> str | None:
        task_ids = {task.task_id for plan in self.plans.values() for task in plan.tasks}
        return mandate_denial(self.plan, mandate or self.mandate, now, task_ids,
                              revoked=mandate is None and self.mandate_revoked)

    def _owner_decision(
        self, decision: GateDecision, record: Mandate | AttemptRequest, event: JournalEvent, revision: int,
    ) -> None:
        if decision.owner_id != self.objective.owner_id or event.actor_id != self.objective.owner_id:
            raise ValueError("an authenticated workflow owner decision is required")
        if (
            decision.objective_id != self.objective.objective_id
            or decision.mandate_revision != revision
            or not decision.matches(record, datetime.fromisoformat(event.timestamp))
        ):
            raise ValueError("decision is expired or does not match the exact request")
        if decision.decision_id in self.used_decisions:
            raise ValueError("decision already used")
        self.used_decisions.add(decision.decision_id)

    def _active_task(self, task_id: str) -> Task:
        require_text(task_id, "task ID")
        if self.plan is not None:
            for task in self.plan.tasks:
                if task.task_id == task_id:
                    return task
        raise ValueError(f"unknown task in the active plan: {task_id!r}")

    def _install_plan(self, plan: Plan) -> None:
        validate_plan(self.objective, plan)
        if plan.parent_revision != self.plan_revision or plan.revision != (self.plan_revision or 0) + 1:
            raise ValueError("plan must be the next revision of the active plan")
        historical = {task.task_id: task for revision in self.plans.values() for task in revision.tasks}
        proposed = {task.task_id: task for task in plan.tasks}
        current_ids = {task.task_id for task in self.plan.tasks} if self.plan is not None else set()
        for task_id in proposed.keys() & historical.keys():
            if task_id not in current_ids or proposed[task_id] != historical[task_id]:
                raise ValueError(f"changed or retired task {task_id!r} needs a fresh ID")
        retained = {key.task_id for key in self.attempts}
        retained.update(task_id for task_id, state in self.task_states.items() if state == TaskState.ACCEPTED)
        if not retained <= proposed.keys():
            raise ValueError("an amendment must retain accepted and attempted tasks")
        self.plans[plan.revision] = plan
        self.plan_revision = plan.revision
        self.task_states = {task_id: self.task_states.get(task_id, TaskState.PENDING) for task_id in proposed}

    def _install_mandate(self, mandate: Mandate) -> None:
        if mandate.objective_id != self.objective.objective_id or mandate.approved_by != self.objective.owner_id:
            raise ValueError("mandate must reference this objective and owner")
        if mandate.revision != (self.mandate_revision or 0) + 1 or mandate.plan_revision != self.plan_revision:
            raise ValueError("mandate must be the next revision and reference the active plan")
        if self.mandate is not None and mandate.mandate_id != self.mandate.mandate_id:
            raise ValueError("mandate ID must remain stable across revisions")
        if any(grant.resource not in self.objective.resources for grant in mandate.grants):
            raise ValueError("mandate references an unknown resource")
        self.mandates[mandate.revision] = mandate
        self.mandate_revision = mandate.revision
        self.pending_gate = None
        self.approved_attempt = None
        for unit in mandate.limits.cost:
            self.budgets.setdefault(unit, BudgetBalance())

    def _reserve(self, request: AttemptRequest) -> None:
        key = request.key
        self._active_task(key.task_id)
        if key.objective_id != self.objective.objective_id:
            raise ValueError("attempt belongs to a different objective")
        if self.state != WorkflowState.ACTIVE or self.task_states[key.task_id] != TaskState.READY:
            raise ValueError("reservation requires an active workflow and a ready task")
        if request.plan_revision != self.plan_revision or request.mandate_revision != self.mandate_revision:
            raise ValueError("attempt must reference the active plan and mandate revisions")

        previous = AttemptKey(key.objective_id, key.task_id, key.number - 1) if key.number > 1 else None
        if key in self.attempts or (previous is not None and previous not in self.attempts):
            raise ValueError("attempt number must be the next one for this task")
        if previous is not None and self.attempts[previous].settlement is None:
            raise ValueError("previous attempt is still outstanding")
        limits = self.mandates[request.mandate_revision].limits.cost
        for unit, amount in request.reservation.items():
            if unit not in limits:
                raise ValueError(f"budget unit has no declared limit: {unit!r}")
            balance = self.budgets[unit]
            if balance.spent + balance.reserved + amount > limits[unit]:
                raise ValueError(f"insufficient budget in {unit!r}")
            self.budgets[unit] = replace(balance, reserved=balance.reserved + amount)
        approval = self.approved_attempt
        gate = None
        if approval is not None and approval.request == request:
            gate = approval.decision
            self.approved_attempt = None
        self.attempts[key] = AttemptRecord(request, gate=gate)
        self.task_states[key.task_id] = TaskState.DISPATCHING

    def _unsettled(self, key: AttemptKey) -> AttemptRecord:
        attempt = self.attempts.get(key)
        if attempt is None:
            raise ValueError("unknown attempt key")
        if attempt.settlement is not None:
            raise ValueError("attempt is already settled")
        return attempt

    def _bind(self, key: AttemptKey, job_id: str) -> None:
        require_text(job_id, "job ID")
        attempt = self._unsettled(key)
        if attempt.job_id is not None and attempt.job_id != job_id:
            raise ValueError("attempt is bound to a different job")
        self.attempts[key] = replace(attempt, job_id=job_id)
        self.task_states[key.task_id] = TaskState.IN_FLIGHT

    def _settle(self, settlement: AttemptSettlement) -> None:
        key = settlement.key
        attempt = self._unsettled(key)
        if attempt.job_id is not None and attempt.job_id != settlement.job_id:
            raise ValueError("settlement does not match the bound job")
        reservation = attempt.request.reservation
        usage = settlement.usage or {}
        if not usage.keys() <= reservation.keys():
            raise ValueError("settlement contains an unreserved budget unit")
        for unit, amount in reservation.items():
            balance = self.budgets[unit]
            self.budgets[unit] = BudgetBalance(
                spent=balance.spent + usage.get(unit, amount),
                reserved=balance.reserved - amount,
            )
        self.attempts[key] = replace(attempt, job_id=settlement.job_id, settlement=settlement)
        self.task_states[key.task_id] = (
            TaskState.REVIEWING if settlement.outcome == HostOutcome.SUCCEEDED else TaskState.UNSUCCESSFUL
        )

    def _change_task_state(self, task_id: str, state: str) -> None:
        self._active_task(task_id)
        task_state = TaskState(state)
        attempt_states = (TaskState.DISPATCHING, TaskState.IN_FLIGHT)
        if task_state in attempt_states or self.task_states[task_id] in attempt_states:
            raise ValueError("outstanding attempt states require an attempt event")
        self.task_states[task_id] = task_state

    def _apply(self, event: JournalEvent) -> None:
        require_version(event.version)
        if event.objective_id != self.objective.objective_id or event.sequence != self.sequence + 1:
            raise ValueError("journal must have contiguous sequences for one objective")
        data = event.payload
        match event.kind:
            case EventKind.OBJECTIVE_REGISTERED:
                if self.sequence != 0:
                    raise ValueError("objective is already registered")
            case EventKind.PLAN_INSTALLED:
                self._install_plan(Plan.from_dict(data))
            case EventKind.MANDATE_INSTALLED:
                mandate = Mandate.from_dict({key: value for key, value in data.items() if key != "gate_decision"})
                if "gate_decision" in data:
                    decision = GateDecision(**data["gate_decision"])
                    if decision.decision_id != mandate.decision_id:
                        raise ValueError("mandate must reference the gate decision ID")
                    self._owner_decision(decision, mandate, event, self.mandate_revision or mandate.revision)
                    self.policy_hold = False
                    if self.state == WorkflowState.PAUSED:
                        self.state = WorkflowState.ACTIVE
                self._install_mandate(mandate)
            case EventKind.MANDATE_REVOKED:
                if self.mandate is None or data["revision"] != self.mandate_revision:
                    raise ValueError("revocation must target the active mandate")
                if event.actor_id != self.objective.owner_id:
                    raise ValueError("only the workflow owner can revoke a mandate")
                self.revoked_revisions.add(self.mandate_revision)
                self.pending_gate = None
                self.approved_attempt = None
                if self.state == WorkflowState.ACTIVE:
                    self.state = WorkflowState.PAUSED
            case EventKind.ATTEMPT_APPROVED:
                if self.state != WorkflowState.PAUSED or self.pending_gate is None:
                    raise ValueError("no attempt is waiting for approval")
                decision = GateDecision(**data)
                self._owner_decision(decision, self.pending_gate, event, self.mandate_revision)
                self.approved_attempt = AttemptApproval(self.pending_gate, decision)
                self.pending_gate = None
                self.state = WorkflowState.ACTIVE
            case EventKind.WORKFLOW_STATE_CHANGED:
                self.state = WorkflowState(data["state"])
                self.pending_gate = AttemptRequest.from_dict(data["pending_gate"]) if "pending_gate" in data else None
            case EventKind.TASK_STATE_CHANGED:
                self._change_task_state(data["task_id"], data["state"])
            case EventKind.ATTEMPT_RESERVED:
                self._reserve(AttemptRequest.from_dict(data))
            case EventKind.ATTEMPT_BOUND:
                self._bind(AttemptKey(**data["key"]), data["job_id"])
            case EventKind.ATTEMPT_SETTLED:
                settlement = AttemptSettlement(**(data | {"key": AttemptKey(**data["key"])}))
                self._settle(settlement)
                if settlement.reason and settlement.outcome == HostOutcome.POLICY_VIOLATION:
                    self.policy_hold = True
                    if self.state == WorkflowState.ACTIVE:
                        self.state = WorkflowState.PAUSED
                if settlement.reason and settlement.outcome == HostOutcome.REFUSED and self.state == WorkflowState.ACTIVE:
                    self.state = WorkflowState.PAUSED
            case EventKind.NOTE:
                pass
            case _:
                raise ValueError(f"unsupported event kind: {event.kind!r}")
        self.sequence = event.sequence


def replay(events: Iterable[JournalEvent]) -> WorkflowView | None:
    """Rebuild one objective from its full log in sequence, with no executor."""
    events = iter(events)
    first = next(events, None)
    if first is None:
        return None
    if first.kind != EventKind.OBJECTIVE_REGISTERED:
        raise ValueError("journal must start with objective registration")
    projection = WorkflowView(Objective.from_dict(first.payload))
    projection._apply(first)
    event_ids = {first.event_id}
    for event in events:
        if event.event_id in event_ids:
            raise ValueError(f"duplicate journal event ID: {event.event_id!r}")
        projection._apply(event)
        event_ids.add(event.event_id)
    return projection


def _encode(data: dict[str, Any]) -> str:
    if not isinstance(data, dict):
        raise ValueError("event payload must be a JSON object")
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _event_from_row(row: sqlite3.Row) -> JournalEvent:
    return JournalEvent(**(dict(row) | {"kind": EventKind(row["kind"]), "payload": json.loads(row["payload"])}))


class WorkflowJournal:
    """Versioned append-only journal that can share a TownHallStore database."""

    def __init__(self, db_path: Path | str, *, clock: Callable[[], datetime] | None = None):
        self.db_path = Path(db_path)
        self.clock = clock if clock is not None else lambda: datetime.now(UTC)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute("PRAGMA journal_mode=WAL")
            self._migrate(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS workflow_schema (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                version INTEGER NOT NULL CHECK (version >= 0)
            )"""
        )
        conn.execute("INSERT OR IGNORE INTO workflow_schema VALUES (1, 0)")
        version = conn.execute("SELECT version FROM workflow_schema WHERE singleton = 1").fetchone()[0]
        if version > len(_MIGRATIONS):
            raise ValueError(f"unsupported workflow schema version: {version}")
        for index in range(version, len(_MIGRATIONS)):
            for statement in _MIGRATIONS[index]:
                conn.execute(statement)
            conn.execute("UPDATE workflow_schema SET version = ? WHERE singleton = 1", (index + 1,))

    @staticmethod
    def _events(conn: sqlite3.Connection, objective_id: str, after: int = 0) -> Iterable[JournalEvent]:
        rows = conn.execute(
            "SELECT * FROM workflow_events WHERE objective_id = ? AND sequence > ? ORDER BY sequence",
            (objective_id, after),
        )
        return (_event_from_row(row) for row in rows)

    def events(self, objective_id: str, *, after: int = 0) -> tuple[JournalEvent, ...]:
        require_text(objective_id, "objective ID")
        require_integer(after, "event cursor", minimum=0)
        with closing(self._connect()) as conn:
            return tuple(self._events(conn, objective_id, after))

    def load(self, objective_id: str) -> WorkflowView | None:
        require_text(objective_id, "objective ID")
        with closing(self._connect()) as conn:
            return replay(self._events(conn, objective_id))

    def append(
        self,
        objective_id: str,
        kind: EventKind,
        payload: dict[str, Any],
        *,
        event_id: str,
        actor_id: str,
        expected_sequence: int,
        cause_id: str | None = None,
        reason: str = "",
    ) -> JournalEvent:
        """Validate and commit one change, or return an identical prior write.

        The caller supplies authenticated identities and workflow decisions.
        A new write must target the sequence against which it was decided.
        """
        require_text(objective_id, "objective ID")
        require_text(event_id, "event ID")
        require_text(actor_id, "actor ID")
        require_integer(expected_sequence, "expected sequence", minimum=0)
        if cause_id is not None:
            require_text(cause_id, "cause ID")
        if not isinstance(reason, str):
            raise ValueError("event reason must be text")
        kind = EventKind(kind)
        encoded = _encode(payload)
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT * FROM workflow_events WHERE event_id = ?", (event_id,)).fetchone()
            if existing is not None:
                if (objective_id, kind, encoded, actor_id, cause_id, reason) != (
                    existing["objective_id"], existing["kind"], existing["payload"],
                    existing["actor_id"], existing["cause_id"], existing["reason"],
                ):
                    raise JournalConflict(f"event ID {event_id!r} already records a different change")
                return _event_from_row(existing)

            view = replay(self._events(conn, objective_id))
            current_sequence = view.sequence if view is not None else 0
            if current_sequence != expected_sequence:
                raise JournalConflict(f"expected sequence {expected_sequence}, found {current_sequence}")
            event = JournalEvent(
                objective_id, current_sequence + 1, event_id, actor_id, self.clock().isoformat(),
                kind, json.loads(encoded), cause_id, reason,
            )
            if view is None:
                replay((event,))
            else:
                self._check_new_event(view, event)
                view._apply(event)
            conn.execute(
                """INSERT INTO workflow_events
                    (objective_id, sequence, event_id, actor_id, timestamp, kind, payload, cause_id, reason, version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (event.objective_id, event.sequence, event.event_id, event.actor_id, event.timestamp,
                 event.kind, encoded, event.cause_id, event.reason, event.version),
            )
            return event

    @staticmethod
    def _check_new_event(view: WorkflowView, event: JournalEvent) -> None:
        """Check new writes without invalidating previous offline journals."""
        now = datetime.fromisoformat(event.timestamp)
        if event.kind == EventKind.MANDATE_INSTALLED:
            if event.actor_id != view.objective.owner_id:
                raise ValueError("only the authenticated workflow owner can install a mandate")
            data = event.payload
            proposed = Mandate.from_dict({key: value for key, value in data.items() if key != "gate_decision"})
            if "gate_decision" not in data and (
                view.policy_hold or view.mandate_revoked or requires_mandate_gate(view.mandate, proposed)
            ):
                raise ValueError("an exact owner gate decision is required")
        elif event.kind == EventKind.ATTEMPT_APPROVED:
            denial = view.mandate_denial(now)
            if denial or view.policy_hold:
                raise ValueError(denial or "workflow has an unresolved policy violation")
            if view.pending_gate is not None and (
                view.pending_gate.plan_revision != view.plan_revision
                or view.pending_gate.mandate_revision != view.mandate_revision
                or view.pending_gate.lead_epoch != view.plan.lead_epoch
            ):
                raise ValueError("the attempt waiting for approval is stale")
        elif event.kind == EventKind.ATTEMPT_RESERVED:
            request = AttemptRequest.from_dict(event.payload)
            denial = view.mandate_denial(now)
            if denial or view.policy_hold:
                raise MandateUnavailable(denial or "workflow has an unresolved policy violation")
            task = view._active_task(request.key.task_id)
            limits = view.mandate.limits
            if request.lead_epoch != view.plan.lead_epoch:
                raise ValueError("attempt must reference the active lead epoch")
            if request.key.number > limits.max_attempts_per_task:
                raise ValueError("attempt limit exceeded")
            outstanding = [attempt for attempt in view.attempts.values() if attempt.settlement is None]
            if len(outstanding) >= limits.max_concurrent_attempts:
                raise ValueError("concurrency limit reached")
            if any(write_conflict(task, view._active_task(attempt.request.key.task_id)) for attempt in outstanding):
                raise ValueError("overlapping write scope is already reserved")
            if needs_attempt_gate(view.mandate, task):
                if view.approved_attempt is None or not view.approved_attempt.decision.matches(request, now):
                    raise MandateUnavailable("an exact owner attempt decision is required")
