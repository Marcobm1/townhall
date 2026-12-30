"""Local detection and planning must never require accounts or spend model quota."""

import io
import json
import subprocess
import sys
from contextlib import nullcontext

import pytest

from townhall import CallableAdapter, SessionConfig, TownHallEngine, estimate_calls
from townhall.cli import main
from townhall.planning import SPEAKERS, select_participants
from townhall.sandbox import WorkspaceContext


@pytest.fixture
def local(tmp_path, monkeypatch):
    tools = {provider: sys.executable for _, provider in SPEAKERS.values()}
    calls = []

    def answer(turn):
        calls.append(turn)
        return "Response"

    db = tmp_path / "reviews.sqlite"
    monkeypatch.setenv("TOWNHALL_DB", str(db))
    monkeypatch.setattr("townhall.cli.discover_adapters", lambda: tools)
    monkeypatch.setattr("townhall.cli.build_default_adapters", lambda: CallableAdapter(answer))
    return tools, calls, db


def test_preview_matches_dispatch_and_never_opens_database(local, capsys):
    tools, calls, db = local
    del tools["opencode"]
    args = ["--participants", "codex,claude", "--moderator", "claude",
            "--codex-model", "test-1.0", "--rounds", "1", "--lang", "en", "--json"]
    assert main(["doctor", *args]) == 0
    doctor = json.loads(capsys.readouterr().out)
    assert doctor["input"] == {"source": "unspecified", "characters": None}
    assert main(["run", "Private question", "--dry-run", *args]) == 0
    output = capsys.readouterr()
    assert "Private" not in output.out + output.err
    plan = json.loads(output.out)
    assert plan["input"] == {"source": "argument", "characters": 16}
    assert plan == {**doctor, "input": plan["input"]}
    assert plan["kind"] == "preview" and plan["ready"] and plan["guest_pool"] == []
    assert plan["tokens"] is None and plan["cost"] is None
    assert plan["calls"] == {"vote_guest": 0, "independent": 2, "debate": 2, "open_floor": 0,
                             "synthesis": 1, "expected": 5, "maximum": 5}
    assert not calls and not db.exists()
    assert main(["run", "Private question", *args]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["review_complete"] and result["participant_ids"] == ["codex", "claude"]
    assert len(calls) == 5 and calls[-1].participant.id == "claude"
    assert {(t.participant.provider, t.participant.model) for t in calls} == {
        ("codex", "test-1.0"), ("claude-code", ""),
    }


@pytest.mark.parametrize(("extra", "expected", "maximum"), [
    ([], 12, 14),
    (["--no-guest"], 7, 7),
    (["--participants", "gemini,claude", "--rounds", "0"], 3, 3),
    (["--participants", "codex,opencode", "--opencode-model", "org/name",
      "--guest-pool", "org/name,org/other,org/test,org/TEST"], 9, 10),
    (["--mode", "open_floor", "--max-turns", "7"], 11, 11),
    (["--participants", "codex,claude", "--mode", "open_floor", "--max-turns", "3"], 4, 4),
])
def test_planned_calls_with_guests_and_open_floor(local, capsys, extra, expected, maximum):
    _, calls, db = local
    assert main(["run", "Test", *extra, "--dry-run", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not calls and not db.exists()
    assert (plan["calls"]["expected"], plan["calls"]["maximum"]) == (expected, maximum)
    assert main(["run", "Test", *extra]) == 0
    assert len(calls) == expected


@pytest.mark.parametrize(("extra", "limit", "longest"), [
    (["--no-guest", "--rounds", "3"], None, 50),                      # opening, 3 rounds, report
    ([], None, 60),                                                   # vote, opening, 2 fallbacks, round, report
    (["--no-guest", "--mode", "open_floor", "--max-turns", "9"], None, 100),
    (["--no-guest", "--rounds", "3", "--max-seconds", "15"], 15, 35),  # the round open at the limit finishes
])
def test_plan_tells_how_long_a_run_can_last(local, capsys, extra, limit, longest):
    assert main(["run", "Test", "--turn-timeout", "10", *extra, "--dry-run", "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert (plan["discussion_seconds"], plan["longest_seconds"]) == (limit, longest)
    assert main(["run", "Test", "--turn-timeout", "10", *extra, "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert f"At most {longest}s" in text and ("no overall limit" in text) is (limit is None)


def test_maximum_includes_actual_guest_fallbacks():
    cfg = SessionConfig("Test", select_participants(["codex", "claude"], {}),
                        guest_pool=["a", "b", "c", "d"])
    seen = []

    def answer(turn):
        seen.append(turn)
        if turn.participant.id == "guest" and turn.phase == "independent":
            if len([t for t in seen if t.participant.id == "guest"]) <= 2:
                raise TimeoutError
        return "Response"

    record = TownHallEngine(CallableAdapter(answer)).run(cfg)
    assert record.review_result()["review_complete"]
    assert len(seen) == estimate_calls(cfg)["maximum"] == 11


@pytest.mark.parametrize("extra", [
    ["--participants", "codex"], ["--participants", "codex,codex"],
    ["--participants", "unknown,claude"], ["--participants", "codex,opencode"],
    ["--participants", "codex,opencode", "--opencode-model", "missing-provider"],
    ["--participants", "codex,claude", "--moderator", "gemini"],
    ["--participants", "codex,claude", "--gemini-model", "unused"],
    ["--codex-model", "--unsafe=value"], ["--codex-model", "bad;name"],
    ["--max-seconds", "nan"], ["--turn-timeout", "inf"], ["--rounds", "4"],
    ["--guest-pool", "org/model", "--no-guest"],
])
def test_invalid_selections_stop_before_execution(local, extra):
    _, calls, db = local
    with pytest.raises(SystemExit) as exc:
        main(["run", "Test", *extra])
    assert exc.value.code == 2 and not calls and not db.exists()


@pytest.mark.parametrize("extra", [[], ["--mode", "open_floor", "--max-turns", "1"],
                                    ["--guest-pool", "org/model"]])
def test_missing_tool_or_insufficient_turns_blocks_execution(local, extra, capsys):
    tools, calls, db = local
    if not extra:
        tools["claude-code"] = str(db)
    tools.pop("opencode")
    args = ["run", "Test", "--participants", "codex,claude", *extra]
    assert main([*args, "--dry-run", "--json"]) == 1
    plan = json.loads(capsys.readouterr().out)
    assert not plan["ready"] and plan["issues"]
    assert main(args) == 1
    assert not calls and not db.exists()


def test_stdin_only_passes_selected_unicode_text(local, monkeypatch, capsys):
    _, calls, db = local
    question = "¿Reintentar?\n+ retry_once() 🧪"
    args = ["run", "-", "--participants", "codex,claude", "--json"]
    for dry_run in (True, False):
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(question.encode())))
        assert main(args + (["--dry-run"] if dry_run else [])) == 0
        out = json.loads(capsys.readouterr().out)
        if dry_run:
            assert out["input"] == {"source": "stdin", "characters": len(question)}
            assert not calls and not db.exists()
    assert len(calls) == 5 and all(not turn.workspace for turn in calls)
    assert all(question in t.user_prompt for t in calls if t.phase == "independent")


@pytest.mark.parametrize("raw", [b"", b"\xff", b"no\0", b"a" * 12_001])
def test_invalid_stdin_never_reaches_models(local, monkeypatch, raw):
    _, calls, db = local
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    for extra in ([], ["--workspace", "."]):
        with pytest.raises(SystemExit):
            main(["run", "-", *extra])
    assert not calls and not db.exists()


def test_preview_dirty_repository_and_failed_worktree(local, tmp_path, capsys, monkeypatch):
    _, calls, db = local
    args = ["run", "Test", "--workspace", str(tmp_path), "--participants", "codex,claude"]
    assert main(args) == 1
    capsys.readouterr()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init", "-q")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org",
        "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "test")
    (tmp_path / "private.txt").write_text("local")
    assert main([*args, "--dry-run", "--json"]) == 0
    output = capsys.readouterr()
    assert "private.txt" not in output.out and str(tmp_path) not in output.out
    assert json.loads(output.out)["workspace"] == {
        "source": "git_head", "commit": git("rev-parse", "HEAD"), "working_tree": "dirty",
    }
    assert not calls and not db.exists()
    monkeypatch.setattr("townhall.engine.disposable_worktree", lambda path, **kwargs: nullcontext(
        WorkspaceContext(path=path, original=path, isolated=False)))
    assert main(args) == 1
    assert not calls
