"""Plan a CLI-backed discussion without starting a model or creating a database."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .doctor import _git_status, _probe
from .engine import MAX_GUEST_FALLBACKS
from .models import Participant, SessionConfig

# Public seat ID -> display name and local adapter key.
SPEAKERS = {
    "codex": ("Codex", "codex"),
    "claude": ("Claude", "claude-code"),
    "gemini": ("Gemini", "gemini"),
    "opencode": ("OpenCode", "opencode"),
}
EFFORTS = {
    "codex": ("low", "medium", "high", "xhigh", "max", "ultra", "persistent"),
    "claude": ("low", "medium", "high", "xhigh", "max"),
    "gemini": ("none", "low", "medium", "high", "xhigh", "max"),
}
MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,199}")


def select_participants(
    ids: list[str], models: dict[str, str], efforts: dict[str, str] | None = None,
) -> list[Participant]:
    if len(ids) < 2 or len(set(ids)) != len(ids) or set(ids) - SPEAKERS.keys():
        raise ValueError("Choose at least two distinct participants from " + ", ".join(SPEAKERS))
    if any(model and key not in ids for key, model in models.items()):
        raise ValueError("Set model IDs only for selected participants")
    efforts = efforts or {}
    for key, effort in efforts.items():
        if effort and (key not in ids or effort not in EFFORTS.get(key, ())):
            raise ValueError(f"Invalid reasoning effort or unselected participant: {key}")
    people = []
    for key in ids:
        name, provider = SPEAKERS[key]
        model = models.get(key, "")
        if key == "opencode" and not model.partition("/")[2]:
            raise ValueError("Select an explicit OpenCode model (provider/model)")
        if model and not MODEL_ID.fullmatch(model):
            raise ValueError(f"Invalid model ID for {key}")
        people.append(Participant(id=key, name=name, provider=provider, model=model, role="core",
                                  effort=efforts.get(key, "")))
    return people


def estimate_calls(config: SessionConfig) -> dict[str, int]:
    """Count adapter invocations, including a separate moderator turn."""
    core = len(config.participants)
    pool_size = len({m.strip().casefold() for m in config.eligible_guests})
    voters = core if pool_size else 0
    size = core + int(bool(pool_size))
    council = config.mode == "council"
    phases = {
        "vote_guest": voters,
        "independent": size if council else 0,
        "debate": size * config.debate_rounds if council else 0,
        "open_floor": 0 if council else config.max_turns,
        "synthesis": 1,
    }
    replacements = min(MAX_GUEST_FALLBACKS, max(0, pool_size - 1)) if council else 0
    expected = sum(phases.values())
    reserve = size if config.allow_follow_up else 0
    return {**phases, "expected": expected, "maximum": expected + replacements + reserve}


def longest_run(config: SessionConfig) -> float:
    """Seconds until the report if every answer used all its time. Parallel answers count once."""
    guests = len({m.strip().casefold() for m in config.eligible_guests})
    steps = config.max_turns
    if config.mode == "council":
        steps = 1 + config.debate_rounds + min(MAX_GUEST_FALLBACKS, max(0, guests - 1))
    discussion = (bool(guests) + steps + config.allow_follow_up) * config.turn_timeout_seconds
    if config.max_duration_seconds:  # The round open at the limit still finishes.
        discussion = min(discussion, config.max_duration_seconds + config.turn_timeout_seconds)
    return discussion + config.turn_timeout_seconds


def _workspace(config: SessionConfig) -> dict:
    if not config.workspace:
        return {"source": "question_only"}
    path = Path(config.workspace).resolve()
    if not path.is_dir():
        return {"source": "unavailable"}
    if not config.isolate_workspace:
        return {"source": "working_directory"}
    try:
        commit = _probe(["git", "-C", str(path), "rev-parse", "--verify", "HEAD"])
    except (OSError, subprocess.SubprocessError):
        return {"source": "unavailable"}
    if commit.returncode:
        return {"source": "unavailable"}
    return {"source": "git_head", "commit": commit.stdout.strip(), "working_tree": _git_status(path)}


def detected(binary: str | None) -> bool:
    # Explicit binary overrides may point at an executable that no longer exists.
    return bool(binary and shutil.which(binary))


def preview(config: SessionConfig, binaries: dict[str, str | None], *, source: str = "argument") -> dict:
    """The preview is advisory. Execution rechecks isolation and provider availability."""
    guests = config.eligible_guests
    moderator = config.moderator_id or config.participants[0].id
    if moderator not in {p.id for p in config.participants} | ({"guest"} if guests else set()):
        raise ValueError("Moderator must be a selected participant")
    workspace = _workspace(config)
    issues = []
    recipients = []
    for participant in config.participants:
        available = detected(binaries.get(participant.provider))
        recipients.append({"id": participant.id, "provider": participant.provider,
                           "model": participant.model or None, "detected": available})
        if participant.effort:
            recipients[-1]["effort"] = participant.effort
        if not available:
            issues.append(f"CLI not found: {participant.provider}")
    if guests and not detected(binaries.get(config.guest_provider)):
        issues.append(f"Guest CLI not found: {config.guest_provider}")
    if workspace["source"] == "unavailable":
        issues.append("Workspace unavailable. Choose a Git repository with a commit or omit --workspace.")
    if workspace["source"] == "working_directory" and any(p.provider == "gemini" for p in config.participants):
        issues.append("Gemini requires a disposable Git worktree for repository reviews.")
    if config.mode == "open_floor" and config.max_turns < len(recipients) + bool(guests):
        issues.append("Increase --max-turns to allow every participant a turn.")
    return {
        "schema_version": 1, "kind": "preview", "mode": config.mode, "participants": recipients,
        "moderator_id": moderator, "guest_pool": guests, "calls": estimate_calls(config),
        "input": {"source": source, "characters": len(config.topic) if source != "unspecified" else None},
        "workspace": workspace, "retention": "SQLite transcript on execution",
        "discussion_seconds": config.max_duration_seconds or None,
        "answer_timeout_seconds": config.turn_timeout_seconds,
        "synthesis_timeout_seconds": config.turn_timeout_seconds, "longest_seconds": longest_run(config),
        "tokens": None, "cost": None, "ready": not issues, "issues": issues,
    }


def print_preview(plan: dict) -> None:
    print("Preview only. No models called or session saved.")
    for p in plan["participants"]:
        effort = f" (effort {p['effort']})" if p.get("effort") else ""
        print(f"  {p['id']}: {p['model'] or 'CLI default'}{effort} ({'detected' if p['detected'] else 'not found'})")
    print(f"Preferred moderator: {plan['moderator_id']}")
    print("OpenCode guest candidates: " + (", ".join(plan["guest_pool"]) or "none"))
    counts = plan["calls"]
    print(f"Calls: {counts['expected']} expected, {counts['maximum']} maximum "
          f"({counts['vote_guest']} votes, {counts['independent']} openings, "
          f"{counts['debate']} critiques, {counts['open_floor']} floor turns, 1 synthesis)")
    limit = plan["discussion_seconds"]
    print(f"Time: up to {plan['answer_timeout_seconds']:g}s per answer, "
          + (f"no new rounds after {limit:g}s" if limit else "no overall limit")
          + f". At most {plan['longest_seconds']:g}s if every answer uses all its time.")
    ws = plan["workspace"]
    print(f"Input: {plan['input']['source']}. Workspace: {ws['source']}. {plan['retention']}.")
    if ws["source"] == "git_head":
        print(f"HEAD: {ws['commit']} ({ws['working_tree']}). Uncommitted files and edits are excluded.")
    print("Tokens and price unknown. Detection does not verify logins, model access or quota.")
    for issue in plan["issues"]:
        print("Blocked: " + issue)
