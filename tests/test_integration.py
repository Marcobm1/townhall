"""Exercise the consumer boundary with fake adapters and temporary databases."""

import json
import shutil
import subprocess
import sys
import threading
from dataclasses import replace
from importlib.resources import files
from pathlib import Path

import pytest

from townhall import (
    CallableAdapter,
    DemoAdapter,
    GeminiCLIAdapter,
    SessionConfig,
    TownHallEngine,
    TownHallStore,
    render_markdown,
)
from townhall.cli import default_core_participants, main
from townhall.server import TownHallRuntime, _picker_script, _render_session

ROOT = Path(__file__).resolve().parents[1]


def run_example(failure="", *, rounds=1):
    def answer(turn):
        if failure == "one" and turn.participant.id != "gemini":
            raise TimeoutError("private diagnostic")
        if turn.phase == failure or failure == "all":
            return None
        return "Moderator text" if turn.phase == "synthesis" else "Private transcript"

    stop = threading.Event()
    if failure == "cancel":
        stop.set()
    record = TownHallEngine(CallableAdapter(answer)).run(
        SessionConfig("Private question", default_core_participants(), debate_rounds=rounds),
        cancel_event=stop,
    )
    return replace(record, workspace="Private folder", budget_reached=failure == "budget")


@pytest.mark.parametrize(("failure", "status", "partial", "critiques"), [
    ("", "completed", False, 3),
    ("one", "completed", True, 1),
    ("synthesis", "completed", True, 3),
    ("debate", "completed", False, 0),
    ("independent", "completed", False, 3),
    ("cancel", "cancelled", False, 0),
    ("all", "failed", False, 0),
    ("budget", "completed", False, 3),
])
def test_review_result_also_drives_node_and_reports(tmp_path, failure, status, partial, critiques):
    record = run_example(failure)
    compact = record.review_result()
    assert compact["status"] == status and compact["partial"] is partial
    assert compact["review_complete"] is (not failure)
    assert compact["critique_replies"] == critiques
    assert compact["synthesis_failed"] is (failure == "synthesis")
    assert (compact["conclusion"] is None) is bool(failure)
    assert "private" not in json.dumps(compact).lower()

    markdown = render_markdown(record)
    runtime = TownHallRuntime(TownHallStore(tmp_path / "test.db"), demo=True)
    view = _render_session(runtime, record).decode()
    assert ("Review incomplete" in markdown) is bool(failure)
    assert ("Revisión incompleta" in view) is bool(failure)
    assert ("## Conclusion" in markdown) is (not failure)
    assert ("<h2>Conclusión</h2>" in view) is (not failure)
    if failure == "one":
        assert compact["missing_participant_ids"] == ["codex", "claude"]
        assert "1/3 participants" in markdown and "1/3" in view
    if failure == "debate":
        assert "0/3 received" in markdown and "Críticas: 0/3" in view
    if shutil.which("node"):
        proc = node_example(json.dumps(compact))
        assert not proc.returncode
        assert json.loads(proc.stdout)["recommendation"] == (None if failure else "Moderator text")


def node_example(payload):
    return subprocess.run(
        ["node", str(ROOT / "examples/node/ask-council.mjs"), "--stdin"],
        input=payload, encoding="utf-8", capture_output=True, timeout=15,
    )


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is optional for Python consumers")
def test_node_consumer_rejects_truncation_and_unknown_version():
    for payload in ('{"status":', '{"schema_version":2}', '{"schema_version":1,"review_complete":true}'):
        proc = node_example(payload)
        assert proc.returncode and not proc.stdout


def test_no_critique_requested_and_recovered_synthesis():
    brief = run_example(rounds=0).review_result()
    assert brief["review_complete"] and brief["critique_attempts"] == 0
    failed = run_example("synthesis")
    recovered = TownHallEngine(DemoAdapter()).retry_synthesis(failed, approved=True)
    assert recovered.review_result()["review_complete"]


@pytest.mark.parametrize("invalid", [None, 42, False, [], {"reply": "bad"}, "  "])
def test_callable_requires_nonempty_text(invalid):
    result = TownHallEngine(CallableAdapter(lambda _: invalid)).run(
        SessionConfig("test", default_core_participants(), debate_rounds=0)
    )
    assert result.status == "failed"
    assert all(not t.ok and not t.content.strip() and not t.error for t in result.turns)


