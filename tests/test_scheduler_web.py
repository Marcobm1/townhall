"""Tests for Phase 3: recurring TownHallScheduler, allowed hours, standalone web UI, SSE & CSRF."""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from townhall import (
    CallableAdapter,
    DemoAdapter,
    Participant,
    ScheduleSpec,
    TownHallScheduler,
    TownHallStore,
    create_server,
    in_allowed_hours,
    is_schedule_due,
)
from townhall.cli import main


def _core() -> list[Participant]:
    return [
        Participant(id="gemini", name="Gemini", provider="gemini", model="gemini-4-neon", role="core"),
        Participant(id="codex", name="Codex", provider="codex", model="gpt-5.6-astra", role="core"),
        Participant(id="claude", name="Claude", provider="claude-code", model="claude-opus", role="core"),
    ]


def test_allowed_hours_windows_and_midnight_wrap():
    assert in_allowed_hours("", dt.datetime(2026, 11, 27, 3, 0)) is True
    assert in_allowed_hours("09:00-21:00", dt.datetime(2026, 11, 27, 9, 0)) is True
    assert in_allowed_hours("09:00-21:00", dt.datetime(2026, 11, 27, 20, 59)) is True
    assert in_allowed_hours("09:00-21:00", dt.datetime(2026, 11, 27, 21, 0)) is False
    assert in_allowed_hours("09:00-21:00", dt.datetime(2026, 11, 27, 8, 59)) is False
    # Overnight window (22:00 to 06:00).
    assert in_allowed_hours("22:00-06:00", dt.datetime(2026, 11, 27, 23, 30)) is True
    assert in_allowed_hours("22:00-06:00", dt.datetime(2026, 11, 27, 2, 15)) is True
    assert in_allowed_hours("22:00-06:00", dt.datetime(2026, 11, 27, 14, 0)) is False
    # 24:00 is how people write the end of the day.
    assert in_allowed_hours("18:00-24:00", dt.datetime(2026, 11, 27, 23, 59)) is True
    assert in_allowed_hours("18:00-24:00", dt.datetime(2026, 11, 27, 0, 0)) is False
    assert in_allowed_hours("24:00-06:00", dt.datetime(2026, 11, 27, 1, 0)) is False
    # Malformed strings fail closed.
    assert in_allowed_hours("99:00-10:00", dt.datetime(2026, 11, 27, 10, 0)) is False
    assert in_allowed_hours("not-a-window", dt.datetime(2026, 11, 27, 10, 0)) is False


def test_scheduler_tick_respects_interval_window_and_fires_callback(tmp_path):
    store = TownHallStore(tmp_path / "townhall.sqlite3")
    spec = ScheduleSpec(
        id="weekly-huo",
        name="Weekly Huo Review",
        topic="Review Huo status and next priorities",
        participants=_core(),
        guest_pool=["opencode-go/deepseek-v4-pro", "opencode-go/qwen4-max"],
        interval_hours=168.0,
        allowed_hours="09:00-21:00",
    )
    store.save_schedule(spec)

    finished_calls: list[tuple[str, str]] = []
    scheduler = TownHallScheduler(
        store,
        DemoAdapter(),
        on_finished=lambda s, r: finished_calls.append((s.id, r.id)),
    )

    # 1. Outside allowed hours (03:00) -> does NOT run.
    early_dt = dt.datetime(2026, 11, 27, 3, 0)
    assert is_schedule_due(spec, now_ts=early_dt.timestamp(), now_dt=early_dt) is False
    assert scheduler.tick(now_ts=early_dt.timestamp(), now_dt=early_dt) == []

    # 2. Inside allowed hours (11:00) -> runs once and updates last_run_at / last_session_id.
    midday_dt = dt.datetime(2026, 11, 27, 11, 0)
    ran = scheduler.tick(now_ts=midday_dt.timestamp(), now_dt=midday_dt)
    assert len(ran) == 1
    assert ran[0].status == "completed"
    assert finished_calls == [("weekly-huo", ran[0].id)]

    updated = store.get_schedule("weekly-huo")
    assert updated is not None and updated.last_session_id == ran[0].id

    # 3. One hour later -> interval (168h) not elapsed -> skipped.
    later_dt = midday_dt + dt.timedelta(hours=1)
    assert scheduler.tick(now_ts=later_dt.timestamp(), now_dt=later_dt) == []

    # 4. 7 days later -> due again unless paused.
    next_week = midday_dt + dt.timedelta(hours=168)
    store.set_schedule_enabled("weekly-huo", False)
    assert scheduler.tick(now_ts=next_week.timestamp(), now_dt=next_week) == []
    store.set_schedule_enabled("weekly-huo", True)
    ran2 = scheduler.tick(now_ts=next_week.timestamp(), now_dt=next_week)
    assert len(ran2) == 1 and ran2[0].id != ran[0].id


