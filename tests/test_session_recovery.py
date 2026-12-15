"""DV-02 and DV-03: no model binaries, repository, or network required."""
import subprocess
import sys
from dataclasses import replace
from textwrap import dedent

import pytest

from townhall import CallableAdapter, Participant, SessionConfig, TownHallEngine, TownHallStore


def config():
    return SessionConfig(topic="Test", participants=[
        Participant(n, n, "fake", n) for n in ("A", "B", "C")
    ], debate_rounds=0)


def test_partial_retry_is_approved_detached_and_only_calls_original_moderator(tmp_path):
    store = TownHallStore(tmp_path / "sessions.db")

    def flaky(req):
        if req.phase == "synthesis" or req.participant.id == "B":
            raise RuntimeError("offline")
        return "position"

    record = TownHallEngine(CallableAdapter(flaky), checkpoints=store).run(config())
    store.save(record)
    old = store.get(record.id)
    assert old.status == "completed" and old.partial and old.synthesis_failed
    assert old.to_dict()["missing_participant_ids"] == ["B"]
    calls = []
    engine = TownHallEngine(CallableAdapter(lambda req: calls.append(req) or "Done"))
    with pytest.raises(ValueError):
        engine.retry_synthesis(old)
    assert not calls
    new = engine.retry_synthesis(old, approved=True)
    assert [(r.phase, r.participant.id, r.read_only) for r in calls] == [("synthesis", "A", True)]
    assert old.synthesis_failed and old.turns == new.turns[:-1]
    assert new.conclusion.conclusion == "Done"
    assert new.partial and not new.synthesis_failed
    store.save(new)
    assert store.get(new.id).missing_participant_ids == ["B"]
    with pytest.raises(ValueError):
        engine.retry_synthesis(new, approved=True)
    legacy = replace(old, turns=old.turns[:-1])
    assert not legacy.synthesis_failed
    assert len(calls) == 1


def test_parallel_checkpoints_survive_process_exit_and_duplicate_delivery(tmp_path):
    path = tmp_path / "sessions.db"
    script = dedent("""
        import os, sys, threading
        from townhall import CallableAdapter, Participant, SessionConfig, TownHallEngine, TownHallStore
        def respond(req):
            if req.participant.id == "C":
                threading.Event().wait(15)
            return req.participant.id
        def event(ev):
            if ev.type == "turn_completed" and len(store.get("demo").turns) >= 2:
                os._exit(37)
        store = TownHallStore(sys.argv[1])
        cfg = SessionConfig(topic="Test", participants=[
            Participant(n, n, "fake", n) for n in ("A", "B", "C")
        ], isolate_workspace=False, workspace=sys.argv[2])
        TownHallEngine(CallableAdapter(respond), on_event=event, checkpoints=store).run(cfg, session_id="demo")
    """)
    result = subprocess.run([sys.executable, "-c", script, str(path), str(tmp_path)], timeout=25)
    assert result.returncode == 37
    store = TownHallStore(path)
    recovered = store.get("demo")
    assert recovered.status == "running"
    assert sorted(t.content for t in recovered.turns) == ["A", "B"]
    store.checkpoint_turn("demo", recovered.turns[0])
    assert store.get("demo").turns == recovered.turns
    with pytest.raises(ValueError, match="overwrite"):
        TownHallEngine(CallableAdapter(lambda req: "unexpected"), checkpoints=store).run(config(), session_id="demo")