def test_cli_compact_output_round_trips_and_keeps_progress_separate(tmp_path, capsys, monkeypatch):
    db = ["--db", str(tmp_path / "example.db")]
    assert main([*db, "demo", "--json", "--no-guest"]) == 0
    output = capsys.readouterr()
    assert "Phase:" in output.err and "Scripted offline" in output.err
    demo = json.loads(output.out)
    assert demo["schema_version"] == 1 and demo["review_complete"]
    assert demo["conclusion"]["disagreements"]
    assert main([*db, "show", demo["id"], "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == demo

    def fake(turn):
        if turn.participant.id != "gemini":
            raise RuntimeError("sensitive diagnostic")
        return "Only one voice"

    monkeypatch.setattr("townhall.cli.build_default_adapters", lambda: CallableAdapter(fake))
    assert main([*db, "run", "Question", "--no-guest", "--json"]) == 0
    output = capsys.readouterr()
    assert "sensitive" not in output.out + output.err
    partial = json.loads(output.out)
    assert partial["partial"] and partial["conclusion"] is None
    assert partial["missing_participant_ids"] == ["codex", "claude"]
    assert main([*db, "show", partial["id"], "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == partial

    monkeypatch.setattr("townhall.cli.build_default_adapters", lambda: CallableAdapter(lambda _: None))
    assert main([*db, "run", "Test", "--no-guest", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_planner_reasoning_flags_are_checked_and_previewed(monkeypatch, capsys):
    monkeypatch.setattr("townhall.cli.discover_adapters",
                        lambda: {key: sys.executable for key in ("codex", "claude-code", "gemini")})
    cmd = ["run", "Your question", "--dry-run", "--json", "--participants", "codex,claude,gemini"]
    assert main([*cmd, "--codex-effort", "high", "--claude-effort", "low", "--gemini-effort", "none"]) == 0
    participants = json.loads(capsys.readouterr().out)["participants"]
    assert [row["effort"] for row in participants] == ["high", "low", "none"]
    with pytest.raises(SystemExit) as exc:
        main([*cmd[:-1], "codex,gemini", "--claude-effort", "high"])
    assert exc.value.code == 2
    assert "unselected participant" in capsys.readouterr().err


def test_claude_picker_versions_reach_the_cli_preview(monkeypatch, capsys):
    releases, _ = json.JSONDecoder().raw_decode(_picker_script().split("const claudeReleases = ", 1)[1])
    assert {
        "claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-sonnet-5-5",
        "claude-fable-5-2", "claude-haiku-5-5", "claude-mythos-5-2", "claude-mythos-5-1",
    } <= releases.keys()
    monkeypatch.setattr("townhall.cli.discover_adapters",
                        lambda: {"codex": sys.executable, "claude-code": sys.executable})
    for model, label in releases.items():
        _, family, major, minor = model.split("-")
        assert label.endswith(f"{family.title()} {major}.{minor}")
        assert main(["run", "Test", "--dry-run", "--json", "--participants", "codex,claude",
                     "--claude-model", model, "--claude-effort", "high"]) == 0
        claude = json.loads(capsys.readouterr().out)["participants"][1]
        assert (claude["model"], claude["effort"]) == (model, "high")


def test_playground_contains_real_engine_results():
    page = files("townhall").joinpath("playground.html").read_text(encoding="utf-8")
    payload = page.split('<script id="sessions" type="application/json">')[1].split('</script>')[0]
    examples = json.loads(payload)
    assert len(examples) == 3 and examples[2]["title"] == "sample/cart"
    for topic in examples:
        results = topic["results"]
        assert len(topic["turns"]) == 6 and results["complete"]["review_complete"]
        assert results["missing"]["missing_participant_ids"] == ["codex"]
        assert results["critique"]["critique_replies"] == 0
        assert results["synthesis"]["synthesis_failed"]
        assert all(r["conclusion"] is None for k, r in results.items() if k != "complete")


@pytest.mark.parametrize("seat", ["gemini", "guest"])
@pytest.mark.parametrize("mode", ["council", "open_floor"])
def test_unisolated_workspace_blocks_all_model_calls_before_guest_vote(tmp_path, monkeypatch, seat, mode):
    calls = []
    adapter = GeminiCLIAdapter()
    monkeypatch.setattr(adapter, "run_turn", lambda turn: pytest.fail("unsafe adapter dispatched"))
    engine = TownHallEngine({
        seat: adapter, "default": CallableAdapter(lambda turn: calls.append(turn) or "ok"),
    })
    config = SessionConfig(
        "Test", default_core_participants(), mode=mode,
        workspace=str(tmp_path), isolate_workspace=False, guest_pool=["one", "two"],
    )
    result = engine.run(config)
    assert result.status == "failed" and "disposable Git worktree" in result.error
    assert not calls and not result.turns and result.review_result()["conclusion"] is None


def test_non_repo_cli_review_with_default_roster_refuses_before_dispatch(tmp_path, monkeypatch, capsys):
    import townhall.cli_adapters as adapters

    def forbidden(*args, **kwargs):
        pytest.fail("An unisolated review must not even probe model binaries")

    for name in ("find_agy", "find_claude", "find_codex", "find_opencode"):
        monkeypatch.setattr(adapters, name, forbidden)
    db = tmp_path / "reviews.db"
    assert main(["--db", str(db), "run", "Test", "--workspace", str(tmp_path), "--json"]) == 1
    output = capsys.readouterr()
    result = json.loads(output.out)
    assert result["status"] == "failed" and "require isolation" in output.err
    saved = TownHallStore(db).get(result["id"])
    assert "No models were called" in render_markdown(saved)
    assert not saved.turns
