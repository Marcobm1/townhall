"""Version 1 offline workflow records and dependency validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter
from typing import Self
from uuid import uuid4

VERSION = 1


def new_id() -> str:
    """Allocate an opaque ID once, before a record is written or retried."""
    return uuid4().hex


def require_text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")


def require_integer(value: int, field: str, minimum: int = 1) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} must be an integer >= {minimum}")


def require_version(version: int) -> None:
    if type(version) is not int or version != VERSION:
        raise ValueError(f"unsupported workflow version: {version!r}")


def unique(values: tuple, field: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"duplicate {field}")


def _items(value: list | tuple, field: str) -> tuple:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field} must be an array")
    return tuple(value)


class WorkflowState(StrEnum):
    NEW = "new"
    PLANNING = "planning"
    ACTIVE = "active"
    PAUSED = "paused"
    STOPPING = "stopping"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskState(StrEnum):
    PENDING = "pending"
    READY = "ready"
    DISPATCHING = "dispatching"
    IN_FLIGHT = "in_flight"
    REVIEWING = "reviewing"
    ACCEPTED = "accepted"
    UNSUCCESSFUL = "unsuccessful"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class ResourceKind(StrEnum):
    REPOSITORY = "repository"
    WORK_FOLDER = "work_folder"


class Operation(StrEnum):
    READ_ARTIFACT = "read_artifact"
    WRITE_ARTIFACT = "write_artifact"
    DELETE_ARTIFACT = "delete_artifact"
    RUN_CHECK = "run_check"
    COMMIT = "commit"
    OPEN_PR = "open_pr"
    NETWORK_FETCH = "network_fetch"


@dataclass(frozen=True)
class Resource:
    kind: ResourceKind
    key: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", ResourceKind(self.kind))
        require_text(self.key, "resource key")


@dataclass(frozen=True)
class Capability:
    operation: Operation
    resource: Resource
    scope: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "operation", Operation(self.operation))
        require_text(self.scope, "capability scope")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {"resource": Resource(**data["resource"])}))


@dataclass(frozen=True)
class Artifact:
    resource: Resource
    path: str
    snapshot: str | None = None

    def __post_init__(self) -> None:
        require_text(self.path, "artifact path")
        if self.snapshot is not None:
            require_text(self.snapshot, "artifact snapshot")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {"resource": Resource(**data["resource"])}))


@dataclass(frozen=True)
class Output:
    output_id: str
    artifact: Artifact | None = None

    def __post_init__(self) -> None:
        require_text(self.output_id, "output ID")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        artifact = data.get("artifact")
        return cls(**(data | {"artifact": Artifact.from_dict(artifact) if artifact is not None else None}))


@dataclass(frozen=True)
class Criterion:
    criterion_id: str
    verify: str

    def __post_init__(self) -> None:
        require_text(self.criterion_id, "criterion ID")
        require_text(self.verify, "verification method")


@dataclass(frozen=True)
class TaskCriterion(Criterion):
    output_id: str

    def __post_init__(self) -> None:
        super().__post_init__()
        require_text(self.output_id, "criterion output ID")


@dataclass(frozen=True)
class Objective:
    objective_id: str
    owner_id: str
    goal: str
    criteria: tuple[Criterion, ...]
    resources: tuple[Resource, ...] = ()
    constraints: tuple[str, ...] = ()
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.objective_id, "objective ID")
        require_text(self.owner_id, "owner ID")
        require_text(self.goal, "objective goal")
        if not self.criteria:
            raise ValueError("an objective needs completion criteria")
        unique(tuple(c.criterion_id for c in self.criteria), "objective criterion ID")
        unique(self.resources, "resource")
        for constraint in self.constraints:
            require_text(constraint, "constraint")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {
            "criteria": tuple(Criterion(**item) for item in _items(data["criteria"], "criteria")),
            "resources": tuple(Resource(**item) for item in _items(data.get("resources", ()), "resources")),
            "constraints": _items(data.get("constraints", ()), "constraints"),
        }))


@dataclass(frozen=True)
class Task:
    objective_id: str
    task_id: str
    instruction: str
    outputs: tuple[Output, ...]
    criteria: tuple[TaskCriterion, ...]
    depends_on: tuple[str, ...] = ()
    inputs: tuple[Artifact, ...] = ()
    capabilities: tuple[Capability, ...] = ()
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.objective_id, "objective ID")
        require_text(self.task_id, "task ID")
        require_text(self.instruction, "task instruction")
        for dependency in self.depends_on:
            require_text(dependency, "dependency ID")
        unique(self.depends_on, "dependency ID")
        unique(self.capabilities, "task capability")
        if not self.outputs or not self.criteria:
            raise ValueError(f"task {self.task_id!r} needs outputs and acceptance criteria")
        output_ids = tuple(output.output_id for output in self.outputs)
        unique(output_ids, "output ID")
        unique(tuple(c.criterion_id for c in self.criteria), "task criterion ID")
        for criterion in self.criteria:
            if criterion.output_id not in output_ids:
                raise ValueError(f"unknown criterion output: {criterion.output_id!r}")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {
            "outputs": tuple(Output.from_dict(item) for item in _items(data["outputs"], "outputs")),
            "criteria": tuple(TaskCriterion(**item) for item in _items(data["criteria"], "criteria")),
            "depends_on": _items(data.get("depends_on", ()), "depends_on"),
            "inputs": tuple(Artifact.from_dict(item) for item in _items(data.get("inputs", ()), "inputs")),
            "capabilities": tuple(
                Capability.from_dict(item) for item in _items(data.get("capabilities", ()), "capabilities")
            ),
        }))


@dataclass(frozen=True)
class TaskOutput:
    task_id: str
    output_id: str

    def __post_init__(self) -> None:
        require_text(self.task_id, "output task ID")
        require_text(self.output_id, "output ID")


@dataclass(frozen=True)
class CriterionOutputs:
    criterion_id: str
    outputs: tuple[TaskOutput, ...]

    def __post_init__(self) -> None:
        require_text(self.criterion_id, "objective criterion ID")
        if not self.outputs:
            raise ValueError("an objective criterion needs required task outputs")
        unique(self.outputs, "required task output")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        outputs = tuple(TaskOutput(**item) for item in _items(data["outputs"], "required outputs"))
        return cls(**(data | {"outputs": outputs}))


@dataclass(frozen=True)
class Plan:
    objective_id: str
    revision: int
    proposer_id: str
    lead_epoch: int
    tasks: tuple[Task, ...]
    completion: tuple[CriterionOutputs, ...]
    parent_revision: int | None = None
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.objective_id, "objective ID")
        require_integer(self.revision, "plan revision")
        require_text(self.proposer_id, "plan proposer ID")
        require_integer(self.lead_epoch, "lead epoch")
        if self.parent_revision is not None:
            require_integer(self.parent_revision, "parent plan revision")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {
            "tasks": tuple(Task.from_dict(item) for item in _items(data["tasks"], "tasks")),
            "completion": tuple(
                CriterionOutputs.from_dict(item) for item in _items(data["completion"], "completion")
            ),
        }))


def validate_plan(objective: Objective, plan: Plan) -> tuple[str, ...]:
    """Validate the entire plan and return prerequisite-first task IDs."""
    if plan.objective_id != objective.objective_id:
        raise ValueError("plan belongs to a different objective")
    if not plan.tasks:
        raise ValueError("a plan needs at least one task")
    tasks = {task.task_id: task for task in plan.tasks}
    if len(tasks) != len(plan.tasks):
        raise ValueError("duplicate task ID")
    resources = set(objective.resources)
    for task in plan.tasks:
        if task.objective_id != objective.objective_id:
            raise ValueError(f"task {task.task_id!r} belongs to a different objective")
        if task.task_id in task.depends_on:
            raise ValueError(f"task {task.task_id!r} depends on itself")
        for dependency in task.depends_on:
            if dependency not in tasks:
                raise ValueError(f"task {task.task_id!r} has unknown dependency {dependency!r}")
        references = {capability.resource for capability in task.capabilities}
        references.update(artifact.resource for artifact in task.inputs)
        references.update(output.artifact.resource for output in task.outputs if output.artifact is not None)
        if not references <= resources:
            raise ValueError(f"task {task.task_id!r} references an unknown resource")

    criterion_ids = tuple(binding.criterion_id for binding in plan.completion)
    unique(criterion_ids, "objective criterion binding")
    if set(criterion_ids) != {criterion.criterion_id for criterion in objective.criteria}:
        raise ValueError("plan must bind each objective criterion exactly once")
    outputs = {TaskOutput(task.task_id, output.output_id) for task in plan.tasks for output in task.outputs}
    for binding in plan.completion:
        for output_ref in binding.outputs:
            if output_ref not in outputs:
                raise ValueError(f"unknown required task output: {output_ref!r}")

    graph = TopologicalSorter({task.task_id: task.depends_on for task in plan.tasks})
    try:
        return tuple(graph.static_order())
    except CycleError as exc:
        raise ValueError("dependency cycle: " + " -> ".join(exc.args[1])) from exc


@dataclass(frozen=True)
class BudgetLimits:
    max_tasks: int
    max_plan_revisions: int
    max_attempts_per_task: int
    max_concurrent_attempts: int
    max_turns_per_attempt: int
    max_seconds_per_attempt: int
    cost: dict[str, int]

    def __post_init__(self) -> None:
        require_integer(self.max_tasks, "task limit")
        require_integer(self.max_plan_revisions, "plan revision limit")
        require_integer(self.max_attempts_per_task, "attempt limit")
        require_integer(self.max_concurrent_attempts, "concurrency limit")
        require_integer(self.max_turns_per_attempt, "turn limit")
        require_integer(self.max_seconds_per_attempt, "time limit")
        validate_amounts(self.cost)


def validate_amounts(amounts: dict[str, int]) -> None:
    """Use exact counts in caller-declared units, such as micro_usd."""
    if not isinstance(amounts, dict) or not amounts:
        raise ValueError("at least one declared budget unit is required")
    for unit, amount in amounts.items():
        require_text(unit, "budget unit")
        require_integer(amount, f"amount for {unit!r}", minimum=0)


@dataclass(frozen=True)
class ProviderEligibility:
    role: str
    provider_id: str
    data_classes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.role not in ("lead", "worker", "reviewer"):
            raise ValueError(f"unknown colleague role: {self.role!r}")
        require_text(self.provider_id, "provider ID")
        for data_class in self.data_classes:
            require_text(data_class, "data class")
        unique(self.data_classes, "data class")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {"data_classes": _items(data.get("data_classes", ()), "data_classes")}))


@dataclass(frozen=True)
class Mandate:
    objective_id: str
    mandate_id: str
    revision: int
    plan_revision: int
    approved_by: str
    decision_id: str
    expires_at: str
    limits: BudgetLimits
    grants: tuple[Capability, ...] = ()
    eligible_providers: tuple[ProviderEligibility, ...] = ()
    allowed_replanning: bool = False
    mandatory_gates: tuple[str, ...] = ()
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.objective_id, "objective ID")
        require_text(self.mandate_id, "mandate ID")
        require_integer(self.revision, "mandate revision")
        require_integer(self.plan_revision, "approved plan revision")
        require_text(self.approved_by, "approving owner ID")
        require_text(self.decision_id, "decision ID")
        require_text(self.expires_at, "mandate expiry")
        if datetime.fromisoformat(self.expires_at).utcoffset() != timedelta(0):
            raise ValueError("mandate expiry must be in UTC")
        if type(self.allowed_replanning) is not bool:
            raise ValueError("allowed_replanning must be boolean")
        unique(self.grants, "mandate grant")
        unique(tuple((provider.role, provider.provider_id) for provider in self.eligible_providers), "eligible provider role")
        for gate in self.mandatory_gates:
            require_text(gate, "mandatory gate ID")
        unique(self.mandatory_gates, "mandatory gate ID")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {
            "limits": BudgetLimits(**data["limits"]),
            "grants": tuple(Capability.from_dict(item) for item in _items(data.get("grants", ()), "grants")),
            "eligible_providers": tuple(
                ProviderEligibility.from_dict(item)
                for item in _items(data.get("eligible_providers", ()), "eligible_providers")
            ),
            "mandatory_gates": _items(data.get("mandatory_gates", ()), "mandatory_gates"),
        }))


@dataclass(frozen=True)
class AttemptKey:
    objective_id: str
    task_id: str
    number: int

    def __post_init__(self) -> None:
        require_text(self.objective_id, "objective ID")
        require_text(self.task_id, "task ID")
        require_integer(self.number, "attempt number")


@dataclass(frozen=True)
class AttemptRequest:
    key: AttemptKey
    plan_revision: int
    mandate_revision: int
    lead_epoch: int
    host_id: str
    worker_id: str
    reservation: dict[str, int]
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_integer(self.plan_revision, "attempt plan revision")
        require_integer(self.mandate_revision, "attempt mandate revision")
        require_integer(self.lead_epoch, "attempt lead epoch")
        require_text(self.host_id, "host ID")
        require_text(self.worker_id, "worker ID")
        validate_amounts(self.reservation)

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {"key": AttemptKey(**data["key"])}))


@dataclass(frozen=True)
class BudgetBalance:
    spent: int = 0
    reserved: int = 0


class HandoffOutcome(StrEnum):
    OPEN = "open"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class LeadRecommendation:
    objective_id: str
    recommendation_id: str
    lead_id: str
    reason: str
    candidates: tuple[str, ...] = ()
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.objective_id, "objective ID")
        require_text(self.recommendation_id, "recommendation ID")
        require_text(self.lead_id, "recommended lead ID")
        require_text(self.reason, "recommendation reason")
        for candidate in self.candidates:
            require_text(candidate, "candidate lead ID")
        unique(self.candidates, "candidate lead ID")
        if self.candidates and self.lead_id not in self.candidates:
            raise ValueError("recommended lead must be in the eligible candidates")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**(data | {"candidates": _items(data.get("candidates", ()), "candidates")}))


@dataclass(frozen=True)
class HandoffOffer:
    offer_id: str
    objective_id: str
    outgoing_lead_id: str
    incoming_lead_id: str
    expected_epoch: int
    plan_revision: int
    mandate_revision: int
    checkpoint_sequence: int
    expires_at: str
    reason: str
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.offer_id, "handoff offer ID")
        require_text(self.objective_id, "objective ID")
        require_text(self.outgoing_lead_id, "outgoing lead ID")
        require_text(self.incoming_lead_id, "incoming lead ID")
        if self.outgoing_lead_id == self.incoming_lead_id:
            raise ValueError("handoff requires a different incoming lead")
        require_integer(self.expected_epoch, "handoff expected epoch")
        require_integer(self.plan_revision, "handoff plan revision")
        require_integer(self.mandate_revision, "handoff mandate revision")
        require_integer(self.checkpoint_sequence, "handoff checkpoint sequence")
        require_text(self.expires_at, "handoff expiry")
        if datetime.fromisoformat(self.expires_at).utcoffset() != timedelta(0):
            raise ValueError("handoff expiry must be in UTC")
        require_text(self.reason, "handoff reason")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**data)


@dataclass(frozen=True)
class HandoffDecision:
    offer_id: str
    objective_id: str
    successor_id: str
    accepted: bool
    observed_sequence: int
    reason: str = ""
    version: int = VERSION

    def __post_init__(self) -> None:
        require_version(self.version)
        require_text(self.offer_id, "handoff offer ID")
        require_text(self.objective_id, "objective ID")
        require_text(self.successor_id, "successor lead ID")
        if type(self.accepted) is not bool:
            raise ValueError("handoff acceptance must be boolean")
        require_integer(self.observed_sequence, "observed checkpoint sequence")
        if not isinstance(self.reason, str):
            raise ValueError("handoff decision reason must be text")

    @classmethod
    def from_dict(cls, data: dict) -> Self:
        return cls(**data)

