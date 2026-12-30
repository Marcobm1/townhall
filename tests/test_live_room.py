"""Live delivery, bounded follow-up and read-only GitHub source tests. No accounts required."""

import io
import json
import re
import stat
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError

import pytest

from townhall import (
    CallableAdapter,
    ClaudeCLIAdapter,
    CodexCLIAdapter,
    GeminiCLIAdapter,
    OpenAIHTTPAdapter,
    OpenCodeCLIAdapter,
    Participant,
    SessionConfig,
    TownHallEngine,
    TownHallStore,
    TurnRequest,
    create_server,
    estimate_calls,
    render_markdown,
)
from townhall import github
from townhall.discussion import LiveDiscussion

SEATS = [Participant("codex", "Codex", "codex", "demo"), Participant("claude", "Claude", "claude-code", "demo")]
SHA = "a" * 40


@contextmanager
def serve(tmp_path, adapter, demo=False):
    http, runtime = create_server(TownHallStore(tmp_path / "live.db"), port=0, adapter=adapter, demo=demo)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{http.server_port}"

    def post(path, **data):
        data.setdefault("csrf", runtime.csrf_token)
        request = urllib.request.Request(base + path, data=urllib.parse.urlencode(data).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode()
        except HTTPError as exc:
            return exc.code, exc.read().decode()

    try:
        yield runtime, base, post
    finally:
        runtime.stop()
        http.shutdown()
        http.server_close()
        thread.join(timeout=3)


def read_event(stream):
    seq = int(stream.readline().decode().removeprefix("id: "))
    event = json.loads(stream.readline().decode().removeprefix("data: "))
    assert stream.readline().strip() == b""
    return seq, event


def test_browser_receives_partial_text_before_turn_ends_and_can_redirect_every_reviewer(tmp_path):
    release = threading.Event()
    calls = []

    def answer(turn):
        calls.append(turn)
        if turn.phase == "independent":
            turn.on_text("Still speaking…")
            assert release.wait(8)
        return "Reconsidered" if turn.comments else "Initial view"

    with serve(tmp_path, CallableAdapter(answer)) as (rt, base, post):
        cfg = SessionConfig("</script><img src=x>", SEATS, allow_follow_up=True)
        sid = rt.start_session(cfg)
        url = f"/api/sessions/{sid}"
        try:
            with urllib.request.urlopen(base + f"/sessions/{sid}", timeout=5) as response:
                page = response.read().decode()
                assert "id=\"cast\"" in page and "EventSource" in page and "connect-src 'self'" in page
                assert "</script><img" not in page and "\\u003c/script>" in page
            with urllib.request.urlopen(base + url + "/events", timeout=5) as stream:
                while True:
                    seq, event = read_event(stream)
                    if event["type"] == "turn_text":
                        break
                assert event["payload"]["text"] == "Still speaking…"
                assert rt.get_active(sid).done is False
                assert post(url + "/comments", text="ignore", csrf="wrong")[0] == 403
                for invalid in ("", "a" * 801, "\0"):
                    assert post(url + "/comments", text=invalid)[0] == 400
                text = "What about <privacy> & café?"
                status, body = post(url + "/comments", text=text)
                assert status == 201 and json.loads(body)["id"] == 1
                while event["type"] != "audience_comment":
                    seq, event = read_event(stream)
                assert event["payload"]["text"] == text
                assert rt.store.get(sid).comments[0]["text"] == text
        finally:
            release.set()
        reconnect = urllib.request.Request(base + url + "/events", headers={"Last-Event-ID": str(seq)})
        with urllib.request.urlopen(reconnect, timeout=10) as stream:
            next_seq, event = read_event(stream)
            assert next_seq == seq + 1 and event["type"] != "audience_comment"
            rest = stream.read().decode()
            assert "session_completed" in rest and "comments_included" in rest
            assert "Reconsidered" in rest
        record = rt.store.get(sid)
        assert record.review_result()["review_complete"] and len(calls) == 5
        assert set(record.comments[0]["sent_to"]) == {"codex", "claude"}
        assert all(text in t.user_prompt and t.read_only for t in calls if t.phase != "independent")
        assert text in render_markdown(record) and "comments" not in record.review_result()
        assert post(url + "/comments", text="too late")[0] == 409
        assert not rt.active_runs()


def test_bidirectional_participants_can_take_an_update_inside_an_open_turn():
    room = LiveDiscussion("demo", lambda _: None, lambda *_: None)
    cfg = SessionConfig("Review", SEATS, debate_rounds=0, allow_follow_up=True)
    ready = threading.Barrier(2)
    sent = threading.Event()
    received = {}

    def answer(turn):
        if turn.phase == "independent":
            ready.wait(timeout=4)
            if turn.participant.id == "codex":
                room.submit("Focus on offline behavior")
                sent.set()
            assert sent.wait(3)
            received[turn.participant.id] = turn.read_updates()
            assert not turn.read_updates()
        return "ok"

    result = TownHallEngine(CallableAdapter(answer), discussion=room).run(cfg, session_id="demo")
    assert received == {"codex": ("Focus on offline behavior",), "claude": ("Focus on offline behavior",)}
    assert len(result.turns) == 3 and result.review_result()["review_complete"]


@pytest.mark.parametrize("mode", ["council", "open_floor"])
@pytest.mark.parametrize("reserve", [True, False])
def test_late_comments_have_one_bounded_response_per_missing_reviewer(mode, reserve):
    calls, events = [], []
    cfg = SessionConfig("Question", SEATS, mode=mode, debate_rounds=0, max_turns=2, allow_follow_up=reserve)
    room = LiveDiscussion("test", events.append, lambda *args: None)
    ready = threading.Barrier(2)

    def answer(turn):
        calls.append(turn)
        if turn.phase == "independent":
            ready.wait(timeout=4)
        if turn.participant.id == "claude" and turn.phase in ("independent", "open_floor"):
            room.submit("Check the cost")
            room.submit("Use weekly totals")
        return "ok"

    engine = TownHallEngine(CallableAdapter(answer), discussion=room)
    record = engine.run(cfg, session_id="test")
    assert record.review_result()["review_complete"]
    assert len(calls) == estimate_calls(cfg)["maximum"] == (5 if reserve else 3)
    assert calls[-1].phase == "synthesis" and calls[-1].comments == ("Check the cost", "Use weekly totals")
    if reserve:
        assert {t.participant.id for t in calls if t.phase == "debate" and t.comments} == {"codex", "claude"}
    else:
        assert record.comments[-1]["sent_to"] == ["codex"]
    with pytest.raises(RuntimeError):
        room.submit("After the report")


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_cli_streams_only_answer_text_before_process_exit(tmp_path, provider):
    signal = tmp_path / "first-chunk"
    program = tmp_path / "fake.py"
    program.write_text(r'''
import json, sys, time
from pathlib import Path
signal = Path(sys.argv[1])
sys.stdin.read()
print("not public",file=sys.stderr,flush=True)
if "stream-json" in sys.argv:
    assert "--include-partial-messages" in sys.argv and "plan" in sys.argv
    for kind in ("thinking_delta","text_delta"):
        print(json.dumps({"type":"stream_event","event":{"type":"content_block_delta",
             "delta":{"type":kind,"text":"first" if kind=="text_delta" else "not public"}}}),flush=True)
else:
    assert "read-only" in sys.argv
    print("first",end="",flush=True)
deadline=time.monotonic()+3
while not signal.exists() and time.monotonic()<deadline:
    time.sleep(.01)
assert signal.exists()
if "stream-json" in sys.argv:
    print(json.dumps({"type":"result","result":"first second"}))
else:
    print(" second")
''', encoding="utf-8")
    chunks = []

    def stream(text):
        chunks.append(text)
        if text == "first":
            signal.touch()

    cls = ClaudeCLIAdapter if provider == "claude" else CodexCLIAdapter
    adapter = cls(binary=[sys.executable, str(program), str(signal)])
    request = TurnRequest("test", "independent", 1, SEATS[provider == "claude"], "read only", "hi",
                          on_text=stream, timeout_seconds=6)
    result = adapter.run_turn(request)
    assert result.content == "first second" and result.ok
    assert chunks[0] == "first" and "not public" not in "".join(chunks)


@pytest.mark.parametrize("provider", ["gemini", "opencode"])
def test_json_streams_isolate_visible_answer_from_tool_events(tmp_path, provider):
    program = tmp_path / "fake.py"
    program.write_text(r'''
import json, sys
if "--standalone" in sys.argv:
    assert "--format" in sys.argv and "townhall-ro" in sys.argv
    print(json.dumps({"type":"tool_use","part":{"type":"tool","text":"private"}}))
    print(json.dumps({"type":"text","part":{"type":"text","messageID":"m1","text":"Reading files."}}))
    print(json.dumps({"type":"text","part":{"type":"text","messageID":"m2","text":"hello"}}))
else:
    for kind in ("tool","agent_response"):
        print(json.dumps({"event":"step_update","step_update":{
            "step_type":kind,"text_delta":"hello" if kind=="agent_response" else "private"}}))
    print(json.dumps({"event":"result","result":{"response":"hello"}}))
''', encoding="utf-8")
    chunks = []
    adapter = (GeminiCLIAdapter if provider == "gemini" else OpenCodeCLIAdapter)(binary=[sys.executable, str(program)])
    result = adapter.run_turn(TurnRequest("session", "independent", 1, SEATS[0], "read", "hello",
                                          on_text=chunks.append))
    assert result.ok and result.content == "hello"
    assert chunks == (["hello"] if provider == "gemini" else ["Reading files.", "hello"])


@pytest.mark.parametrize("finished", [True, False])
def test_compatible_http_stream_rejects_truncated_completion(monkeypatch, finished):
    chunks = []

    def fake_open(request, timeout):
        assert json.loads(request.data)["stream"]
        rows = [{"choices": [{"delta": {"reasoning": "private"}}]},
                {"choices": [{"delta": {"content": "first"}}]}]
        if finished:
            rows.append({"choices": [{"delta": {"content": " second"}, "finish_reason": "stop"}]})
        response = io.BytesIO(("".join("data: " + json.dumps(row) + "\n\n" for row in rows) + "data: [DONE]\n").encode())
        response.headers = {"Content-Type": "text/event-stream"}
        return response

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    adapter = OpenAIHTTPAdapter("http://127.0.0.1:8080")
    result = adapter.run_turn(TurnRequest("session", "independent", 1, SEATS[0], "read", "hello",
                                          on_text=chunks.append))
    assert result.ok is finished and chunks[0] == "first"
    assert result.content == ("first second" if finished else "")


def archive(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for path, data in files.items():
            z.writestr("snapshot/" + path, data)
        link = zipfile.ZipInfo("snapshot/link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "/outside")
    return buffer.getvalue()


@pytest.mark.parametrize("path", ["../outside", "bad\\file", "C:/bad", ".git/config", "folder/../../bad"])
def test_snapshot_rejects_unsafe_paths(tmp_path, path):
    # Keep the literal separator in the ZIP headers on both Windows and POSIX.
    raw = archive({path.replace("\\", "!"): "bad"}).replace(b"bad!file", b"bad\\file")
    with pytest.raises(ValueError):
        github._extract(raw, tmp_path)


def test_opencode_catalog_requires_local_consent_and_filters_output(tmp_path, monkeypatch):
    probes = []

    def probe(command, *, timeout):
        probes.append((command, timeout))
        return subprocess.CompletedProcess(command, 0,
            "b/test\n\x1b[32ma/text:v1\x1b[0m\nb/test\nnotice\nnot/a model\n"
            "https://example.test/\n/invalid\nunsafe/<script>\n", "diagnostic")

    tools = {"opencode": sys.executable, "codex": sys.executable}
    monkeypatch.setattr("townhall.server.discover_adapters", lambda: tools)
    monkeypatch.setattr("townhall.server._probe", probe)
    path = "/api/models/opencode"
    adapter = CallableAdapter(lambda _: pytest.fail("discovery cannot call a model"))
    with serve(tmp_path, adapter, demo=True) as (_, base, post):
        assert 'id="localPicker"' not in urllib.request.urlopen(base).read().decode()
        assert post(path)[0] == 403
    with serve(tmp_path, adapter) as (rt, base, post):
        home = urllib.request.urlopen(base).read().decode()
        assert 'id="localPicker"' in home and "name='model_opencode'" in home and "ChatGPT" in home
        assert post("/api/models/arbitrary")[0] == 404
        assert post(path, csrf="wrong")[0] == 403
        rt.loopback_only = False
        assert post(path)[0] == 403 and not probes
        rt.loopback_only = True
        code, data = post(path, command="ignored")
        assert code == 200 and json.loads(data) == {"models": ["a/text:v1", "b/test"]}
        assert probes == [([sys.executable, "models"], 20)]
        tools.pop("opencode")
        assert post(path)[0] == 400
        assert "name='model_opencode'" not in urllib.request.urlopen(base).read().decode()


@pytest.mark.parametrize(("key", "arguments", "output", "expected"), [
    ("codex", ["debug", "models"], json.dumps({"models": [
        {"slug": "codex/a", "visibility": "list", "instructions": "private text"},
        {"slug": "internal", "visibility": "hide"}, {"slug": "bad id", "visibility": "list"},
        {"slug": "codex/a", "visibility": "list"}, None]}), ["codex/a"]),
    ("codex", ["debug", "models"], "unparseable", []),
    ("codex", ["debug", "models"], '{"models": null}', []),
    ("gemini", ["models"], "gemini-a\tA\ngemini-b\tB\nwarning\ngemini-<unsafe>\n", ["gemini-a", "gemini-b"]),
])
def test_catalog_only_exposes_model_ids(tmp_path, monkeypatch, key, arguments, output, expected):
    probes = []

    def probe(command, *, timeout):
        probes.append(command)
        return subprocess.CompletedProcess(command, 0, output, "private text")

    monkeypatch.setattr("townhall.server.discover_adapters", lambda: {key: sys.executable})
    monkeypatch.setattr("townhall.server._probe", probe)
    with serve(tmp_path, CallableAdapter(lambda _: pytest.fail("unexpected call"))) as (_, base, post):
        urllib.request.urlopen(base).close()
        path = "/api/models/" + key
        assert post(path, csrf="wrong")[0] == 403 and not probes
        code, data = post(path, arguments="ignored")
        assert code == 200 and json.loads(data) == {"models": expected}
        assert probes == [[sys.executable, *arguments]]


@pytest.mark.parametrize("failure", [OSError(), subprocess.TimeoutExpired("models", 20), None])
def test_catalog_failure_leaves_manual_model_selection_available(monkeypatch, failure):
    from townhall import server

    def broken(command, **kwargs):
        if failure:
            raise failure
        return subprocess.CompletedProcess(command, 1, "hidden/model", "diagnostic")

    monkeypatch.setattr(server, "discover_adapters", lambda: {"opencode": sys.executable})
    monkeypatch.setattr(server, "_probe", broken)
    assert server._catalog_models("opencode") == []


def test_selected_view_and_models_survive_review(tmp_path, monkeypatch):
    tools = {"opencode": sys.executable, "codex": sys.executable}
    monkeypatch.setattr("townhall.server.discover_adapters", lambda: tools)
    form = dict(topic="Choose a view", seat_codex="on", seat_opencode="on", model_opencode="lab/test")
    calls = []
    with serve(tmp_path, CallableAdapter(lambda turn: calls.append(turn) or "ok")) as (_, _, post):
        for view in ("studio", "forum", "plaza", "untrusted#fragment"):
            code, page = post("/sessions/preview", **form, view=view)
            assert code == 200 and not calls
            expected = "" if "#" in view else view
            assert f"name='view' value='{expected}'" in page
            assert "name='model_opencode' value='lab/test'" in page and "untrusted" not in page
        assert post("/sessions/preview", **{**form, "model_opencode": ""})[0] == 400
        assert post("/sessions/preview", **form, effort_opencode="high")[0] == 400
        assert post("/sessions/preview", **form, effort_codex="custom")[0] == 400


def test_spacing_uses_the_shared_scale():
    from townhall import server

    sheet = server._playground().split("<style>")[1].split("</style>")[0]
    tokens = dict(re.findall(r"--s(\d+):(\d+)px", sheet))
    assert {int(k): int(v) for k, v in tokens.items()} == {n: 4 * n for n in (1, 2, 3, 4, 6, 8, 12)}
    for css in (sheet, server._CSS):
        spaces = re.findall(r"(?:margin|padding|gap)(?:-[a-z]+)?\s*:\s*([^;}]+)", css)
        assert spaces
        for value in spaces:
            assert all(part in ("0", "auto") or part in {f"var(--s{k})" for k in tokens}
                       for part in value.split()), value


def test_provider_marks_resolve_and_guests_stay_neutral():
    from townhall import server

    page = server._playground()
    symbols = set(re.findall(r'<symbol id="([^"]+)"', page))
    assert {f"mark-{key}" for key in (*server.SPEAKERS, "other")} <= symbols
    static = set(re.findall(r'<use href="#([^"]+)"', page))
    assert all(f'id="{name}"' in page for name in static)
    # A guest may come from any provider, so it must not carry one of their logos.
    assert "#mark-claude" in server._mark("claude")
    assert all("#mark-other" in server._mark(name) for name in ("guest", "<b>", ""))
    assert not re.search(r"""(?:src|href)=["']https?://[^"']+\.(?:png|svg|ico|js|css)""", page)


def test_logo_is_shared_by_the_demo_the_local_pages_and_the_favicon():
    from townhall import server

    page = server._playground()
    logo = re.search(r'<symbol id="logo".*?<path d="([^"]+)"', page)[1]
    favicon = re.search(r"<link rel=\"icon\" href=\"data:image/svg\+xml,.*? d='([^']+)'", page)[1]
    assert favicon == logo
    local = server._layout("Inicio", "").decode()
    assert local.count('<symbol id="logo"') == 1
    assert all('href=' + quote + '#logo' in doc for quote, doc in (('"', page), ("'", local)))
    assert favicon in local.split("</head>")[0]


def test_how_it_works_covers_every_mode_and_view():
    from typing import get_args

    from townhall import server
    from townhall.models import SessionMode

    page = server._playground()
    how = page.split('<main id="how"')[1].split("</main>")[0]
    # A new mode or view needs an explanation, and a removed one must leave the page.
    assert set(re.findall(r'data-mode="([^"]+)"', how)) == {*get_args(SessionMode), "schedule"}
    views = set(re.findall(r"^const views = \{(.*)\};", page, re.M)[0].replace(" ", "").split(","))
    names = {view.split(":")[0] for view in views if re.match(r"(forum|studio|plaza)\b", view)}
    linked = set(re.findall(r'<a href="#([^"]+)">Open ', how))
    assert linked == names == {"forum", "studio", "plaza"}
    routes = names | {"how-it-works", "examples"}
    assert set(re.findall(r'<a [^>]*href="#([^"]+)"', page)) <= routes
    # A page link that matches an id would make the browser focus that element.
    assert not routes & set(re.findall(r'\bid="([^"]+)"', page))


def test_github_disabled_in_demo_and_outside_loopback(tmp_path, monkeypatch):
    monkeypatch.setattr(github, "repositories", lambda: pytest.fail("unexpected account lookup"))
    with serve(tmp_path, CallableAdapter(lambda _: "ok"), demo=True) as (_, _, post):
        assert post("/api/github/repositories")[0] == 403
    with serve(tmp_path, CallableAdapter(lambda _: "ok")) as (rt, _, post):
        rt.loopback_only = False
        assert post("/api/github/repositories")[0] == 403
        assert post("/sessions/preview", repository="owner/test")[0] == 400


def test_github_preview_rechecks_consent_revision_and_isolates_files(tmp_path, monkeypatch):
    api_calls, calls = [], []
    current = [SHA]

    def api(endpoint, *args, **kwargs):
        api_calls.append(endpoint)
        if endpoint.startswith("user/repos?"):
            return b'{"name":"owner/test","private":true,"branch":"release/v1"}'
        if endpoint == "repos/owner/test/commits/release%2Fv1":
            return current[0].encode()
        assert endpoint == f"repos/owner/test/zipball/{SHA}"
        return archive({"README.md": "approved", ".env": "ignore", "signing.key": "ignore"})

    def answer(request):
        root = Path(request.workspace)
        assert (root / "README.md").read_text() == "approved"
        assert not any((root / p).exists() for p in (".env", "signing.key", "link"))
        calls.append(root)
        return "ok"

    monkeypatch.setattr(github, "_api", api)
    monkeypatch.setattr("townhall.server.discover_adapters", lambda: {"codex": sys.executable, "claude-code": sys.executable})
    with serve(tmp_path, CallableAdapter(answer)) as (rt, base, post):
        with urllib.request.urlopen(base, timeout=5) as response:
            assert "Cargar mis repositorios" in response.read().decode()
        assert not api_calls
        assert post("/api/github/repositories", csrf="wrong")[0] == 403 and not api_calls
        assert "owner/test" in post("/api/github/repositories")[1]
        form = dict(topic="Review", seat_codex="on", seat_claude="on", repository="owner/test", follow_up="on")
        assert post("/sessions/preview", **form, workspace=".")[0] == 400
        assert post("/sessions/preview", **{**form, "repository": "other/repo"})[0] == 400
        code, page = post("/sessions/preview", **form)
        assert code == 200 and SHA in page and "privado" in page and "Hasta 7 llamadas" in page
        assert post("/sessions/start", **form, commit=SHA)[0] == 400
        current[0] = "b" * 40
        assert post("/sessions/start", **form, commit=SHA, share_repository="yes")[0] == 400
        assert not calls and not rt.store.list_sessions() and not any("zipball" in url for url in api_calls)
        current[0] = SHA
        assert post("/sessions/start", **form, commit=SHA, share_repository="yes")[0] == 200
        deadline = time.monotonic() + 15
        while rt.active_runs() and time.monotonic() < deadline:
            time.sleep(.03)
        record = rt.store.get(rt.store.list_sessions()[0]["id"])
        assert record.review_result()["review_complete"], record.error
        assert record.workspace == f"https://github.com/owner/test/tree/{SHA}"
        assert len(calls) == 5 and not calls[0].exists()
        assert sum("zipball" in url for url in api_calls) == 1


def test_closing_the_server_stops_running_models_and_saves_the_session(tmp_path):
    asked = threading.Event()

    class Slow:
        def run_turn(self, request):
            asked.set()
            assert request.cancel_event.wait(10)
            time.sleep(0.2)  # Killing a process tree takes a moment.
            raise RuntimeError("Cancelled")

    with serve(tmp_path, Slow()) as (runtime, _, _):
        sid = runtime.start_session(SessionConfig("Q", SEATS))
        assert asked.wait(5)
        runtime.stop()
        assert runtime.store.get(sid).status == "cancelled"


@pytest.mark.parametrize("seat", ["claude", "codex", "gemini", "guest"])
def test_the_demo_answers_a_late_comment_after_three_rounds(seat):
    # The follow-up to a three-round debate is round 4, one more than the script has.
    from townhall import DemoAdapter

    turn = TurnRequest("s", "debate", 4, Participant(seat, seat, "demo", "m"), "", "Q", comments=("Cost?",))
    assert "Cost?" in DemoAdapter().run_turn(turn).content