def _weekly(sid: str, **fields) -> ScheduleSpec:
    return ScheduleSpec(id=sid, name=sid, topic=f"Review {sid}", participants=_core(), debate_rounds=0, **fields)


def test_a_tick_looks_again_before_each_run(tmp_path):
    """The first review can take an hour. Whatever happened meanwhile to the others must count."""
    store = TownHallStore(tmp_path / "townhall.sqlite3")
    for sid in ("first", "paused", "deleted", "taken", "last"):
        store.save_schedule(_weekly(sid))
    first = store.list_schedules()[0].id
    others = {"paused", "deleted", "taken", "last", "first"} - {first}
    pause, delete, take, *_ = sorted(others)

    def meanwhile(request) -> str:
        if first in request.user_prompt:
            store.set_schedule_enabled(pause, False)
            store.delete_schedule(delete)
            store.mark_schedule_run(take, time.time(), "another-process")
        return "ok"

    ran = TownHallScheduler(store, CallableAdapter(meanwhile)).tick()
    assert [r.topic for r in ran] == [f"Review {sid}" for sid in (first, *(others - {pause, delete, take}))]
    assert store.get_schedule(take).last_session_id == "another-process"


def test_two_processes_cannot_claim_the_same_run(tmp_path):
    store = TownHallStore(tmp_path / "townhall.sqlite3")
    store.save_schedule(_weekly("weekly"))
    seen_by_both = store.get_schedule("weekly")
    assert store.claim_schedule(seen_by_both, 1000.0, "one") is True
    assert store.claim_schedule(seen_by_both, 1000.0, "two") is False
    assert store.get_schedule("weekly").last_session_id == "one"


def _http_get(url: str) -> tuple[int, str, dict[str, str]]:
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.status, resp.read().decode("utf-8"), dict(resp.headers)


def _http_post_form(url: str, data: dict[str, str]) -> tuple[int, str, str]:
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8"), resp.headers.get("Location", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8"), exc.headers.get("Location", "")


