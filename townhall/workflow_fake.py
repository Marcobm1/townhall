"""Durable, manually driven colleagues for offline workflow simulation."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from .workflow import (
    AttemptKey,
    AttemptRequest,
    Mandate,
    Objective,
    ProviderEligibility,
    Resource,
    Task,
    WorkflowState,
    new_id,
    validate_amounts,
)
from .workflow_policy import needs_attempt_gate, task_capabilities
from .workflow_store import AttemptSettlement, HostOutcome, WorkflowJournal, replay


@dataclass(frozen=True)
class FakeProvider:
    """Synthetic host facts. Only an explicit positive signal permits a start."""

    automation: bool | None = True
    ready: bool | None = True
    isolated: bool | None = True
    quota_available: bool | None = True
    cost_per_turn: dict[str, int] | None = field(default_factory=lambda: {"fake_units": 0})


class FakeHost:
    """Simulate host jobs in separate rows of the workflow's SQLite file."""

    host_id = "fake-host"
    worker_id = "fake-worker"
    _TIME_LIMIT_REASON = "Attempt time limit reached."
    _TURN_LIMIT_REASON = "Attempt turn limit reached."

    def __init__(
        self, journal: WorkflowJournal, *, provider: FakeProvider | None = None,
        providers: dict[str, FakeProvider] | None = None,
        resource_classes: dict[Resource, str | None] | None = None,
    ):
        self.journal = journal
        self.providers = dict(providers or {})
        self.provider = (
            provider if provider is not None
            else self.providers.get(self.worker_id, FakeProvider())
        )
        self.resource_classes = dict(resource_classes or {})
        with closing(journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS workflow_fake_jobs (
                    objective_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    number INTEGER NOT NULL,
                    request TEXT NOT NULL,
                    token TEXT NOT NULL UNIQUE,
                    outcome TEXT,
                    PRIMARY KEY (objective_id, task_id, number)
                )"""
            )
            # Add metering columns to job tables created by CO-02.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(workflow_fake_jobs)")}
            for name, declaration in {
                "deadline": "TEXT", "turn_limit": "INTEGER", "turns": "INTEGER NOT NULL DEFAULT 0",
                "usage": "TEXT", "reason": "TEXT NOT NULL DEFAULT ''",
            }.items():
                if name not in columns:
                    conn.execute(f"ALTER TABLE workflow_fake_jobs ADD COLUMN {name} {declaration}")

    def provider_facts(self, provider_id: str) -> FakeProvider | None:
        if provider_id == self.worker_id:
            return self.provider
        return self.providers.get(provider_id)

    def lead_denial(
        self, provider_id: str, objective: Objective, *,
        mandate: Mandate | None = None, candidate: ProviderEligibility | None = None,
    ) -> str | None:
        """Fail-closed eligibility check for recommending, confirming, handing off or amending as a lead."""
        eligible = candidate
        if mandate is not None:
            eligible = next(
                (item for item in mandate.eligible_providers if item.role == "lead" and item.provider_id == provider_id),
                None,
            )
        if eligible is None or eligible.role != "lead" or eligible.provider_id != provider_id:
            return "Lead provider is not eligible for this role."
        if any(self.resource_classes.get(resource, "public") not in eligible.data_classes for resource in objective.resources):
            return "Lead provider cannot access a required data class."
        facts = self.provider_facts(provider_id)
        if facts is None:
            return "Lead provider facts unavailable."
        for signal, reason in (
            (facts.automation, "Provider automation unavailable."),
            (facts.ready, "Provider readiness unavailable."),
            (facts.quota_available, "Provider quota unavailable."),
        ):
            if signal is not True:
                return reason
        try:
            validate_amounts(facts.cost_per_turn)
        except ValueError:
            return "Provider cost signal unavailable."
        if mandate is not None and not facts.cost_per_turn.keys() <= mandate.limits.cost.keys():
            return "Provider cost unit has no declared limit."
        return None

    def quote(self, mandate: Mandate, task: Task) -> dict[str, int]:
        eligible = next(
            (item for item in mandate.eligible_providers if item.role == "worker" and item.provider_id == self.worker_id),
            None,
        )
        if eligible is None:
            raise ValueError("Worker provider is not eligible for this role.")
        resources = {cap.resource for cap in task_capabilities(task)}
        if any(self.resource_classes.get(resource, "public") not in eligible.data_classes for resource in resources):
            raise ValueError("Worker provider cannot access a required data class.")
        for signal, reason in (
            (self.provider.automation, "Provider automation unavailable."),
            (self.provider.ready, "Provider readiness unavailable."),
            (self.provider.isolated, "Worker isolation unavailable."),
            (self.provider.quota_available, "Provider quota unavailable."),
        ):
            if signal is not True:
                raise ValueError(reason)
        amounts = self.provider.cost_per_turn
        try:
            validate_amounts(amounts)
        except ValueError as exc:
            raise ValueError("Provider cost signal unavailable.") from exc
        if not amounts.keys() <= mandate.limits.cost.keys():
            raise ValueError("Provider cost unit has no declared limit.")
        return {unit: amount * mandate.limits.max_turns_per_attempt for unit, amount in amounts.items()}

    @staticmethod
    def _find(conn: sqlite3.Connection, key: AttemptKey) -> sqlite3.Row | None:
        return conn.execute(
            """SELECT * FROM workflow_fake_jobs
               WHERE objective_id = ? AND task_id = ? AND number = ?""",
            (key.objective_id, key.task_id, key.number),
        ).fetchone()

    @staticmethod
    def _record(
        conn: sqlite3.Connection, request: AttemptRequest, outcome: HostOutcome | None = None,
        *, reason: str = "", deadline: datetime | None = None, turn_limit: int | None = None,
    ) -> None:
        key = request.key
        conn.execute(
            """INSERT INTO workflow_fake_jobs
               (objective_id, task_id, number, request, token, outcome, reason, deadline, turn_limit)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (key.objective_id, key.task_id, key.number, json.dumps(asdict(request)), new_id(), outcome,
             reason, deadline.isoformat() if deadline is not None else None, turn_limit),
        )

    @staticmethod
    def _check_request(row: sqlite3.Row, request: AttemptRequest) -> None:
        if AttemptRequest.from_dict(json.loads(row["request"])) != request:
            raise ValueError("fake host already knows a different request for this key")

    def lookup(self, key: AttemptKey) -> str | AttemptSettlement | None:
        """Return the job ID, the terminal observation, or an absent binding."""
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._find(conn, key)
            if row is not None and row["outcome"] is None and self._timed_out(row):
                self._finish(conn, row, HostOutcome.FAILED, reason=self._TIME_LIMIT_REASON)
                row = self._find(conn, key)
        if row is None:
            return None
        token = row["token"]
        if row["outcome"] is None:
            return token
        outcome = HostOutcome(row["outcome"])
        request = AttemptRequest.from_dict(json.loads(row["request"]))
        has_job = outcome != HostOutcome.REFUSED
        usage = json.loads(row["usage"]) if row["usage"] is not None else None
        return AttemptSettlement(
            key, outcome, f"observation:{token}",
            usage=usage if has_job else dict.fromkeys(request.reservation, 0),
            job_id=token if has_job else None,
            result_id=f"result:{token}" if has_job else None,
            reason=row["reason"],
        )

    def submit(self, request: AttemptRequest) -> bool:
        """Admit a reserved request once, or fence it if its revisions are stale."""
        with closing(self.journal._connect()) as conn, conn:
            # Serialize simulated admission with the journal's Stop transaction.
            conn.execute("BEGIN IMMEDIATE")
            row = self._find(conn, request.key)
            if row is not None:
                self._check_request(row, request)
                return row["outcome"] != HostOutcome.REFUSED
            view = replay(self.journal._events(conn, request.key.objective_id))
            attempt = view.attempts.get(request.key) if view is not None else None
            if (
                attempt is None or attempt.request != request or attempt.settlement is not None
                or attempt.job_id is not None or request.host_id != self.host_id
            ):
                raise ValueError("fake host requires a matching unbound reservation")
            if (
                (request.plan_revision, request.mandate_revision, request.lead_epoch)
                != (view.plan.revision, view.mandate.revision, view.active_lead_epoch)
                or not view.mandate_covers_plan()
                or view.mandate_revoked
            ):
                self._record(conn, request, HostOutcome.REFUSED)
                return False
            if view.state != WorkflowState.ACTIVE:
                return False
            now = self.journal.clock()
            task = view._active_task(request.key.task_id)
            denial = "Workflow has an unresolved policy violation." if view.policy_hold else view.mandate_denial(now)
            if denial is None:
                try:
                    if request.worker_id != self.worker_id or request.reservation != self.quote(view.mandate, task):
                        denial = "Worker or cost quote changed before start."
                except ValueError as exc:
                    denial = str(exc)
            if denial is None and needs_attempt_gate(view.mandate, task):
                if attempt.gate is None or not attempt.gate.matches(request, now):
                    denial = "Owner attempt decision missing or expired before start."
            if denial is not None:
                self._record(conn, request, HostOutcome.REFUSED, reason=denial)
                return False
            limits = view.mandate.limits
            self._record(conn, request, deadline=now + timedelta(seconds=limits.max_seconds_per_attempt),
                         turn_limit=limits.max_turns_per_attempt)
            return True

    def cancel(self, request: AttemptRequest) -> None:
        """Fence an absent key or cancel a live fake job, preserving any result."""
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._find(conn, request.key)
            if row is None:
                self._record(conn, request, HostOutcome.REFUSED)
                return
            self._check_request(row, request)
            if row["outcome"] is None:
                self._finish(conn, row, HostOutcome.CANCELLED)

    def _timed_out(self, row: sqlite3.Row) -> bool:
        return row["deadline"] is None or self.journal.clock() >= datetime.fromisoformat(row["deadline"])

    @staticmethod
    def _finish(
        conn: sqlite3.Connection, row: sqlite3.Row, outcome: HostOutcome,
        *, usage: dict[str, int] | None = None, reason: str = "",
    ) -> None:
        conn.execute(
            "UPDATE workflow_fake_jobs SET outcome = ?, usage = ?, reason = ? WHERE token = ?",
            (outcome, json.dumps(usage) if usage is not None else None, reason, row["token"]),
        )

    def take_turn(self, key: AttemptKey) -> bool:
        """Record one simulated turn, or close the job before an extra turn."""
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._find(conn, key)
            if row is None:
                raise ValueError("fake job is absent")
            if row["outcome"] is not None:
                return False
            request = AttemptRequest.from_dict(json.loads(row["request"]))
            view = replay(self.journal._events(conn, key.objective_id))
            if view.state == WorkflowState.STOPPING or request.mandate_revision in view.revoked_revisions:
                self._finish(conn, row, HostOutcome.CANCELLED)
                return False
            if self._timed_out(row):
                self._finish(conn, row, HostOutcome.FAILED, reason=self._TIME_LIMIT_REASON)
                return False
            if row["turns"] >= row["turn_limit"]:
                self._finish(conn, row, HostOutcome.FAILED, reason=self._TURN_LIMIT_REASON)
                return False
            conn.execute("UPDATE workflow_fake_jobs SET turns = turns + 1 WHERE token = ?", (row["token"],))
            return True

    def finish(
        self, key: AttemptKey, outcome: HostOutcome = HostOutcome.SUCCEEDED, *, usage: dict[str, int] | None = None,
    ) -> None:
        """Drive a simulated worker to a terminal outcome."""
        outcome = HostOutcome(outcome)
        if outcome == HostOutcome.REFUSED:
            raise ValueError("a fake worker cannot refuse an already admitted job")
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._find(conn, key)
            if row is None:
                raise ValueError("fake job is absent")
            request = AttemptRequest.from_dict(json.loads(row["request"]))
            if usage is not None:
                validate_amounts(usage)
                if not usage.keys() <= request.reservation.keys():
                    raise ValueError("usage contains an unreserved budget unit")
            reason = ""
            if usage is not None and any(amount > request.reservation[unit] for unit, amount in usage.items()):
                outcome, reason = HostOutcome.POLICY_VIOLATION, "Usage exceeded the reserved cost."
            elif outcome == HostOutcome.POLICY_VIOLATION:
                reason = "Fake host reported a policy violation."
            elif row["outcome"] is None and self._timed_out(row):
                outcome, reason = HostOutcome.FAILED, self._TIME_LIMIT_REASON
            if row["outcome"] is not None:
                if row["reason"] in (self._TIME_LIMIT_REASON, self._TURN_LIMIT_REASON):
                    return  # The host closed the attempt before this worker result.
                if row["outcome"] == outcome and json.loads(row["usage"] or "null") == usage:
                    return
                raise ValueError("fake job is absent or has a different terminal outcome")
            self._finish(conn, row, outcome, usage=usage, reason=reason)


@dataclass(frozen=True)
class FakeReviewer:
    """Return scripted verdicts for synthetic results."""

    rejected_tasks: frozenset[str] = frozenset()

    def accepts(self, task: Task, result: AttemptSettlement) -> bool:
        return result.outcome == HostOutcome.SUCCEEDED and task.task_id not in self.rejected_tasks
