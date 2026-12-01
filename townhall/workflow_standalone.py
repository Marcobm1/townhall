"""Scoped standalone host for byte copies between declared work-folder artifacts."""

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import astuple
from datetime import datetime
from time import monotonic
from typing import Mapping

from .workflow import (
    Artifact,
    AttemptKey,
    AttemptRequest,
    Operation,
    Resource,
    ResourceKind,
    Task,
    TaskState,
    WorkflowState,
    new_id,
    require_text,
)
from .workflow_host import (
    HostEvidencePayload,
    HostJobState,
    HostObservation,
    HostReconciliationError,
    ProviderSignals,
)
from .workflow_policy import GateDecision, needs_attempt_gate, task_capabilities, validate_artifact_path
from .workflow_review import EvidenceItem, ResolvedEvidence, StaticEvidenceReader
from .workflow_store import AttemptRecord, AttemptSettlement, EventKind, HostOutcome, WorkflowJournal, WorkflowView, replay

_MAX_ARTIFACT_BYTES = 1024 * 1024
_COST_UNIT = "local_operations"
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS workflow_local_folders (
        objective_id TEXT NOT NULL, resource_key TEXT NOT NULL, data_class TEXT NOT NULL,
        PRIMARY KEY (objective_id, resource_key)
    )""",
    """CREATE TABLE IF NOT EXISTS workflow_local_inputs (
        objective_id TEXT NOT NULL, resource_key TEXT NOT NULL, path TEXT NOT NULL, content BLOB NOT NULL,
        PRIMARY KEY (objective_id, resource_key, path)
    )""",
    """CREATE TABLE IF NOT EXISTS workflow_local_results (
        objective_id TEXT NOT NULL, task_id TEXT NOT NULL, number INTEGER NOT NULL,
        token TEXT NOT NULL UNIQUE, outcome TEXT NOT NULL, reason TEXT NOT NULL, usage TEXT NOT NULL,
        resource_key TEXT, path TEXT, content BLOB, sha256 TEXT,
        PRIMARY KEY (objective_id, task_id, number)
    )""",
)


class StandaloneRunnerClient:
    """Versioned host client bound to one objective in a trusted local journal.

    The application registers immutable byte snapshots. The sole worker copies a
    declared input to a declared output in the journal, scoped to that attempt.
    No worker code, filesystem paths, or provider configuration cross this boundary.
    """

    host_id = "standalone"
    worker_id = "standalone-copy"

    def __init__(self, journal: WorkflowJournal, objective_id: str) -> None:
        require_text(objective_id, "objective ID")
        self.journal = journal
        self.objective_id = objective_id
        with closing(journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for statement in _SCHEMA:
                conn.execute(statement)

    def register_folder(self, resource: Resource, files: Mapping[str, bytes], *, data_class: str) -> None:
        """Register one immutable snapshot through the trusted application."""
        require_text(data_class, "data class")
        entries = tuple(files.items())
        for path, content in entries:
            validate_artifact_path(path)
            if not isinstance(content, bytes) or len(content) > _MAX_ARTIFACT_BYTES:
                raise ValueError("Standalone input must be bytes of at most 1 MiB per artifact.")
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            view = replay(self.journal._events(conn, self.objective_id))
            if view is None or resource.kind != ResourceKind.WORK_FOLDER or resource not in view.objective.resources:
                raise ValueError("Standalone registration requires a work folder declared on this objective.")
            if self._folder_class(conn, resource) is not None:
                raise ValueError("Standalone folder already has an immutable snapshot.")
            conn.execute("INSERT INTO workflow_local_folders VALUES (?, ?, ?)",
                         (self.objective_id, resource.key, data_class))
            conn.executemany("INSERT INTO workflow_local_inputs VALUES (?, ?, ?, ?)",
                             ((self.objective_id, resource.key, path, content) for path, content in entries))

    def read_snapshot(self, artifact: Artifact) -> bytes:
        """Read an exact registered input, including before approval, for the trusted application."""
        validate_artifact_path(artifact.path)
        with closing(self.journal._connect()) as conn:
            content = self._registered_input(conn, artifact)
        if content is None:
            raise ValueError("Standalone input is unavailable.")
        if artifact.snapshot is not None and hashlib.sha256(content).hexdigest() != artifact.snapshot:
            raise ValueError("Standalone input snapshot digest does not match.")
        return content

    def get_provider_signals(self, provider_id: str) -> ProviderSignals | None:
        if provider_id == self.worker_id:
            return ProviderSignals(True, True, True, True, {_COST_UNIT: 1})
        return None

    def get_resource_class(self, resource: Resource) -> str | None:
        with closing(self.journal._connect()) as conn:
            return self._folder_class(conn, resource)

    def submit_attempt(
        self, request: AttemptRequest, task: Task, *, gate: GateDecision | None = None,
    ) -> HostObservation:
        key = request.key
        self._check_objective(key)
        with closing(self.journal._connect()) as conn, conn:
            # Admission, start and publication are one bounded transaction. Stop
            # and revocation atomically fence it using the journal's write lock.
            conn.execute("BEGIN IMMEDIATE")
            events = tuple(self.journal._events(conn, self.objective_id))
            view = replay(events)
            attempt = self._reservation(view, key)
            plan = view.plans[request.plan_revision] if attempt.request == request else None
            if plan is None or task not in plan.tasks or task.task_id != key.task_id or gate != attempt.gate:
                raise HostReconciliationError("Standalone delivery differs from the reserved request, task or gate.")
            row = self._result(conn, key)
            if row is not None:
                return self._observation(key, row)
            self._require_unbound(attempt)

            try:
                now = self.journal.clock()
                if view.state != WorkflowState.ACTIVE or view.policy_hold or (
                    request.plan_revision, request.mandate_revision, request.lead_epoch
                ) != (view.plan_revision, view.mandate_revision, view.active_lead_epoch):
                    raise ValueError("Standalone attempt authorization is stale or inactive.")
                denial = view.mandate_denial(now)
                if denial:
                    raise ValueError(denial)
                mandate = view.mandate
                if not any(event.kind == EventKind.LEAD_CONFIRMED for event in events) or not any(
                    event.kind == EventKind.MANDATE_INSTALLED and event.payload["revision"] == mandate.revision
                    and "gate_decision" in event.payload for event in events
                ):
                    raise ValueError("Standalone execution requires a confirmed lead and exact owner mandate approval.")
                if needs_attempt_gate(mandate, task) and (
                    gate is None or gate.owner_id != view.objective.owner_id or gate.objective_id != self.objective_id
                    or gate.mandate_revision != mandate.revision or not gate.matches(request, now)
                ):
                    raise ValueError("Standalone attempt requires a current exact owner decision.")
                source, output = self._copy_artifacts(task)
                data_class = self._folder_class(conn, source.resource)
                if data_class is None or not any(
                    item.role == "worker" and item.provider_id == self.worker_id and data_class in item.data_classes
                    for item in mandate.eligible_providers
                ):
                    raise ValueError("Standalone worker is ineligible for the registered folder.")
                if request.reservation != {_COST_UNIT: mandate.limits.max_turns_per_attempt}:
                    raise ValueError("Standalone attempt has an invalid cost reservation.")
                if any(view.task_states[parent] != TaskState.ACCEPTED for parent in task.depends_on):
                    raise ValueError("Standalone copy requires accepted prerequisites.")
                started = monotonic()
                content = self._copy_input(conn, view, task, source)
                digest = hashlib.sha256(content).hexdigest()
                if any(artifact.snapshot is not None and artifact.snapshot != digest for artifact in (source, output)):
                    raise ValueError("Standalone artifact snapshot digest does not match.")
                finished_at = self.journal.clock()
                if finished_at >= datetime.fromisoformat(mandate.expires_at):
                    raise ValueError("Standalone mandate expired before publication.")
                if gate is not None and not gate.matches(request, finished_at):
                    raise ValueError("Standalone attempt approval expired before publication.")
            except ValueError as exc:
                return self._record(conn, request, HostOutcome.REFUSED, str(exc))

            if monotonic() - started >= mandate.limits.max_seconds_per_attempt:
                return self._record(conn, request, HostOutcome.FAILED, "Standalone copy exceeded the attempt time limit.")
            return self._record(conn, request, HostOutcome.SUCCEEDED, "Standalone copied the declared artifact.",
                                artifact=(output.resource.key, output.path, content, digest))

    def lookup_attempt(self, key: AttemptKey) -> HostObservation:
        self._check_objective(key)
        with closing(self.journal._connect()) as conn:
            return self._observation(key, self._result(conn, key))

    def cancel_attempt(
        self, key: AttemptKey, *, request: AttemptRequest | None = None, task: Task | None = None, reason: str = "",
    ) -> HostObservation:
        self._check_objective(key)
        with closing(self.journal._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            view = replay(self.journal._events(conn, self.objective_id))
            attempt = self._reservation(view, key)
            if request is not None and request != attempt.request:
                raise HostReconciliationError("Standalone cancellation differs from the reserved request.")
            row = self._result(conn, key)
            if row is not None:
                return self._observation(key, row)
            self._require_unbound(attempt)
            if view.state != WorkflowState.STOPPING and attempt.request.mandate_revision not in view.revoked_revisions:
                raise HostReconciliationError("Standalone cancellation requires Stop or mandate revocation.")
            return self._record(conn, attempt.request, HostOutcome.REFUSED, "Standalone attempt fenced before start.")

    def read_result_artifact(self, key: AttemptKey, artifact: Artifact) -> bytes:
        """Read the exact output of a successful copy and verify its recorded digest."""
        self._check_objective(key)
        validate_artifact_path(artifact.path)
        with closing(self.journal._connect()) as conn:
            row = self._result(conn, key)
        if (
            row is None or row["outcome"] != HostOutcome.SUCCEEDED or artifact.resource.kind != ResourceKind.WORK_FOLDER
            or (row["resource_key"], row["path"]) != (artifact.resource.key, artifact.path)
        ):
            raise ValueError("Standalone attempt has no matching result artifact.")
        digest = hashlib.sha256(row["content"]).hexdigest()
        if digest != row["sha256"] or artifact.snapshot not in (None, digest):
            raise ValueError("Standalone result artifact failed digest verification.")
        return row["content"]

    def evidence_for(self, task: Task, attempt: AttemptRecord) -> tuple[tuple[EvidenceItem, ...], StaticEvidenceReader]:
        """Supply attempt-scoped evidence to EvidenceReviewerAdapter."""
        key = attempt.request.key
        observation = self.lookup_attempt(key)
        if (
            (task.objective_id, task.task_id) != (key.objective_id, key.task_id)
            or observation.evidence is None or attempt.settlement != observation.settlement
        ):
            return (), StaticEvidenceReader({})
        _, output = self._copy_artifacts(task)
        items = observation.evidence.to_evidence_items(self.host_id, output.resource)
        item, = items
        try:
            content = self.read_result_artifact(key, output)
            evidence = ResolvedEvidence(item, content.decode("utf-8", errors="replace"),
                                        verified_digest=hashlib.sha256(content).hexdigest() == item.digest)
        except ValueError as exc:
            evidence = ResolvedEvidence(item, unresolvable_reason=str(exc))
        return items, StaticEvidenceReader({item.evidence_id: evidence})

    def _check_objective(self, key: AttemptKey) -> None:
        if key.objective_id != self.objective_id:
            raise HostReconciliationError("Attempt targets a different standalone objective.")

    def _reservation(self, view: WorkflowView | None, key: AttemptKey) -> AttemptRecord:
        attempt = view.attempts.get(key) if view is not None else None
        if (
            attempt is None
            or (attempt.request.host_id, attempt.request.worker_id) != (self.host_id, self.worker_id)
        ):
            raise HostReconciliationError("Standalone execution requires a matching journal reservation.")
        return attempt

    @staticmethod
    def _require_unbound(attempt: AttemptRecord) -> None:
        if attempt.settlement is not None or attempt.job_id is not None:
            raise HostReconciliationError("Standalone record is missing for an observed attempt.")

    @staticmethod
    def _copy_artifacts(task: Task) -> tuple[Artifact, Artifact]:
        if len(task.inputs) != 1 or len(task.outputs) != 1 or task.outputs[0].artifact is None:
            raise ValueError("Standalone copy requires one input and one artifact output.")
        source, output = task.inputs[0], task.outputs[0].artifact
        if source.resource.kind != ResourceKind.WORK_FOLDER or source.resource != output.resource:
            raise ValueError("Standalone copy requires input and output in the same registered work folder.")
        for capability in task_capabilities(task):
            if capability.resource != source.resource or capability.operation not in (
                Operation.READ_ARTIFACT, Operation.WRITE_ARTIFACT,
            ):
                raise ValueError("Standalone copy supports only artifact reads and writes in its work folder.")
        validate_artifact_path(source.path)
        validate_artifact_path(output.path)
        return source, output

    def _folder_class(self, conn: sqlite3.Connection, resource: Resource) -> str | None:
        if resource.kind != ResourceKind.WORK_FOLDER:
            return None
        row = conn.execute("SELECT data_class FROM workflow_local_folders WHERE objective_id = ? AND resource_key = ?",
                           (self.objective_id, resource.key)).fetchone()
        return row["data_class"] if row is not None else None

    def _registered_input(self, conn: sqlite3.Connection, artifact: Artifact) -> bytes | None:
        if artifact.resource.kind != ResourceKind.WORK_FOLDER:
            return None
        row = conn.execute(
            "SELECT content FROM workflow_local_inputs WHERE objective_id = ? AND resource_key = ? AND path = ?",
            (self.objective_id, artifact.resource.key, artifact.path),
        ).fetchone()
        return row["content"] if row is not None else None

    def _copy_input(self, conn: sqlite3.Connection, view: WorkflowView, task: Task, source: Artifact) -> bytes:
        matches = []
        for dependency in task.depends_on:
            for output in view._active_task(dependency).outputs:
                if output.artifact is not None and (output.artifact.resource, output.artifact.path) == (
                    source.resource, source.path,
                ):
                    matches.append(dependency)
        if len(matches) > 1:
            raise ValueError("Standalone input has multiple prerequisite producers.")
        if not matches:
            content = self._registered_input(conn, source)
            if content is None:
                raise ValueError("Standalone input is unavailable.")
            return content

        key = max(
            (key for key in view.attempts if key.task_id == matches[0]), key=lambda key: key.number, default=None,
        )
        attempt = view.attempts.get(key)
        row = self._result(conn, key) if key is not None else None
        if (
            row is None or row["outcome"] != HostOutcome.SUCCEEDED or attempt.settlement is None
            or attempt.settlement.result_id != f"result:{row['token']}"
            or (row["resource_key"], row["path"]) != (source.resource.key, source.path)
            or hashlib.sha256(row["content"]).hexdigest() != row["sha256"]
        ):
            raise ValueError("Standalone prerequisite artifact is unavailable or unverifiable.")
        return row["content"]

    @staticmethod
    def _result(conn: sqlite3.Connection, key: AttemptKey) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM workflow_local_results WHERE objective_id = ? AND task_id = ? AND number = ?", astuple(key),
        ).fetchone()

    def _record(
        self, conn: sqlite3.Connection, request: AttemptRequest, outcome: HostOutcome, reason: str,
        *, artifact: tuple[str, str, bytes, str] | None = None,
    ) -> HostObservation:
        key = request.key
        usage = dict.fromkeys(request.reservation, 0) if outcome == HostOutcome.REFUSED else {_COST_UNIT: 1}
        conn.execute(
            """INSERT INTO workflow_local_results
               (objective_id, task_id, number, token, outcome, reason, usage, resource_key, path, content, sha256)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (*astuple(key), new_id(), outcome, reason, json.dumps(usage), *(artifact or (None,) * 4)),
        )
        return self._observation(key, self._result(conn, key))

    def _observation(self, key: AttemptKey, row: sqlite3.Row | None) -> HostObservation:
        if row is None:
            return HostObservation(self.host_id, key, HostJobState.ABSENT)
        token, outcome = row["token"], HostOutcome(row["outcome"])
        has_job = outcome != HostOutcome.REFUSED
        job_id = token if has_job else None
        result_id = f"result:{token}" if has_job else None
        settlement = AttemptSettlement(
            key, outcome, f"observation:{token}", usage=json.loads(row["usage"]),
            job_id=job_id, result_id=result_id, reason=row["reason"],
        )
        evidence = None
        if outcome == HostOutcome.SUCCEEDED:
            evidence = HostEvidencePayload(result_id, job_id, key, artifacts=(
                {"path": row["path"], "sha256": row["sha256"]},
            ))
        return HostObservation(self.host_id, key, HostJobState.TERMINAL, job_id, settlement, evidence)