def test_live_form_previews_without_dispatch_and_rechecks_at_confirmation(tmp_path, monkeypatch):
    tools = {"codex": sys.executable, "claude-code": sys.executable}
    monkeypatch.setattr("townhall.server.discover_adapters", lambda: tools)
    calls = []
    adapter = CallableAdapter(lambda turn: calls.append(turn) or "ok")
    store = TownHallStore(tmp_path / "web.sqlite3")
    server, runtime = create_server(store, host="127.0.0.1", port=0, adapter=adapter)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        _, home, _ = _http_get(base)
        assert "/sessions/preview" in home
        assert re.search(r"name='seat_gemini'[^>]*\bdisabled\b", home)
        assert "No detectado" in home and "name='model_gemini'" not in home
        url = f"{base}/sessions/preview"
        data = {"csrf": runtime.csrf_token, "topic": "Should we <test> 'this'?", "rounds": "1",
                "seat_codex": "on", "seat_claude": "on", "model_codex": "example", "moderator": "claude",
                "model_claude": "claude-opus-5-6", "effort_codex": "high", "effort_claude": "medium"}
        assert _http_post_form(url, {**data, "csrf": "wrong"})[0] == 403
        for invalid in ({"moderator": "gemini"}, {"seat_codex": ""}, {"rounds": "bad"}):
            assert _http_post_form(url, {**data, **invalid})[0] == 400
        status, page, _ = _http_post_form(url, data)
        assert status == 200 and "Hasta 5 llamadas" in page and "example" in page
        assert "<test>" not in page and "&lt;test&gt;" in page and "/sessions/start" in page
        confirmation = {k: html.unescape(v) for k, v in re.findall("name='([^']+)' value='([^']*)'", page)}
        assert confirmation["topic"] == data["topic"]
        assert confirmation["model_claude"] == data["model_claude"]
        assert confirmation["effort_codex"] == "high" and "razonamiento medium" in page
        start = f"{base}/sessions/start"
        tools.pop("codex")
        assert _http_post_form(start, confirmation)[0] == 400
        tools["codex"] = sys.executable
        assert _http_post_form(start, {**confirmation, "commit": "unexpected"})[0] == 400
        assert not calls and not store.list_sessions()
        # Capture what a browser could see immediately before SQLite commits the result.
        original_save = store.save
        before_commit = []

        def observe_save(record):
            if record.status == "completed":
                run = runtime.get_active(record.id)
                before_commit.append((run.done, [e["type"] for e in run.events]))
            return original_save(record)

        monkeypatch.setattr(store, "save", observe_save)
        status, _, location = _http_post_form(start, confirmation)
        assert status == 303
        deadline = time.monotonic() + 10
        while runtime.active_runs() and time.monotonic() < deadline:
            time.sleep(.02)
        record = store.get(location.split("/")[-1])
        assert before_commit and all(not done and "session_completed" not in events for done, events in before_commit)
        assert runtime.get_active(record.id).events[-1]["type"] == "session_completed"
        assert record.topic == data["topic"] and record.review_result()["review_complete"]
        assert len(calls) == 5 and calls[-1].participant.id == "claude"
        assert all(turn.participant.effort == data["effort_" + turn.participant.id] for turn in calls)
        assert all(turn.participant.model == data["model_" + turn.participant.id] for turn in calls)
    finally:
        runtime.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_standalone_web_server_csrf_sessions_xss_escape_and_schedules(tmp_path):
    store = TownHallStore(tmp_path / "web.sqlite3")
    server, runtime = create_server(store, host="127.0.0.1", port=0, demo=True)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        st, body, headers = _http_get(f"{base}/healthz")
        assert st == 200 and json.loads(body)["ok"] is True
        assert headers.get("X-Content-Type-Options") == "nosniff"

        st_home, home_html, _ = _http_get(f"{base}/")
        assert st_home == 200 and "Nuevo debate" in home_html
        assert DemoAdapter.SAMPLE_TOPIC in home_html
        assert "respuestas de ejemplo" in home_html
        assert "href='/playground'" in home_html
        st_page, page, _ = _http_get(f"{base}/playground")
        assert st_page == 200 and 'id="sessions"' in page and '<main id="lab"' in page
        assert not runtime.active_runs() and not store.list_sessions()

        # POST without valid CSRF must be rejected with 403.
        st_bad, _, _ = _http_post_form(f"{base}/sessions", {"csrf": "wrong", "topic": "Hi"})
        assert st_bad == 403

        # Start a session with an XSS payload in topic; verify escaping and completion.
        xss_topic = "Check <script>alert(1)</script> security"
        st_create, _, loc = _http_post_form(
            f"{base}/sessions",
            {
                "csrf": runtime.csrf_token,
                "topic": xss_topic,
                "mode": "council",
                "rounds": "1",
                "answer_minutes": "1",
                "moderator": "claude",
            },
        )
        assert st_create == 303 and loc.startswith("/sessions/")
        sid = loc.split("/")[-1]

        # Wait for background DemoAdapter run to finish.
        deadline = time.time() + 10.0
        rec = None
        while time.time() < deadline:
            rec = store.get(sid)
            if rec and rec.status == "completed":
                break
            time.sleep(0.05)
        assert rec is not None and rec.status == "completed"

        st_detail, detail_html, _ = _http_get(f"{base}/sessions/{sid}")
        assert st_detail == 200
        assert "<script>alert(1)</script>" not in detail_html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in detail_html
        assert "Conclusión" in detail_html
        assert "Resumen ejecutivo" in detail_html
        assert "Elección del 4º modelo invitado" in detail_html
        assert "Conversación completa" in detail_html
        assert "Completada" in detail_html and "Posiciones iniciales · ronda 1" in detail_html
        assert "independent" not in detail_html and "href='#mark-claude'" in detail_html

        st_md, md_text, _ = _http_get(f"{base}/sessions/{sid}.md")
        assert st_md == 200 and "## Conclusion" in md_text

        st_api, api_text, _ = _http_get(f"{base}/api/sessions/{sid}")
        assert st_api == 200 and json.loads(api_text)["status"] == "completed"

        # SSE endpoint returns a clean completion event for a finished session.
        st_sse, sse_body, _ = _http_get(f"{base}/api/sessions/{sid}/events")
        assert st_sse == 200 and "session_completed" in sse_body

        # Schedule lifecycle via HTTP: create -> toggle -> run now -> delete.
        st_sc, _, _ = _http_post_form(
            f"{base}/schedules",
            {
                "csrf": runtime.csrf_token,
                "name": "Semanal",
                "topic": "Revisión semanal",
                "interval_hours": "168",
                "allowed_hours": "09:00-21:00",
            },
        )
        assert st_sc == 303
        scheds = store.list_schedules()
        assert len(scheds) == 1
        sc_id = scheds[0].id

        assert _http_post_form(f"{base}/schedules/{sc_id}/toggle", {"csrf": runtime.csrf_token})[0] == 303
        assert store.get_schedule(sc_id).enabled is False

        st_run, _, run_loc = _http_post_form(f"{base}/schedules/{sc_id}/run", {"csrf": runtime.csrf_token})
        assert st_run == 303 and run_loc.startswith("/sessions/")

        _, home_html, _ = _http_get(f"{base}/")
        assert "10 min por respuesta" in home_html and "min en total" not in home_html

        # A window that never opens is refused, instead of a schedule that silently never runs.
        form = {"csrf": runtime.csrf_token, "name": "Noche", "topic": "x"}
        status, message, _ = _http_post_form(f"{base}/schedules", {**form, "allowed_hours": "9 to 21"})
        assert status == 400 and "09:00-21:00" in message and len(store.list_schedules()) == 1

        # An old row that cannot run says so, and it is not counted as a run.
        store.save_schedule(_weekly("old", mode="retired-mode", max_duration_seconds=600, turn_timeout_seconds=180))
        assert "3 min por respuesta, 10 min en total" in _http_get(f"{base}/")[1]
        status, message, _ = _http_post_form(f"{base}/schedules/old/run", {"csrf": runtime.csrf_token})
        assert status == 400 and "retired-mode" in message and store.get_schedule("old").last_run_at == 0
        store.delete_schedule("old")

        assert _http_post_form(f"{base}/schedules/{sc_id}/delete", {"csrf": runtime.csrf_token})[0] == 303
        assert store.list_schedules() == []
    finally:
        runtime.stop()
        server.shutdown()
        server.server_close()


