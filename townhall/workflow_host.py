"""Versioned host runner adapter and result reconciliation (HU-02).

Connects Town Hall's standalone `WorkflowCoordinator` and `EvidenceReviewer`
(AI-02) to an external host execution bridge — such as Huo's
`PolicyExecutionBridge` (HU-01) — without making `townhall` depend on `baton`
or any third-party package.

Key invariants (DS-02 / DS-03 / HU-02):
  - Versioned boundary (`version == 1`): unsupported observation versions or
    mismatched host/attempt/job/result IDs fail closed (`HostReconciliationError`).
  - Enqueue is never completion: `QUEUED` and `RUNNING` observations bind only
    a durable `job_id` (`IN_FLIGHT`) and can never carry a terminal settlement.
  - Result and evidence verification: terminal `SUCCEEDED` outcomes must carry
    matching `job_id` and `result_id`, and any reported commits or artifacts
    are validated (hex commit SHA, 64-hex SHA-256 artifact digests) and
    translated into DS-02 `EvidenceItem`s for independent review.
  - Crash/restart and cancellation safety: all authoritative workflow state
    remains in `WorkflowJournal`; creating a fresh `HostRunnerAdapter` after a
    restart reconciles bound jobs, lost replies, crashes and cancellations
    without duplicating work.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable, Mapping, Protocol, Sequence

from .workflow import (
    VERSION,
    AttemptKey,
    AttemptRequest,
    Mandate,
    Objective,
    ProviderEligibility,
    Resource,
    Task,
    WorkflowState,
    require_text,
    require_version,
    validate_amounts,
)
from .workflow_policy import GateDecision, task_capabilities
from .workflow_review import EvidenceItem, EvidenceKind, EvidenceReader
from .workflow_store import (
    AttemptRecord,
    AttemptSettlement,
    HostOutcome,
    WorkflowJournal,
)

HOST_ADAPTER_VERSION = VERSION
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


class HostReconciliationError(ValueError):
    """Raised when a host runner observation violates DS-02/DS-03 integrity invariants."""


class HostJobState(StrEnum):
    ABSENT = "absent"
    QUEUED = "queued"
    RUNNING = "running"
    TERMINAL = "terminal"


@dataclass(frozen=True)
class ProviderSignals:
    """Versioned live host signals for one provider. Only explicit True permits work."""

    automation: bool | None = None
    ready: bool | None = None
    isolated: bool | None = None
    quota_available: bool | None = None
    cost_per_turn: dict[str, int] | None = None
    version: int = HOST_ADAPTER_VERSION

    def __post_init__(self) -> None:
        require_version(self.version)


@dataclass(frozen=True)
class HostEvidencePayload:
    """Versioned host-attested evidence metadata tied to a single terminal result."""

    result_id: str
    job_id: str
    key: AttemptKey
    commit_sha: str = ""
    branch: str = ""
    pr_url: str = ""
    artifacts: tuple[dict[str, Any], ...] = ()
    checks: tuple[dict[str, Any], ...] = ()
    version: int = HOST_ADAPTER_VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.result_id, "evidence result ID")
        require_text(self.job_id, "evidence job ID")
        if self.commit_sha and not _COMMIT_SHA_RE.fullmatch(self.commit_sha):
            raise HostReconciliationError(f"Invalid commit SHA in host evidence: {self.commit_sha!r}")
        for art in self.artifacts:
            if not isinstance(art, dict) or not isinstance(art.get("path"), str) or not art["path"].strip():
                raise HostReconciliationError("Host artifact evidence requires a non-empty 'path'.")
            digest = art.get("sha256")
            if digest is not None and (not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest)):
                raise HostReconciliationError(f"Invalid artifact SHA-256 digest: {digest!r}")
        for chk in self.checks:
            if not isinstance(chk, dict):
                raise HostReconciliationError("Host check evidence entry must be a dict.")
            for req_field in ("check_name", "input_revision", "observed_outcome", "digest"):
                if not isinstance(chk.get(req_field), str) or not chk[req_field].strip():
                    raise HostReconciliationError(f"Host check evidence missing {req_field!r}.")

    @classmethod
    def from_host_evidence(
        cls,
        *,
        result_id: str,
        job_id: str,
        key: AttemptKey,
        raw_entries: Sequence[Mapping[str, Any]],
    ) -> HostEvidencePayload:
        """Parse Huo `PolicyExecutionBridge`-style evidence entries into a validated payload."""
        commit_sha = ""
        branch = ""
        pr_url = ""
        artifacts: list[dict[str, Any]] = []
        checks: list[dict[str, Any]] = []
        for entry in raw_entries:
            if not isinstance(entry, Mapping):
                raise HostReconciliationError("Host evidence entry must be a mapping.")
            kind = str(entry.get("kind") or "")
            if kind == "commit":
                sha = str(entry.get("sha") or "")
                if sha:
                    commit_sha = sha
                branch = str(entry.get("branch") or branch)
            elif kind == "pull_request":
                pr_url = str(entry.get("url") or pr_url)
            elif kind == "artifact":
                artifacts.append(dict(entry))
            elif kind == "check":
                checks.append(dict(entry))
        return cls(
            result_id=result_id,
            job_id=job_id,
            key=key,
            commit_sha=commit_sha,
            branch=branch,
            pr_url=pr_url,
            artifacts=tuple(artifacts),
            checks=tuple(checks),
        )

    def to_evidence_items(self, producer_id: str, resource: Resource) -> tuple[EvidenceItem, ...]:
        """Convert validated host observations into DS-02 `EvidenceItem`s for `EvidenceReviewer`."""
        items: list[EvidenceItem] = []
        if self.commit_sha:
            items.append(
                EvidenceItem(
                    evidence_id=f"ev:commit:{self.result_id}",
                    kind=EvidenceKind.DIFF,
                    locator=self.commit_sha,
                    digest=hashlib.sha256(self.commit_sha.encode("utf-8")).hexdigest(),
                    producer_id=producer_id,
                    resource=resource,
                    attempt_key=self.key,
                    input_revision=self.commit_sha,
                )
            )
        for idx, art in enumerate(self.artifacts, start=1):
            digest = art.get("sha256")
            if not digest:
                # Deletions or unreadable entries cannot supply a verified artifact digest.
                continue
            items.append(
                EvidenceItem(
                    evidence_id=f"ev:artifact:{self.result_id}:{idx}",
                    kind=EvidenceKind.ARTIFACT,
                    locator=str(art["path"]),
                    digest=str(digest),
                    producer_id=producer_id,
                    resource=resource,
                    attempt_key=self.key,
                    input_revision=self.commit_sha,
                )
            )
        for idx, chk in enumerate(self.checks, start=1):
            items.append(
                EvidenceItem(
                    evidence_id=f"ev:check:{self.result_id}:{idx}",
                    kind=EvidenceKind.CHECK,
                    locator=str(chk.get("locator") or chk["check_name"]),
                    digest=str(chk["digest"]),
                    producer_id=producer_id,
                    resource=resource,
                    attempt_key=self.key,
                    check_name=str(chk["check_name"]),
                    input_revision=str(chk["input_revision"]),
                    observed_outcome=str(chk["observed_outcome"]),
                )
            )
        return tuple(items)


@dataclass(frozen=True)
class HostObservation:
    """Versioned observation returned by a host runner for one AttemptKey."""

    host_id: str
    key: AttemptKey
    state: HostJobState
    job_id: str | None = None
    settlement: AttemptSettlement | None = None
    evidence: HostEvidencePayload | None = None
    version: int = HOST_ADAPTER_VERSION

    def __post_init__(self) -> None:
        try:
            require_version(self.version)
        except ValueError as exc:
            raise HostReconciliationError(str(exc)) from exc
        require_text(self.host_id, "observation host ID")
        state = HostJobState(self.state)
        object.__setattr__(self, "state", state)

        if state == HostJobState.ABSENT:
            if self.job_id is not None or self.settlement is not None or self.evidence is not None:
                raise HostReconciliationError("ABSENT host observation cannot carry job_id, settlement, or evidence.")
            return

        if state in (HostJobState.QUEUED, HostJobState.RUNNING):
            # Enqueue or running is NEVER completion.
            if not self.job_id or not self.job_id.strip():
                raise HostReconciliationError(f"{state.value} host observation requires a non-empty job_id.")
            if self.settlement is not None:
                raise HostReconciliationError(
                    f"Host observation in state {state.value!r} cannot include a terminal settlement."
                )
            return

        # state == HostJobState.TERMINAL
        if self.settlement is None:
            raise HostReconciliationError("TERMINAL host observation requires an AttemptSettlement.")
        if self.settlement.key != self.key:
            raise HostReconciliationError("Settlement AttemptKey does not match observation key.")
        if self.settlement.outcome == HostOutcome.REFUSED:
            if self.job_id is not None or self.evidence is not None:
                raise HostReconciliationError("REFUSED observation cannot include job_id or evidence.")
        else:
            if not self.job_id or self.job_id != self.settlement.job_id:
                raise HostReconciliationError(
                    f"Observation job_id {self.job_id!r} does not match settlement job_id {self.settlement.job_id!r}."
                )
            if not self.settlement.result_id:
                raise HostReconciliationError("Non-refused terminal observation requires a result_id.")
            if self.evidence is not None:
                if self.evidence.result_id != self.settlement.result_id:
                    raise HostReconciliationError(
                        f"Evidence result_id {self.evidence.result_id!r} does not match "
                        f"settlement result_id {self.settlement.result_id!r}."
                    )
                if self.evidence.job_id != self.settlement.job_id:
                    raise HostReconciliationError(
                        f"Evidence job_id {self.evidence.job_id!r} does not match "
                        f"settlement job_id {self.settlement.job_id!r}."
                    )
                if self.evidence.key != self.key:
                    raise HostReconciliationError("Evidence AttemptKey does not match observation key.")


class HostRunnerClient(Protocol):
    """Versioned client interface implemented by a real host runner (e.g. Huo)."""

    host_id: str

    def get_provider_signals(self, provider_id: str) -> ProviderSignals | None:
        ...

    def get_resource_class(self, resource: Resource) -> str | None:
        ...

    def submit_attempt(
        self,
        request: AttemptRequest,
        task: Task,
        *,
        gate: GateDecision | None = None,
    ) -> HostObservation:
        ...

    def lookup_attempt(self, key: AttemptKey) -> HostObservation:
        ...

    def cancel_attempt(
        self,
        key: AttemptKey,
        *,
        request: AttemptRequest | None = None,
        task: Task | None = None,
        reason: str = "",
    ) -> HostObservation:
        ...


class WorkflowHost(Protocol):
    """Host interface consumed by `WorkflowCoordinator` (satisfied by FakeHost & HostRunnerAdapter)."""

    host_id: str
    worker_id: str
    journal: WorkflowJournal
    resource_classes: Mapping[Resource, str | None]

    def provider_facts(self, provider_id: str) -> Any:
        ...

    def lead_denial(
        self,
        provider_id: str,
        objective: Objective,
        *,
        mandate: Mandate | None = None,
        candidate: ProviderEligibility | None = None,
    ) -> str | None:
        ...

    def quote(self, mandate: Mandate, task: Task) -> dict[str, int]:
        ...

    def lookup(self, key: AttemptKey) -> str | AttemptSettlement | None:
        ...

    def submit(self, request: AttemptRequest) -> bool:
        ...

    def cancel(self, request: AttemptRequest) -> None:
        ...


class HuoBridgeClient:
    """Zero-dependency duck-typed client over Huo's `PolicyExecutionBridge` (HU-01).

    Allows Town Hall to drive Huo's real queue bridge when embedded inside Huo
    without importing `baton` inside `townhall/`.
    """

    def __init__(
        self,
        bridge: Any,
        *,
        cost_per_turn: Mapping[str, Mapping[str, int]] | None = None,
        default_cost_per_turn: int = 1,
        chat_thread_id: str = "",
        model_for_worker: Callable[[str], tuple[str, str]] | None = None,
    ) -> None:
        self._bridge = bridge
        self.host_id = str(bridge.host_id)
        self._cost_per_turn = {k: dict(v) for k, v in (cost_per_turn or {}).items()}
        self._default_cost_per_turn = default_cost_per_turn
        self._chat_thread_id = chat_thread_id
        self._model_for_worker = model_for_worker or (lambda _w: ("", ""))

    def get_provider_signals(self, provider_id: str) -> ProviderSignals | None:
        automation = self._bridge.automation_allowed(provider_id)
        ready = self._bridge.sandbox_ready(provider_id)
        quota = self._bridge.quota_available(provider_id)
        if provider_id in self._cost_per_turn:
            cost = dict(self._cost_per_turn[provider_id])
        else:
            unit = self._bridge.cost_unit(provider_id)
            cost = {unit: self._default_cost_per_turn} if unit else None
        return ProviderSignals(
            automation=automation,
            ready=ready,
            isolated=ready,
            quota_available=quota,
            cost_per_turn=cost,
        )

    def get_resource_class(self, resource: Resource) -> str | None:
        return self._bridge.resource_class(resource)

    def submit_attempt(
        self,
        request: AttemptRequest,
        task: Task,
        *,
        gate: GateDecision | None = None,
    ) -> HostObservation:
        model, effort = self._model_for_worker(request.worker_id)
        record = self._bridge.submit_attempt(
            request,
            task,
            gate=gate,
            chat_thread_id=self._chat_thread_id,
            model=model,
            effort=effort,
        )
        return self._record_to_observation(request.key, record)

    def lookup_attempt(self, key: AttemptKey) -> HostObservation:
        record = self._bridge.get_attempt(key)
        if record is None:
            return HostObservation(self.host_id, key, HostJobState.ABSENT)
        return self._record_to_observation(key, record)

    def cancel_attempt(
        self,
        key: AttemptKey,
        *,
        request: AttemptRequest | None = None,
        task: Task | None = None,
        reason: str = "Cancelled by Town Hall coordinator.",
    ) -> HostObservation:
        record = self._bridge.cancel_attempt(key, request=request, task_spec=task, reason=reason)
        return self._record_to_observation(key, record)

    def _record_to_observation(self, key: AttemptKey, record: Any) -> HostObservation:
        settlement = record.to_settlement()
        if settlement is not None:
            evidence: HostEvidencePayload | None = None
            raw_ev = getattr(record, "evidence", ()) or ()
            if settlement.outcome != HostOutcome.REFUSED and raw_ev:
                evidence = HostEvidencePayload.from_host_evidence(
                    result_id=settlement.result_id or "",
                    job_id=settlement.job_id or "",
                    key=key,
                    raw_entries=raw_ev,
                )
            return HostObservation(
                host_id=self.host_id,
                key=key,
                state=HostJobState.TERMINAL,
                job_id=settlement.job_id,
                settlement=settlement,
                evidence=evidence,
            )
        status = str(getattr(record, "status", "") or "").lower()
        state = HostJobState.RUNNING if status == "running" else HostJobState.QUEUED
        return HostObservation(
            host_id=self.host_id,
            key=key,
            state=state,
            job_id=getattr(record, "queue_task_id", None),
        )


class _ResourceClassView(Mapping[Resource, str | None]):
    """Read-only mapping view backed by `HostRunnerClient.get_resource_class`."""

    def __init__(self, client: HostRunnerClient) -> None:
        self._client = client

    def __getitem__(self, key: Resource) -> str | None:
        return self._client.get_resource_class(key)

    def get(self, key: Resource, default: Any = None) -> Any:
        val = self._client.get_resource_class(key)
        return default if val is None else val

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return 0


@dataclass
class HostRunnerAdapter:
    """Connects `WorkflowCoordinator` to a versioned `HostRunnerClient` with strict reconciliation.

    All authoritative workflow state lives in `journal`. Restarting with a fresh
    `HostRunnerAdapter` over the same SQLite journal reconciles queued, running,
    lost-reply, crashed and cancelled attempts without resubmitting duplicate jobs.
    """

    journal: WorkflowJournal
    client: HostRunnerClient
    worker_id: str
    require_evidence_on_success: bool = False
    _evidence_by_result: dict[str, HostEvidencePayload] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        require_text(self.worker_id, "worker provider ID")
        require_text(self.client.host_id, "host ID")

    @property
    def host_id(self) -> str:
        return self.client.host_id

    @property
    def resource_classes(self) -> Mapping[Resource, str | None]:
        return _ResourceClassView(self.client)

    def provider_facts(self, provider_id: str) -> ProviderSignals | None:
        signals = self.client.get_provider_signals(provider_id)
        if signals is not None and signals.version != HOST_ADAPTER_VERSION:
            raise HostReconciliationError(f"Unsupported provider signals version: {signals.version!r}")
        return signals

    def lead_denial(
        self,
        provider_id: str,
        objective: Objective,
        *,
        mandate: Mandate | None = None,
        candidate: ProviderEligibility | None = None,
    ) -> str | None:
        """Fail-closed eligibility check for lead recommendation, handoff or amendment."""
        eligible = candidate
        if mandate is not None:
            eligible = next(
                (item for item in mandate.eligible_providers if item.role == "lead" and item.provider_id == provider_id),
                None,
            )
        if eligible is None or eligible.role != "lead" or eligible.provider_id != provider_id:
            return "Lead provider is not eligible for this role."
        for resource in objective.resources:
            data_cls = self.client.get_resource_class(resource)
            if not data_cls or data_cls not in eligible.data_classes:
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
        """Compute worst-case reservation for `self.worker_id` using live host signals."""
        eligible = next(
            (item for item in mandate.eligible_providers if item.role == "worker" and item.provider_id == self.worker_id),
            None,
        )
        if eligible is None:
            raise ValueError("Worker provider is not eligible for this role.")
        resources = {cap.resource for cap in task_capabilities(task)}
        for resource in resources:
            data_cls = self.client.get_resource_class(resource)
            if not data_cls or data_cls not in eligible.data_classes:
                raise ValueError("Worker provider cannot access a required data class.")
        facts = self.provider_facts(self.worker_id)
        if facts is None:
            raise ValueError("Worker provider facts unavailable.")
        for signal, reason in (
            (facts.automation, "Provider automation unavailable."),
            (facts.ready, "Provider readiness unavailable."),
            (facts.isolated, "Worker isolation unavailable."),
            (facts.quota_available, "Provider quota unavailable."),
        ):
            if signal is not True:
                raise ValueError(reason)
        amounts = facts.cost_per_turn
        try:
            validate_amounts(amounts)
        except ValueError as exc:
            raise ValueError("Provider cost signal unavailable.") from exc
        if not amounts.keys() <= mandate.limits.cost.keys():
            raise ValueError("Provider cost unit has no declared limit.")
        return {unit: amount * mandate.limits.max_turns_per_attempt for unit, amount in amounts.items()}

    def _validate_observation(self, key: AttemptKey, obs: HostObservation) -> HostObservation:
        if not isinstance(obs, HostObservation):
            raise HostReconciliationError("Host runner returned a non-HostObservation response.")
        if obs.version != HOST_ADAPTER_VERSION:
            raise HostReconciliationError(f"Unsupported host observation version: {obs.version!r}")
        if obs.host_id != self.host_id:
            raise HostReconciliationError(
                f"Observation host_id {obs.host_id!r} does not match adapter host_id {self.host_id!r}."
            )
        if obs.key != key:
            raise HostReconciliationError(f"Observation key {obs.key!r} does not match requested key {key!r}.")

        # Cross-check against the journal's already-bound job ID (survives restarts).
        view = self.journal.load(key.objective_id)
        attempt = view.attempts.get(key) if view is not None else None
        if attempt is not None and attempt.job_id is not None:
            if obs.state == HostJobState.ABSENT:
                raise HostReconciliationError(f"Host lost already-bound job {attempt.job_id!r} for attempt {key!r}.")
            if obs.job_id is not None and obs.job_id != attempt.job_id:
                raise HostReconciliationError(
                    f"Host returned job_id {obs.job_id!r} conflicting with bound job_id {attempt.job_id!r}."
                )
            if obs.settlement is not None and obs.settlement.outcome == HostOutcome.REFUSED:
                raise HostReconciliationError(
                    f"Host reported no-job REFUSED for already-bound job {attempt.job_id!r}."
                )

        if obs.state == HostJobState.TERMINAL and obs.settlement is not None:
            settlement = obs.settlement
            if settlement.outcome == HostOutcome.SUCCEEDED:
                if not settlement.result_id or not settlement.job_id:
                    raise HostReconciliationError("SUCCEEDED settlement must carry non-empty job_id and result_id.")
                if obs.evidence is not None:
                    self._evidence_by_result[settlement.result_id] = obs.evidence
                elif self.require_evidence_on_success:
                    raise HostReconciliationError(
                        f"Host returned SUCCEEDED for {settlement.result_id!r} without verifiable evidence."
                    )
            elif obs.evidence is not None and settlement.result_id:
                self._evidence_by_result[settlement.result_id] = obs.evidence
        return obs

    def lookup(self, key: AttemptKey) -> str | AttemptSettlement | None:
        """Query the host runner for `key` and reconcile its state cleanly."""
        obs = self._validate_observation(key, self.client.lookup_attempt(key))
        if obs.state == HostJobState.ABSENT:
            return None
        if obs.state in (HostJobState.QUEUED, HostJobState.RUNNING):
            # Enqueue / running binds the job ID only; never completes the attempt.
            return obs.job_id
        return obs.settlement

    def submit(self, request: AttemptRequest) -> bool:
        """Submit a journal-reserved attempt to the host runner (idempotent by AttemptKey)."""
        if request.host_id != self.host_id:
            raise HostReconciliationError(
                f"Attempt request targets host {request.host_id!r}, not {self.host_id!r}."
            )
        view = self.journal.load(request.key.objective_id)
        attempt = view.attempts.get(request.key) if view is not None else None
        if attempt is None or attempt.request != request or attempt.settlement is not None:
            raise HostReconciliationError("Host submit requires a matching unsettled journal reservation.")
        if view.state != WorkflowState.ACTIVE:
            return False
        task = view._active_task(request.key.task_id)
        obs = self._validate_observation(
            request.key,
            self.client.submit_attempt(request, task, gate=attempt.gate),
        )
        if obs.state == HostJobState.TERMINAL and obs.settlement is not None:
            return obs.settlement.outcome != HostOutcome.REFUSED
        return obs.state in (HostJobState.QUEUED, HostJobState.RUNNING)

    def cancel(self, request: AttemptRequest) -> None:
        """Cancel a queued/running attempt or fence an absent key against late delivery."""
        if request.host_id != self.host_id:
            raise HostReconciliationError(
                f"Cancel request targets host {request.host_id!r}, not {self.host_id!r}."
            )
        view = self.journal.load(request.key.objective_id)
        task = view._active_task(request.key.task_id) if view is not None and view.plan is not None else None
        obs = self.client.cancel_attempt(
            request.key,
            request=request,
            task=task,
            reason="Cancelled by Town Hall coordinator.",
        )
        self._validate_observation(request.key, obs)

    def observed_evidence(self, attempt: AttemptRecord) -> HostEvidencePayload | None:
        """Return verified host evidence for a settled attempt (re-querying host after restart)."""
        settlement = attempt.settlement
        if settlement is None or not settlement.result_id:
            return None
        cached = self._evidence_by_result.get(settlement.result_id)
        if cached is not None:
            return cached
        obs = self._validate_observation(attempt.request.key, self.client.lookup_attempt(attempt.request.key))
        return obs.evidence

    def build_evidence_provider(
        self,
        reader_for_resource: Callable[[Resource], EvidenceReader],
    ) -> Callable[[Task, AttemptRecord], tuple[Sequence[EvidenceItem], EvidenceReader]]:
        """Build an `evidence_provider` callback for `EvidenceReviewerAdapter` (AI-02)."""

        def _provide(task: Task, attempt: AttemptRecord) -> tuple[Sequence[EvidenceItem], EvidenceReader]:
            caps = task_capabilities(task)
            if not caps:
                raise HostReconciliationError(f"Task {task.task_id!r} declares no resource capabilities.")
            resource = caps[0].resource
            reader = reader_for_resource(resource)
            payload = self.observed_evidence(attempt)
            if payload is None:
                return (), reader
            return payload.to_evidence_items(self.host_id, resource), reader

        return _provide
