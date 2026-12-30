"""Command-line interface for Town Hall."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import TypeVar

from .adapter import DemoAdapter
from .cli_adapters import build_default_adapters, discover_adapters
from .doctor import print_diagnostics
from .engine import TownHallEngine
from .models import DEFAULT_TURN_TIMEOUT_SECONDS, Participant, ScheduleSpec, SessionConfig, SessionEvent
from .planning import EFFORTS, MODEL_ID, SPEAKERS, preview, print_preview, select_participants
from .scheduler import TownHallScheduler, check_schedule
from .server import create_server, is_loopback_host
from .store import TownHallStore, render_markdown
from .workflow_demo import run_offline_demo
from .workflow_pilot_cli import add_pilot_parser, run_pilot_command

T = TypeVar("T")

DEFAULT_GUEST_POOL = [
    "opencode-go/deepseek-v4-pro",
    "opencode-go/qwen4-max",
    "opencode-go/kimi-k3.1-pro",
    "opencode-go/glm-5.3",
]


def default_db_path() -> Path:
    env_path = os.environ.get("TOWNHALL_DB", "").strip()
    if env_path:
        return Path(env_path)
    return Path.home() / ".townhall" / "townhall.sqlite3"


def default_core_participants(
    *,
    gemini_model: str = "gemini-4-neon",
    codex_model: str = "gpt-5.6-astra",
    claude_model: str = "claude-opus",
) -> list[Participant]:
    return [
        Participant(id="gemini", name="Gemini", provider="gemini", model=gemini_model, role="core"),
        Participant(id="codex", name="Codex", provider="codex", model=codex_model, role="core"),
        Participant(id="claude", name="Claude", provider="claude-code", model=claude_model, role="core"),
    ]


def _print_event(ev: SessionEvent, *, machine: bool = False) -> None:
    if machine:
        if ev.type == "phase_started":
            print(f"-> Phase: {ev.payload.get('phase')}", file=sys.stderr)
        return
    if ev.type == "session_started" and ev.payload.get("workspace_isolated"):
        print("-> Isolated disposable git worktree created (read-only guard active)")
    elif ev.type == "phase_started":
        print(f"-> Phase: {ev.payload.get('phase')} (round {ev.payload.get('round_num')})")
    elif ev.type == "guest_selected":
        print(
            f"-> Guest selected by {ev.payload.get('method')}: "
            f"{ev.payload.get('chosen_model')}"
        )
    elif ev.type == "budget_reached":
        print("-> Time budget reached; moving to synthesis")
    elif ev.type == "turn_completed":
        status = "ok" if ev.payload.get("ok") else f"error: {ev.payload.get('error') or 'invalid or empty reply'}"
        print(f"   [{ev.payload.get('participant_name')}] {status}")


def _add_session_flags(subparser: argparse.ArgumentParser, *, demo: bool = False, doctor: bool = False) -> None:
    _add_json_flag(subparser)
    if demo:
        subparser.add_argument(
            "topic", nargs="?", default=DemoAdapter.SAMPLE_TOPIC,
            help="Optional session title. The demo always plays the same scripted chat example.",
        )
    elif not doctor:
        subparser.add_argument("topic", help="Question or '-' for up to 12,000 bytes of UTF-8 on stdin.")
    subparser.add_argument("--workspace", default="", help="Project folder to inspect (read-only).")
    subparser.add_argument("--mode", choices=["council", "open_floor"], default="council")
    subparser.add_argument("--rounds", type=int, default=1, help="Cross-critique rounds in council mode (0-3).")
    subparser.add_argument("--max-turns", type=int, default=6, help="Turn cap in open_floor mode.")
    subparser.add_argument("--max-seconds", type=float, default=0.0,
                           help="Stop starting rounds after this long. 0 (default) runs every planned round.")
    subparser.add_argument("--turn-timeout", type=float, default=DEFAULT_TURN_TIMEOUT_SECONDS, help="Time limit for each answer, in seconds.")
    subparser.add_argument("--moderator", default="claude" if demo else None, help="Preferred moderator (first selected participant, otherwise Claude).")
    subparser.add_argument("--lang", default="es", choices=["es", "en"])
    subparser.add_argument("--no-guest", action="store_true", help="Skip Phase 0 guest-model election.")
    if not demo:
        subparser.add_argument("--participants", help="Comma-separated seats from codex,claude,gemini,opencode. Disables the implicit guest.")
        for key in SPEAKERS:
            subparser.add_argument(f"--{key}-model", default="", help=f"Model for {key} (required for OpenCode).")
        for key, levels in EFFORTS.items():
            subparser.add_argument(f"--{key}-effort", default="", choices=levels,
                                   help=f"Override the reasoning level for {key} if supported by the model.")
        subparser.add_argument("--guest-pool", help="Opt in to a vote among these comma-separated OpenCode models.")
        subparser.add_argument("--no-worktree", action="store_true", help="Use the working directory. Incompatible with a workspace and Gemini.")


def _add_json_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Print one result or preview as JSON. Progress goes to stderr.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="townhall", description="Ask AI models to review a question or repository together.")
    p.add_argument("--db", default="", help="Path to SQLite database (default: ~/.townhall/townhall.sqlite3)")
    sub = p.add_subparsers(dest="cmd", required=True)

    run_p = sub.add_parser("run", help="Run a live read-only Town Hall using local CLIs.")
    _add_session_flags(run_p)
    run_p.add_argument("--dry-run", action="store_true", help="Preview recipients and call limits without calling models or opening SQLite.")

    demo = sub.add_parser("demo", help="Try a scripted debate offline.")
    _add_session_flags(demo, demo=True)

    serve = sub.add_parser("serve", help="Start the standalone Town Hall web UI & scheduler.")
    serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1).")
    serve.add_argument("--port", type=int, default=8765, help="Port number (default: 8765).")
    serve.add_argument("--demo", action="store_true", help="Use offline DemoAdapter instead of local CLIs.")
    serve.add_argument("--poll-seconds", type=float, default=60.0, help="Scheduler poll interval in seconds.")

    sched = sub.add_parser("schedule", help="Manage recurring Town Hall schedules (weekly/daily reviews).")
    sched_sub = sched.add_subparsers(dest="sched_cmd", required=True)
    sched_sub.add_parser("list", help="List saved schedules.")

    s_add = sched_sub.add_parser("add", help="Create a recurring schedule.")
    s_add.add_argument("name", help="Short schedule label (e.g. 'Weekly Huo review').")
    s_add.add_argument("topic", help="Prompt or review goal.")
    s_add.add_argument("--workspace", default="", help="Optional project folder (read-only).")
    s_add.add_argument("--hours", type=float, default=168.0, help="Interval in hours (168 = weekly).")
    s_add.add_argument("--allowed-hours", default="", help="Optional HH:MM-HH:MM window (e.g. 09:00-21:00).")
    s_add.add_argument("--mode", choices=["council", "open_floor"], default="council")
    s_add.add_argument("--max-seconds", type=float, default=0.0,
                       help="Stop starting rounds after this long. 0 (default) runs every planned round.")
    s_add.add_argument("--moderator", default="claude")

    s_toggle = sched_sub.add_parser("toggle", help="Enable or pause a schedule.")
    s_toggle.add_argument("schedule_id")

    s_del = sched_sub.add_parser("delete", help="Delete a schedule.")
    s_del.add_argument("schedule_id")

    s_tick = sched_sub.add_parser("tick", help="Run all currently due schedules once.")
    s_tick.add_argument("--demo", action="store_true", help="Use offline DemoAdapter.")

    sub.add_parser("adapters", help="Show which local AI CLIs are detected on this computer.")
    doctor = sub.add_parser("doctor", help="Check local tools or preview a council with --participants.")
    _add_session_flags(doctor, doctor=True)

    ls = sub.add_parser("list", help="List saved Town Hall sessions.")
    ls.add_argument("--limit", type=int, default=20)

    show = sub.add_parser("show", help="Print a saved Town Hall report to stdout.")
    _add_json_flag(show)
    show.add_argument("session_id", help="Session ID to inspect.")

    exp = sub.add_parser("export", help="Export a saved Town Hall session as Markdown.")
    exp.add_argument("session_id", help="Session ID to export.")
    exp.add_argument("-o", "--output", required=True, help="Output Markdown file path.")

    wf_demo = sub.add_parser(
        "workflow-demo",
        help="Run the deterministic offline orchestration demo (repo and non-repo objectives).",
    )
    wf_demo.add_argument("--scenario", choices=["all", "repo", "folder"], default="all")
    wf_demo.add_argument("--output-dir", default="", help="Optional folder to write exported JSON and Markdown traces.")
    add_pilot_parser(sub)
    return p


def _run_until_stopped(run: Callable[[threading.Event], T]) -> T:
    """Ctrl+C stops the models and saves what they said, instead of leaving them running."""
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(run, stop)
        while True:
            try:
                while not job.done():
                    wait([job], timeout=0.2)  # Windows only delivers Ctrl+C between short waits.
                return job.result()
            except KeyboardInterrupt:
                print("Stopping the models...", file=sys.stderr)
                stop.set()


def _handle_schedule(args: argparse.Namespace, store: TownHallStore) -> int:
    if args.sched_cmd == "list":
        rows = store.list_schedules()
        if not rows:
            print("No schedules configured.")
            return 0
        for s in rows:
            st = "on " if s.enabled else "off"
            win = f" ({s.allowed_hours})" if s.allowed_hours else ""
            limits = f"{s.turn_timeout_seconds / 60:g} min per answer" + (
                f", {s.max_duration_seconds / 60:g} min in all" if s.max_duration_seconds else "")
            print(f"{s.id}  [{st}]  every {s.interval_hours:g}h{win}, {limits}  {s.name} — {s.topic[:60]}")
        return 0

    if args.sched_cmd == "add":
        try:
            spec = ScheduleSpec(
                id=uuid.uuid4().hex[:10],
                name=args.name,
                topic=args.topic,
                participants=default_core_participants(),
                mode=args.mode,
                workspace=args.workspace,
                guest_pool=list(DEFAULT_GUEST_POOL),
                max_duration_seconds=args.max_seconds,
                moderator_id=args.moderator,
                interval_hours=args.hours,
                allowed_hours=args.allowed_hours,
            )
            check_schedule(spec)
        except ValueError as exc:
            print(f"Could not create the schedule: {exc}", file=sys.stderr)
            return 2
        store.save_schedule(spec)
        print(f"Created schedule {spec.id}: {spec.name} (every {spec.interval_hours:g}h)")
        return 0

    if args.sched_cmd == "toggle":
        spec = store.get_schedule(args.schedule_id)
        if spec is None:
            print(f"Schedule not found: {args.schedule_id}", file=sys.stderr)
            return 1
        store.set_schedule_enabled(spec.id, not spec.enabled)
        print(f"Schedule {spec.id} is now {'enabled' if not spec.enabled else 'paused'}.")
        return 0

    if args.sched_cmd == "delete":
        if not store.delete_schedule(args.schedule_id):
            print(f"Schedule not found: {args.schedule_id}", file=sys.stderr)
            return 1
        print(f"Deleted schedule {args.schedule_id}.")
        return 0

    if args.sched_cmd == "tick":
        adapter = DemoAdapter() if args.demo else build_default_adapters()
        scheduler = TownHallScheduler(store, adapter, on_event=_print_event)
        ran = _run_until_stopped(lambda stop: scheduler.tick(cancel_event=stop))
        print(f"Ran {len(ran)} due schedule(s).")
        return 0

    return 2


def _live_config(args: argparse.Namespace) -> tuple[SessionConfig, str]:
    explicit = args.participants is not None
    ids = [s.strip() for s in args.participants.split(",")] if explicit else ["gemini", "codex", "claude"]
    people = select_participants(
        ids, {k: getattr(args, f"{k}_model") for k in SPEAKERS},
        {k: getattr(args, f"{k}_effort") for k in EFFORTS},
    )
    if args.no_guest and args.guest_pool is not None:
        raise ValueError("Choose either --no-guest or --guest-pool")
    pool = [] if explicit or args.no_guest else list(DEFAULT_GUEST_POOL)
    if args.guest_pool is not None:
        pool = [m.strip() for m in args.guest_pool.split(",") if m.strip()]
        if any(not MODEL_ID.fullmatch(m) for m in pool):
            raise ValueError("Invalid guest model ID")
    moderator = args.moderator if args.moderator is not None else (ids[0] if explicit else "claude")
    topic, source = ("(preview)", "unspecified") if args.cmd == "doctor" else (args.topic, "argument")
    if topic == "-":
        if args.workspace:
            raise ValueError("Supply stdin without --workspace to share only the selected text")
        data = sys.stdin.buffer.read(12_001)
        if len(data) > 12_000 or b"\0" in data:
            raise ValueError("stdin must contain at most 12,000 UTF-8 bytes and no NUL characters")
        topic, source = data.decode("utf-8-sig"), "stdin"
    config = SessionConfig(
        topic=topic, participants=people, mode=args.mode, workspace=args.workspace, guest_pool=pool,
        debate_rounds=args.rounds, max_turns=args.max_turns, max_duration_seconds=args.max_seconds,
        turn_timeout_seconds=args.turn_timeout, moderator_id=moderator, language=args.lang,
        isolate_workspace=not args.no_worktree, require_isolated_workspace=explicit and not args.no_worktree,
    )
    if moderator not in ids and not (moderator == "guest" and config.eligible_guests):
        raise ValueError("Moderator must be a selected participant")
    return config, source


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "doctor" and args.participants is None and not args.json:
        defaults = parser.parse_args(["doctor"])
        defaults.workspace, defaults.db = args.workspace, args.db
        if args == defaults:
            print_diagnostics(Path(args.workspace or "."))
            return 0
    if args.cmd in ("doctor", "run"):
        try:
            config, source = _live_config(args)
            dry_run = args.cmd == "doctor" or args.dry_run
            if dry_run or args.participants is not None:
                plan = preview(config, discover_adapters(), source=source)
                if dry_run:
                    if args.json:
                        print(json.dumps(plan))
                    else:
                        print_preview(plan)
                    return 0 if plan["ready"] else 1
                if not plan["ready"]:
                    print(" ".join(plan["issues"]), file=sys.stderr)
                    return 1
        except ValueError as exc:
            parser.error(str(exc))
    if args.cmd == "adapters":
        found = discover_adapters()
        for name, path in found.items():
            print(f"{name:12s}  {path or 'not found'}")
        return 0
    if args.cmd == "workflow-pilot":
        return run_pilot_command(args)
    if args.cmd == "workflow-demo":
        db_opt = Path(args.db) if args.db else None
        out_opt = Path(args.output_dir) if args.output_dir else None
        results = run_offline_demo(db_opt, scenario=args.scenario, output_dir=out_opt)
        for result in results:
            summary = result.trace["summary"]
            print(
                f"[{result.name}] {result.objective_id}: state={summary['state']} "
                f"lead={summary['lead_id']}@epoch{summary['lead_epoch']} "
                f"plan=v{summary['plan_revision']} mandate=m{summary['mandate_revision']} "
                f"handoffs={len(summary['handoffs'])} rejected={len(summary['rejected_proposals'])} "
                f"events={summary['events_total']}"
            )
            if out_opt is not None:
                print(f"  trace: {out_opt / (result.objective_id + '.trace.json')}")
                print(f"  report: {out_opt / (result.objective_id + '.trace.md')}")
        return 0

    db_path = Path(args.db) if args.db else default_db_path()
    store = TownHallStore(db_path)

    if args.cmd == "schedule":
        return _handle_schedule(args, store)

    if args.cmd == "serve":
        server, runtime = create_server(
            store,
            host=args.host,
            port=args.port,
            demo=args.demo,
            poll_seconds=args.poll_seconds,
        )
        runtime.start_background()
        if not is_loopback_host(args.host):
            print(
                f"WARNING: binding to {args.host} exposes an unauthenticated UI. Anyone who can reach "
                "this address can read saved sessions and start runs with your local CLI logins.",
                file=sys.stderr,
            )
        mode_str = "demo" if args.demo else "live"
        print(f"Town Hall ({mode_str}) listening on http://{args.host}:{args.port} (DB: {db_path})")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            runtime.stop()
            server.server_close()
        return 0

    if args.cmd in ("demo", "run"):
        if args.cmd == "demo":
            print(f"Scripted offline demo: {DemoAdapter.SAMPLE_TOPIC}", file=sys.stderr if args.json else sys.stdout)
            config = SessionConfig(
                topic=args.topic, participants=default_core_participants(), mode=args.mode,
                workspace=args.workspace, guest_pool=[] if args.no_guest else list(DEFAULT_GUEST_POOL),
                debate_rounds=args.rounds, max_turns=args.max_turns, max_duration_seconds=args.max_seconds,
                turn_timeout_seconds=args.turn_timeout, moderator_id=args.moderator, language=args.lang,
                isolate_workspace=False,
            )
            adapter = DemoAdapter()
        else:
            adapter = build_default_adapters()

        def _on_event(ev: SessionEvent) -> None:
            if (
                args.cmd == "run"
                and ev.type == "session_started"
                and config.workspace
                and not ev.payload.get("workspace_isolated")
            ):
                print(
                    "WARNING: the workspace is not isolated in a disposable git worktree. "
                    "Edit-capable adapters such as `agy` require isolation and will block this run.",
                    file=sys.stderr,
                )
            _print_event(ev, machine=args.json)

        engine = TownHallEngine(adapter, on_event=_on_event, checkpoints=store)
        record = _run_until_stopped(lambda stop: engine.run(config, cancel_event=stop))
        store.save(record)
        if args.json:
            print(json.dumps(record.review_result()))
        else:
            print()
            print(render_markdown(record))
            print(f"Saved session `{record.id}` in {db_path}")
        return 0 if record.status == "completed" else 1

    if args.cmd == "list":
        rows = store.list_sessions(limit=args.limit)
        if not rows:
            print("No Town Hall sessions recorded yet.")
            return 0
        for r in rows:
            guest = f" + {r['guest_model']}" if r["guest_model"] else ""
            print(f"{r['id']}  [{r['mode']}/{r['status']}]  {r['topic'][:72]}{guest}")
        return 0

    if args.cmd == "show":
        record = store.get(args.session_id)
        if record is None:
            print(f"Session not found: {args.session_id}", file=sys.stderr)
            return 1
        print(json.dumps(record.review_result()) if args.json else render_markdown(record))
        return 0

    if args.cmd == "export":
        record = store.get(args.session_id)
        if record is None:
            print(f"Session not found: {args.session_id}", file=sys.stderr)
            return 1
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(record), encoding="utf-8")
        print(f"Exported {args.session_id} -> {out}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
