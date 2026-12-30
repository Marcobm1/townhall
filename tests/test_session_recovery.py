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
    # Stand in for a host that has exclusively claimed this running checkpoint.
    calls = []
    cfg = replace(config(), workspace=str(tmp_path), isolate_workspace=False, debate_rounds=1)
    engine = TownHallEngine(CallableAdapter(lambda req: calls.append((req.phase, req.participant.id))
                                            or req.participant.id), checkpoints=store)
    with pytest.raises(ValueError):
        engine.resume(cfg, recovered)
    assert not calls
    result = engine.resume(cfg, recovered, approved=True)
    assert [pid for phase, pid in calls if phase == "independent"] == ["C"]
    assert len(calls) == 5
    assert result.status == "completed" and len(result.turns) == 7
    assert [t.content for t in result.turns[:3]] == ["A", "B", "C"]
    assert result.started_at == recovered.started_at
    store.save(result)
    with pytest.raises(ValueError):
        engine.resume(cfg, recovered, approved=True)


@pytest.mark.parametrize("mode", ["council", "open_floor"])
def test_resume_preserves_votes_and_prior_replies_and_can_finish_offline(tmp_path, mode):
    import threading

    from townhall import DemoAdapter

    cfg = replace(config(), mode=mode, guest_pool=["guest-x", "guest-y"], debate_rounds=2, max_turns=6)
    store = TownHallStore(tmp_path / "resume.db")
    baseline = TownHallEngine(DemoAdapter()).run(cfg)
    cut = replace(baseline, turns=baseline.turns[:-2], status="running", finished_at=0, conclusion=None)
    store.save(cut)
    cut = store.get(cut.id)
    calls = []

    class Counting(DemoAdapter):
        def run_turn(self, req):
            calls.append(req.phase)
            return super().run_turn(req)

    engine = TownHallEngine(Counting(), checkpoints=store)
    cancel = threading.Event()
    cancel.set()
    stopped = engine.resume(cfg, cut, approved=True, cancel_event=cancel)
    assert stopped.status == "cancelled" and stopped.turns == cut.turns and not calls
    with pytest.raises(ValueError):
        engine.resume(replace(cfg, workspace="/another"), cut, approved=True)
    assert not calls
    complete = engine.resume(cfg, cut, approved=True)
    assert calls == ["debate" if mode == "council" else "open_floor", "synthesis"]
    assert complete.turns[:-2] == cut.turns
    # Crash after synthesis, before the final save: recover without calling anyone.
    after = store.get(cut.id)
    assert len(after.turns) == len(baseline.turns)
    calls.clear()
    final = engine.resume(cfg, after, approved=True)
    assert final.status == "completed" and final.conclusion == complete.conclusion and not calls


def test_a_crash_after_the_report_does_not_hide_the_rounds_that_were_skipped(tmp_path):
    now = [0.0]

    def slow(req):
        now[0] += 30.0
        return req.phase

    store = TownHallStore(tmp_path / "t.db")
    cfg = replace(config(), debate_rounds=2, max_duration_seconds=60)
    live = TownHallEngine(CallableAdapter(slow), checkpoints=store, clock=lambda: now[0]).run(cfg, session_id="s")
    assert live.budget_reached and not live.review_result()["review_complete"]
    crashed = store.get("s")  # The final save never happened.
    assert crashed.status == "running" and crashed.turns[-1].phase == "synthesis"
    resumed = TownHallEngine(CallableAdapter(slow), checkpoints=store).resume(cfg, crashed, approved=True)
    assert resumed.budget_reached and not resumed.review_result()["review_complete"]


def test_a_model_stopped_in_mid_answer_is_asked_again_when_the_session_resumes(tmp_path):
    import threading

    stop = threading.Event()

    def stopped(req):
        stop.set()
        raise RuntimeError("Cancelled")

    store = TownHallStore(tmp_path / "t.db")
    TownHallEngine(CallableAdapter(stopped), checkpoints=store).run(config(), session_id="s", cancel_event=stop)
    assert store.get("s").turns == []
