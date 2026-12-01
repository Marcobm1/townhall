"""`townhall workflow-pilot`: run the AI-03 read-only pilot from the command line."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .models import Participant
from .workflow import Capability, Criterion, Mandate, Objective, Operation, Plan, Resource, ResourceKind
from .workflow_lead import ReadOnlyLeadAdapter
from .workflow_pilot import default_pilot_id, run_readonly_pilot, write_pilot_outputs

OWNER = "owner"


def add_pilot_parser(sub: argparse._SubParsersAction) -> None:
    pilot = sub.add_parser(
        "workflow-pilot",
        help="Run the read-only orchestration pilot with two real model families (no edits, no execution).",
    )
    pilot.add_argument("--workspace", required=True, help="Repository or folder the colleagues may read.")
    pilot.add_argument(
        "--participant", action="append", required=True, metavar="ID=PROVIDER[:MODEL[:EFFORT]]",
        help="Exactly two, from different model families, e.g. claude=claude-code:sonnet codex=codex:gpt-6-luna.",
    )
    pilot.add_argument("--goal", required=True, help="Harmless research or review objective.")
    pilot.add_argument("--criterion", default="Findings cite the files they are based on.",
                       help="How the objective's result would be verified.")
    pilot.add_argument("--read-scope", action="append", required=True,
                       help="Path inside the workspace the colleagues may read (repeatable, e.g. docs/).")
    pilot.add_argument("--resource-key", default="", help="Resource name (defaults to the workspace folder name).")
    pilot.add_argument("--advisor", default="", help="Participant ID that recommends the lead (default: first).")
    pilot.add_argument("--confirm-lead", default="ask",
                       help="'ask' (prompt), 'recommended', or a participant ID chosen by the owner.")
    pilot.add_argument("--approve-mandate", choices=["ask", "yes"], default="ask",
                       help="'ask' (prompt) or 'yes' to pre-approve the read-only mandate.")
    pilot.add_argument("--timeout", type=float, default=300.0, help="Seconds per model call.")
    pilot.add_argument("--output-dir", default="", help="Folder for the pilot JSON and Markdown reports.")


def _parse_participant(spec: str) -> Participant:
    pid, sep, rest = spec.partition("=")
    if not sep or not pid.strip() or not rest.strip():
        raise ValueError(f"invalid --participant {spec!r}; expected ID=PROVIDER[:MODEL[:EFFORT]]")
    provider, _, tail = rest.partition(":")
    model, effort = tail, ""
    if provider != "opencode" and tail.count(":") == 1:
        model, effort = tail.split(":")
    return Participant(id=pid.strip(), name=pid.strip(), provider=provider.strip(), model=model.strip(), effort=effort.strip())


def _ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def run_pilot_command(args: argparse.Namespace) -> int:
    try:
        participants = [_parse_participant(spec) for spec in args.participant]
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    workspace = str(Path(args.workspace).resolve())
    kind = ResourceKind.REPOSITORY if os.path.exists(os.path.join(workspace, ".git")) else ResourceKind.WORK_FOLDER
    resource = Resource(kind, args.resource_key or Path(workspace).name)
    grants = tuple(Capability(Operation.READ_ARTIFACT, resource, scope) for scope in dict.fromkeys(args.read_scope))
    objective = Objective(
        default_pilot_id(), OWNER, args.goal, (Criterion("findings", args.criterion),), (resource,),
        ("Read-only: never modify, create or delete files.", "Stay inside the granted read scopes."),
    )

    def confirm(recommended: str, rationale: str, candidates: tuple[str, ...]) -> str | None:
        print(f"-> Recommended lead: {recommended}\n   Rationale: {rationale}")
        choice = args.confirm_lead
        if choice == "ask":
            choice = _ask(f"   Confirm lead [{recommended}] or type another of {list(candidates)} (empty = stop): ")
            if choice.lower() in ("y", "yes"):
                choice = recommended
        if choice == "recommended":
            choice = recommended
        if not choice:
            return None
        print(f"-> Owner confirmed lead: {choice}")
        return choice

    def approve(mandate: Mandate, plan: Plan) -> bool:
        print(f"-> Plan v{plan.revision} by {plan.proposer_id}: {[t.task_id for t in plan.tasks]}")
        print(f"   Read-only grants: {[g.scope for g in mandate.grants]}; expires {mandate.expires_at}")
        if args.approve_mandate == "yes":
            print("-> Owner pre-approved the read-only mandate.")
            return True
        return _ask("   Approve this read-only mandate? [y/N]: ").lower() in ("y", "yes")

    db_path = Path(args.db) if args.db else Path.home() / ".townhall" / "workflow-pilot.sqlite3"
    try:
        result = run_readonly_pilot(
            objective, participants, grants,
            db_path=db_path, confirm_lead=confirm, approve_mandate=approve,
            adapter=ReadOnlyLeadAdapter(timeout_seconds=args.timeout), workspace=workspace,
            advisor_id=args.advisor or None,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for c in result.calls:
        status = "ok" if c.ok else f"{c.error_kind}: {c.error[:160]}"
        print(f"   [{c.phase}] {c.participant_id} ({c.model or 'default'}) {c.duration_seconds}s {status}")
    print(
        f"[pilot] {result.objective_id}: succeeded={result.succeeded} stage={result.stage_reached} "
        f"handoff={result.handoff_outcome or 'n/a'} lead={result.final_lead_id}@epoch{result.final_lead_epoch} "
        f"state={result.final_state} wall={result.wall_seconds:.1f}s"
    )
    if result.failure_stage:
        print(f"   stopped at {result.failure_stage}: {result.failure}")
    if args.output_dir:
        json_path, md_path = write_pilot_outputs(result, args.output_dir)
        print(f"   report: {md_path}\n   data: {json_path}")
    return 0 if result.succeeded else 1