def test_cli_schedule_subcommands(tmp_path, capsys):
    db = str(tmp_path / "cli_sched.sqlite3")
    assert main(["--db", db, "schedule", "add", "Weekly", "Check repo", "--hours", "168"]) == 0
    out = capsys.readouterr().out
    assert "Created schedule" in out
    sc_id = out.split()[2].rstrip(":")

    assert main(["--db", db, "schedule", "list"]) == 0
    assert "every 168h, 10 min per answer  Weekly" in capsys.readouterr().out

    for bad in (["--allowed-hours", "9-21"], ["--hours", "nan"], ["--hours", "0"], ["--max-seconds", "inf"]):
        assert main(["--db", db, "schedule", "add", "Bad", "Check repo", *bad]) == 2
        assert "Could not create the schedule" in capsys.readouterr().err

    assert main(["--db", db, "schedule", "tick", "--demo"]) == 0
    assert "Ran 1 due schedule(s)." in capsys.readouterr().out

    assert main(["--db", db, "schedule", "toggle", sc_id]) == 0
    assert "paused" in capsys.readouterr().out

    assert main(["--db", db, "schedule", "delete", sc_id]) == 0
    assert "Deleted schedule" in capsys.readouterr().out


def test_loopback_server_rejects_foreign_host_header(tmp_path):
    """DNS rebinding guard: a loopback server only answers loopback Host names."""
    store = TownHallStore(tmp_path / "host.sqlite3")
    server, runtime = create_server(store, host="127.0.0.1", port=0, demo=True)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def _status(method: str, host_header: str, data: bytes | None = None) -> int:
        req = urllib.request.Request(f"{base}/", data=data, method=method, headers={"Host": host_header})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

    try:
        assert _status("GET", f"localhost:{port}") == 200
        assert _status("GET", f"[::1]:{port}") == 200
        assert _status("GET", f"attacker.example:{port}") == 421
        form = urllib.parse.urlencode({"csrf": runtime.csrf_token, "topic": "x"}).encode()
        assert _status("POST", "attacker.example", form) == 421
        assert store.list_sessions() == []
    finally:
        runtime.stop()
        server.shutdown()
        server.server_close()


