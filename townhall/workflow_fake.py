"""Durable, manually driven colleagues for offline workflow simulation."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass

from .workflow import AttemptKey, AttemptRequest, Task, WorkflowState, new_id
from .workflow_store import AttemptSettlement, HostOutcome, WorkflowJournal, replay


class FakeHost:
    """Simulate host jobs in separate rows of the workflow's SQLite file."""

    host_id = "fake-host"
    worker_id = "fake-worker"

    def __init__(self, journal: WorkflowJournal):
        self.journal = journal
        with closing(journal._connect()) as conn, conn:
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
    ) -> None:
        key = request.key
        conn.execute(
            "INSERT INTO workflow_fake_jobs VALUES (?, ?, ?, ?, ?, ?)",
            (key.objective_id, key.task_id, key.number, json.dumps(asdict(request)), new_id(), outcome),
        )

    @staticmethod
    def _check_request(row: sqlite3.Row, request: AttemptRequest) -> None:
        if AttemptRequest.from_dict(json.loads(row["request"])) != request:
            raise ValueError("fake host already knows a different request for this key")

    def lookup(self, key: AttemptKey) -> str | AttemptSettlement | None:
        """Return the job ID, the terminal observation, or an absent binding."""
        with closing(self.journal._connect()) as conn:
            row = self._find(conn, key)
        if row is None:
            return None
        token = row["token"]
        if row["outcome"] is None:
            return token
        outcome = HostOutcome(row["outcome"])
        request = AttemptRequest.from_dict(json.loads(row["request"]))
        has_job = outcome != HostOutcome.REFUSED
        return AttemptSettlement(
            key, outcome, f"observation:{token}",
            usage=dict.fromkeys(request.reservation, 0),
            job_id=token if has_job else None,
            result_id=f"result:{token}" if has_job else None,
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
            if view.state != WorkflowState.ACTIVE:
                return False
            if (
                (request.plan_revision, request.mandate_revision, request.lead_epoch)
                != (view.plan.revision, view.mandate.revision, view.plan.lead_epoch)
                or view.mandate.plan_revision != view.plan.revision
            ):
                self._record(conn, request, HostOutcome.REFUSED)
                return False
            self._record(conn, request)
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
                conn.execute("UPDATE workflow_fake_jobs SET outcome = ? WHERE token = ?",
                             (HostOutcome.CANCELLED, row["token"]))

    def finish(self, key: AttemptKey, outcome: HostOutcome = HostOutcome.SUCCEEDED) -> None:
        """Drive a simulated worker to a terminal outcome."""
        outcome = HostOutcome(outcome)
        if outcome == HostOutcome.REFUSED:
            raise ValueError("a fake worker cannot refuse an already admitted job")
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._find(conn, key)
            if row is None or row["outcome"] not in (None, outcome):
                raise ValueError("fake job is absent or has a different terminal outcome")
            if row["outcome"] is None:
                conn.execute("UPDATE workflow_fake_jobs SET outcome = ? WHERE token = ?", (outcome, row["token"]))


@dataclass(frozen=True)
class FakeReviewer:
    """Return scripted verdicts for synthetic results."""

    rejected_tasks: frozenset[str] = frozenset()

    def accepts(self, task: Task, result: AttemptSettlement) -> bool:
        return result.outcome == HostOutcome.SUCCEEDED and task.task_id not in self.rejected_tasks
