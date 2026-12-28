"""Tests for SQLite WAL TownHallStore, Markdown report rendering, and CLI subcommands."""

from __future__ import annotations

import sqlite3
from dataclasses import replace

from townhall.cli import main
from townhall.store import SCHEMA, TownHallStore, render_markdown


def test_legacy_turns_migrate_and_new_zero_survives_reopen(tmp_path):
    db = tmp_path / "legacy.sqlite3"
    legacy = SCHEMA.replace("tokens_in INTEGER,", "tokens_in INTEGER NOT NULL DEFAULT 0,").replace(
        "tokens_out INTEGER,", "tokens_out INTEGER NOT NULL DEFAULT 0,")
    with sqlite3.connect(db) as conn:
        conn.executescript(legacy)
        conn.execute("""INSERT INTO sessions(id, topic, mode, status, participants_json, started_at)
                        VALUES ('s', 'topic', 'council', 'completed', '[]', 1)""")
        conn.execute("""INSERT INTO turns(session_id, phase, round_num, participant_id, participant_name,
                        model, content, tokens_out) VALUES ('s', 'p', 1, 'a', 'A', 'model', 'reply', 5)""")
    store = TownHallStore(db)
    session = store.get("s")
    turn, = session.turns
    assert (turn.content, turn.tokens_in, turn.tokens_out) == ("reply", None, 5)
    session.turns = [replace(turn, tokens_in=0, tokens_out=None)]
    store.save(session)
    reopened, = TownHallStore(db).get("s").turns
    assert (reopened.tokens_in, reopened.tokens_out) == (0, None)


def test_demo_without_a_title_shows_distinct_scripted_positions(tmp_path, capsys):
    db_path = tmp_path / "demo.sqlite3"
    assert main(["--db", str(db_path), "demo"]) == 0
    assert "Scripted offline demo" in capsys.readouterr().out
    store = TownHallStore(db_path)
    session, = store.list_sessions()
    record = store.get(session["id"])
    assert "chat app" in record.topic
    for phase in ("independent", "debate"):
        assert len({turn.content for turn in record.turns if turn.phase == phase}) == 4
    assert record.conclusion.disagreements
    assert "scripted demo" in render_markdown(record)


def test_open_floor_demo_uses_distinct_turns_without_a_guest(tmp_path):
    db_path = tmp_path / "demo.sqlite3"
    assert main(["--db", str(db_path), "demo", "--no-guest", "--mode", "open_floor"]) == 0
    store = TownHallStore(db_path)
    session, = store.list_sessions()
    record = store.get(session["id"])
    assert record.guest_selection is None
    assert len({turn.content for turn in record.turns if turn.phase == "open_floor"}) == 6


def test_cli_demo_list_show_export_and_sqlite_roundtrip(tmp_path, capsys):
    db_path = tmp_path / "townhall.sqlite3"
    out_md = tmp_path / "report.md"

    rc = main(["--db", str(db_path), "demo", "Review Huo homepage and missing pieces", "--rounds", "1"])
    assert rc == 0
    demo_out = capsys.readouterr().out
    assert "Guest selected by majority: opencode-go/deepseek-v4-pro" in demo_out
    assert "## Conclusion" in demo_out
    assert "## Executive Summary" in demo_out
    assert "## Full Transcript" in demo_out

    store = TownHallStore(db_path)
    sessions = store.list_sessions()
    assert len(sessions) == 1
    sid = sessions[0]["id"]
    assert sessions[0]["status"] == "completed"
    assert sessions[0]["guest_model"] == "opencode-go/deepseek-v4-pro"

    loaded = store.get(sid)
    assert loaded is not None
    assert loaded.topic == "Review Huo homepage and missing pieces"
    assert loaded.guest_selection is not None
    assert len(loaded.guest_selection.votes) == 3
    assert len(loaded.participants) == 4
    assert loaded.conclusion is not None and len(loaded.conclusion.action_items) == 3

    md = render_markdown(loaded)
    assert "## Conclusion" in md
    assert "## Executive Summary" in md
    assert "## Guest Vote" in md
    assert "## Full Transcript" in md

    assert main(["--db", str(db_path), "list"]) == 0
    assert sid in capsys.readouterr().out

    assert main(["--db", str(db_path), "show", sid]) == 0
    assert "Review Huo homepage" in capsys.readouterr().out

    assert main(["--db", str(db_path), "export", sid, "-o", str(out_md)]) == 0
    capsys.readouterr()
    assert out_md.is_file()
    assert "## Conclusion" in out_md.read_text(encoding="utf-8")

    # Unknown session ID exits cleanly with code 1.
    assert main(["--db", str(db_path), "show", "missing-id"]) == 1