def test_non_loopback_server_skips_host_check(tmp_path):
    store = TownHallStore(tmp_path / "any.sqlite3")
    server, runtime = create_server(store, host="0.0.0.0", port=0, demo=True)
    try:
        assert runtime.loopback_only is False
    finally:
        server.server_close()


def test_cli_run_warns_when_workspace_is_not_isolated(tmp_path, monkeypatch, capsys):
    import townhall.cli as cli_mod

    monkeypatch.setattr(cli_mod, "build_default_adapters", lambda: DemoAdapter())
    folder = tmp_path / "plain-folder"
    folder.mkdir()
    db = str(tmp_path / "warn.sqlite3")
    assert main(["--db", db, "run", "Review", "--workspace", str(folder), "--no-guest"]) == 0
    assert "workspace is not isolated" in capsys.readouterr().err


def test_a_schedule_that_cannot_run_is_recorded_once_and_does_not_block_the_others(tmp_path):
    store = TownHallStore(tmp_path / "townhall.sqlite3")
    for key, rounds in (("a-good", 1), ("b-broken", 9), ("c-good", 1)):
        store.save_schedule(ScheduleSpec(id=key, name=key, topic=key, participants=_core(), debate_rounds=rounds))
    scheduler = TownHallScheduler(store, DemoAdapter())
    ran = {r.topic: r for r in scheduler.tick()}
    assert {topic: r.status for topic, r in ran.items()} == {
        "a-good": "completed", "b-broken": "failed", "c-good": "completed"}
    assert "debate_rounds" in store.get(ran["b-broken"].id).error
    assert scheduler.tick() == []


def test_a_restart_does_not_repeat_a_scheduled_review_that_had_started(tmp_path):
    class Crash(BaseException):
        """Stands in for the process dying halfway through a review."""

    store = TownHallStore(tmp_path / "townhall.sqlite3")
    store.save_schedule(ScheduleSpec(id="weekly", name="weekly", topic="Review", participants=_core()))

    def die(_request):
        raise Crash

    try:
        TownHallScheduler(store, CallableAdapter(die)).tick()
    except Crash:
        pass
    calls = []
    after_restart = TownHallScheduler(store, CallableAdapter(lambda r: calls.append(r) or "ok"))
    assert after_restart.tick() == [] and calls == []
    assert store.get(store.get_schedule("weekly").last_session_id).status == "running"


def test_forms_with_bad_numbers_get_an_answer_and_old_runs_leave_memory(tmp_path, monkeypatch):
    monkeypatch.setattr("townhall.server.KEEP_FINISHED_RUNS", 2)
    server, runtime = create_server(TownHallStore(tmp_path / "t.sqlite3"), port=0, demo=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        for path, extra in (("/sessions", {"rounds": "abc"}), ("/sessions", {"answer_minutes": "nan"}),
                            ("/sessions", {"total_minutes": "9999"}), ("/schedules", {"name": "n", "total_minutes": "-1"}),
                            ("/schedules", {"name": "n", "interval_hours": "weekly"})):
            body = urllib.parse.urlencode({"csrf": runtime.csrf_token, "topic": "Q", **extra}).encode()
            try:
                urllib.request.urlopen(base + path, body, timeout=5)
                raise AssertionError("expected a 400")
            except urllib.error.HTTPError as exc:
                assert exc.code == 400 and "must be numbers" in exc.read().decode()
        config = ScheduleSpec(id="x", name="x", topic="Q", participants=_core()).to_session_config()
        for _ in range(5):
            sid = runtime.start_session(config, interactive=False)
            run = runtime.get_active(sid)
            with run.cond:
                assert run.cond.wait_for(lambda run=run: run.done, timeout=10)
        assert len(runtime._active) == 3 and sid in runtime._active
    finally:
        server.shutdown()
        server.server_close()
        runtime.stop()
