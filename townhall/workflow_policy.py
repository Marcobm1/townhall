"""Default-deny policy for the offline coordinator and simulator."""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from .workflow import (
    AttemptRequest,
    Capability,
    Mandate,
    Objective,
    Operation,
    Plan,
    Task,
    require_integer,
    require_text,
    validate_plan,
)

_PATH_OPERATIONS = {Operation.READ_ARTIFACT, Operation.WRITE_ARTIFACT, Operation.DELETE_ARTIFACT}
_WRITE_OPERATIONS = {Operation.WRITE_ARTIFACT, Operation.DELETE_ARTIFACT}
_EXCLUDED = {".git", ".ssh", ".codex", ".claude", ".gemini", ".opencode", ".agy", ".antigravity"}
_PROVIDER_DIRS = {name.lstrip(".") for name in _EXCLUDED - {".git", ".ssh"}}
_WINDOWS_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?")
_CHECK_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")
_HOST_NAME = re.compile(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*")


def request_digest(record: Mandate | AttemptRequest) -> str:
    """Bind an approval to an exact structured request."""
    data = json.dumps(asdict(record), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


@dataclass(frozen=True)
class GateDecision:
    decision_id: str
    owner_id: str
    objective_id: str
    mandate_revision: int
    digest: str
    expires_at: str

    def __post_init__(self) -> None:
        require_text(self.decision_id, "decision ID")
        require_text(self.owner_id, "decision owner")
        require_text(self.objective_id, "decision objective")
        require_integer(self.mandate_revision, "decision mandate revision")
        if not re.fullmatch(r"[a-f0-9]{64}", self.digest):
            raise ValueError("invalid request digest")
        if datetime.fromisoformat(self.expires_at).utcoffset() != timedelta(0):
            raise ValueError("decision expiry must be in UTC")

    def matches(self, record: Mandate | AttemptRequest, now: datetime) -> bool:
        return now < datetime.fromisoformat(self.expires_at) and self.digest == request_digest(record)


def _scope(cap: Capability) -> str:
    value = cap.scope
    if cap.operation == Operation.RUN_CHECK:
        if _CHECK_NAME.fullmatch(value):
            return value
        raise ValueError("invalid named check: run_check's scope is a check name such as \"unit-tests\" "
                         "(letters, digits, '-' or '_'), not a path")
    if cap.operation == Operation.NETWORK_FETCH:
        if _HOST_NAME.fullmatch(value):
            return value.lower()
        raise ValueError("invalid network host scope")
    if cap.operation not in _PATH_OPERATIONS:
        raise ValueError(f"{cap.operation} needs a branch-aware host")

    _validate_path_scope(value)
    return value


def validate_capability_scope(cap: Capability) -> None:
    """Refuse a scope the mandate check would refuse, so a plan fails when it is drafted."""
    _scope(cap)


def validate_artifact_path(path: str) -> None:
    """Validate a concrete artifact path using the same exclusions as capability scopes."""
    require_text(path, "artifact path")
    if path.endswith("/"):
        raise ValueError("artifact path must name a file")
    _validate_path_scope(path)


def _validate_path_scope(value: str) -> None:
    parts = value.removesuffix("/").split("/")
    if any(not part or part != part.strip() or part.endswith(".") for part in parts) or any(
        char in '\\:*?"<>|' or ord(char) < 32 for char in value
    ):
        raise ValueError("invalid path scope")
    # Conservatively treat Windows casing and short-name aliases as sensitive.
    folded = [part.casefold() for part in parts]
    if any(
        part in _EXCLUDED or part.startswith(".env") or part.endswith((".pem", ".key")) or "~" in part
        or _WINDOWS_DEVICE.fullmatch(part)
        for part in folded
    ) or (".config" in folded or "appdata" in folded or ".local" in folded) and _PROVIDER_DIRS.intersection(folded):
        raise ValueError("excluded path scope")


def _contains(parent: str, child: str) -> bool:
    return child == parent or (parent.endswith("/") and child.startswith(parent))


def covers(grant: Capability, capability: Capability) -> bool:
    if (grant.operation, grant.resource) != (capability.operation, capability.resource):
        return False
    allowed, requested = _scope(grant), _scope(capability)
    return _contains(allowed, requested) if grant.operation in _PATH_OPERATIONS else allowed == requested


def task_capabilities(task: Task) -> tuple[Capability, ...]:
    # An artifact reference cannot sneak in an undeclared read or write.
    return task.capabilities + tuple(
        Capability(Operation.READ_ARTIFACT, item.resource, item.path) for item in task.inputs
    ) + tuple(
        Capability(Operation.WRITE_ARTIFACT, item.artifact.resource, item.artifact.path)
        for item in task.outputs if item.artifact is not None
    )


def _touches_ci(cap: Capability) -> bool:
    if cap.operation not in _PATH_OPERATIONS:
        return False
    scope = cap.scope.casefold()
    ci = ".github/workflows/"
    return scope == ci.rstrip("/") or _contains(ci, scope) or _contains(scope, ci)


def needs_attempt_gate(mandate: Mandate, task: Task) -> bool:
    return bool(mandate.mandatory_gates) or any(_touches_ci(cap) for cap in task_capabilities(task))


def write_conflict(first: Task, second: Task) -> bool:
    for left in task_capabilities(first):
        if left.operation not in _WRITE_OPERATIONS:
            continue
        for right in task_capabilities(second):
            if right.operation in _WRITE_OPERATIONS and left.resource == right.resource:
                a, b = left.scope.casefold(), right.scope.casefold()
                if _contains(a, b) or _contains(b, a) or a.rstrip("/") == b.rstrip("/"):
                    return True
    return False


def mandate_covers_plan(plan: Plan | None, mandate: Mandate | None) -> bool:
    """An active mandate covers its approved plan and, if allowed, later in-mandate revisions."""
    if plan is None or mandate is None:
        return False
    return mandate.plan_revision == plan.revision or (
        mandate.allowed_replanning and plan.revision >= mandate.plan_revision
    )


def mandate_denial(
    plan: Plan | None, mandate: Mandate | None, now: datetime, task_ids: set[str], *, revoked: bool = False,
) -> str | None:
    if not mandate_covers_plan(plan, mandate) or revoked:
        return "No active owner-approved mandate for the current plan."
    if now >= datetime.fromisoformat(mandate.expires_at):
        return "Mandate expired."
    if plan.revision > mandate.limits.max_plan_revisions:
        return "Plan revision limit exceeded."
    if len(task_ids) > mandate.limits.max_tasks:
        return "Task limit exceeded."
    try:
        for grant in mandate.grants:
            _scope(grant)
        for task in plan.tasks:
            for capability in task_capabilities(task):
                _scope(capability)
                if not any(covers(grant, capability) for grant in mandate.grants):
                    return f"Capability not granted for task {task.task_id!r}."
    except ValueError as exc:
        return f"Invalid capability: {exc}."
    return None


def amendment_denial(
    objective: Objective,
    current_plan: Plan | None,
    proposed_plan: Plan,
    mandate: Mandate | None,
    now: datetime,
    historical_task_ids: set[str],
    *,
    active_lead_id: str | None,
    active_lead_epoch: int | None,
    revoked: bool = False,
    policy_hold: bool = False,
) -> str | None:
    """Check whether a lead-proposed plan amendment fits within the current mandate and epoch."""
    if current_plan is None or mandate is None or revoked:
        return "No active owner-approved mandate for replanning."
    if policy_hold:
        return "Workflow has an unresolved policy violation."
    if not mandate.allowed_replanning:
        return "Mandate does not allow autonomous replanning."
    if active_lead_id is None or proposed_plan.proposer_id != active_lead_id:
        return "Only the active lead can propose a plan amendment."
    if active_lead_epoch is None or proposed_plan.lead_epoch != active_lead_epoch:
        return "Plan amendment references a stale lead epoch."
    if proposed_plan.parent_revision != current_plan.revision or proposed_plan.revision != current_plan.revision + 1:
        return "Plan amendment must build on the current plan revision."
    try:
        validate_plan(objective, proposed_plan)
    except ValueError as exc:
        return f"Invalid plan amendment: {exc}."
    all_ids = historical_task_ids | {task.task_id for task in proposed_plan.tasks}
    return mandate_denial(proposed_plan, mandate, now, all_ids, revoked=revoked)


def requires_mandate_gate(previous: Mandate | None, proposed: Mandate) -> bool:
    """Scope expansions and new CI grants require an exact owner decision."""
    if previous is None:
        return any(_touches_ci(grant) for grant in proposed.grants)
    old, new = asdict(previous.limits), asdict(proposed.limits)
    old_cost, new_cost = old.pop("cost"), new.pop("cost")
    return (
        any(not any(covers(grant, cap) for grant in previous.grants) for cap in proposed.grants)
        or any(new[key] > value for key, value in old.items())
        or any(unit not in old_cost or value > old_cost[unit] for unit, value in new_cost.items())
        or datetime.fromisoformat(proposed.expires_at) > datetime.fromisoformat(previous.expires_at)
        or any(
            not any(
                item.role == prior.role and item.provider_id == prior.provider_id
                and set(item.data_classes) <= set(prior.data_classes)
                for prior in previous.eligible_providers
            )
            for item in proposed.eligible_providers
        )
        or proposed.allowed_replanning and not previous.allowed_replanning
        or not set(previous.mandatory_gates) <= set(proposed.mandatory_gates)
    )
