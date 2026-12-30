"""Standalone zero-dependency web UI & SSE server for Town Hall (`townhall serve`).

Security invariants:
  - Binds to `127.0.0.1` by default (never exposes the machine to LAN unless asked).
  - Escapes every user/model string with `html.escape(..., quote=True)`.
  - Protects every state-changing POST route with a per-server CSRF token.
  - Emits `X-Content-Type-Options: nosniff` and a strict CSP header.
  - When bound to loopback, rejects requests whose `Host` header is not a
    loopback name, so a malicious web page cannot use DNS rebinding to read
    the CSRF token and start runs with the owner's CLI logins.
"""

from __future__ import annotations

import html
import http.server
import json
import secrets
import subprocess
import threading
import time
import urllib.parse
import uuid
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from importlib.resources import files
from typing import Any

from . import github
from .adapter import DemoAdapter, ParticipantAdapter
from .cli_adapters import build_default_adapters, discover_adapters, strip_ansi
from .doctor import _probe
from .discussion import LiveDiscussion
from .engine import TownHallEngine
from .models import Participant, ScheduleSpec, SessionConfig, SessionEvent, SessionRecord
from .planning import MODEL_ID, SPEAKERS, detected, preview, select_participants
from .scheduler import TownHallScheduler, check_schedule
from .store import TownHallStore, render_markdown

DEFAULT_GUEST_POOL = [
    "opencode-go/deepseek-v4-pro",
    "opencode-go/qwen4-max",
    "opencode-go/kimi-k3.1-pro",
    "opencode-go/glm-5.3",
]


def _default_participants() -> list[Participant]:
    return [
        Participant(id="gemini", name="Gemini", provider="gemini", model="gemini-4-neon", role="core"),
        Participant(id="codex", name="Codex", provider="codex", model="gpt-5.6-astra", role="core"),
        Participant(id="claude", name="Claude", provider="claude-code", model="claude-opus", role="core"),
    ]


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


# Finished runs kept in memory so a browser that reconnects can still replay the ending.
KEEP_FINISHED_RUNS = 20
STOP_SECONDS = 5.0  # How long a closing server waits for its running CLIs to be stopped.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def is_loopback_host(host: str) -> bool:
    """Return True when `host` is a loopback bind address or host name."""
    return host.strip().strip("[]").lower() in LOOPBACK_HOSTS


def _host_header_name(value: str) -> str:
    """Extract the host name from a `Host` header (`name`, `name:port`, `[::1]:port`)."""
    value = value.strip().lower()
    if value.startswith("["):
        return value[1:].split("]", 1)[0]
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _bounded(value: str | None, default: float, low: float, high: float) -> float:
    """Read a form number and keep it within limits. NaN has no place between them."""
    number = float(value or default)
    if number != number:
        raise ValueError("not a number")
    return max(low, min(high, number))


def _time_limits(form: dict[str, str]) -> tuple[float, float]:
    """Seconds per answer and in total. An empty total means that every round runs."""
    try:
        answer, total = float(form.get("answer_minutes") or 10), float(form.get("total_minutes") or 0)
    except ValueError:
        raise ValueError("Escribe los minutos con números.") from None
    if not 1 <= answer <= 60:
        raise ValueError("El tiempo por respuesta debe estar entre 1 y 60 minutos.")
    if not (total == 0 or 1 <= total <= 600):
        raise ValueError("El límite total debe estar entre 1 y 600 minutos, o vacío.")
    return answer * 60, total * 60


def _fmt_time(ts: float) -> str:
    if not ts:
        return "—"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


@dataclass
class _ActiveRun:
    session_id: str
    topic: str
    mode: str
    cancel_event: threading.Event = field(default_factory=threading.Event)
    events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    discussion: LiveDiscussion | None = None
    cond: threading.Condition = field(default_factory=threading.Condition)

    def push(self, ev: SessionEvent) -> None:
        with self.cond:
            self.events.append(ev.to_dict())
            if ev.type in ("session_completed", "session_cancelled", "session_failed"):
                self.done = True
            self.cond.notify_all()

    def mark_done(self) -> None:
        with self.cond:
            self.done = True
            self.cond.notify_all()


class TownHallRuntime:
    """Shared application state for the standalone server (sessions, SSE, scheduler)."""

    def __init__(
        self,
        store: TownHallStore,
        *,
        adapter: ParticipantAdapter | dict[str, ParticipantAdapter] | None = None,
        demo: bool = False,
        poll_seconds: float = 60.0,
    ):
        self.store = store
        self.demo = demo
        self.adapter = adapter if adapter is not None else (
            DemoAdapter() if demo else build_default_adapters()
        )
        self.csrf_token = secrets.token_urlsafe(32)
        self.loopback_only = False
        self._lock = threading.Lock()
        self._active: dict[str, _ActiveRun] = {}
        self.scheduler = TownHallScheduler(self.store, self.adapter)
        self._poll_seconds = poll_seconds

    def start_background(self) -> None:
        self.scheduler.start_background(poll_seconds=self._poll_seconds)

    def stop(self) -> None:
        self.scheduler.stop()
        with self._lock:
            runs = [run for run in self._active.values() if not run.done]
        for run in runs:
            run.cancel_event.set()
        # Leaving at once would orphan a CLI that is still running and its session in the database.
        deadline = time.monotonic() + STOP_SECONDS
        for run in runs:
            with run.cond:
                run.cond.wait_for(lambda run=run: run.done, timeout=max(0.0, deadline - time.monotonic()))
            run.mark_done()

    def active_runs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"id": r.session_id, "topic": r.topic, "mode": r.mode, "done": r.done}
                for r in self._active.values()
                if not r.done
            ]

    def get_active(self, session_id: str) -> _ActiveRun | None:
        with self._lock:
            return self._active.get(session_id)

    def start_session(self, config: SessionConfig, *, interactive: bool = True, source: dict | None = None,
                      session_id: str = "") -> str:
        sid = session_id or uuid.uuid4().hex[:12]
        label = f"https://github.com/{source['name']}/tree/{source['commit']}" if source else config.workspace
        run = _ActiveRun(session_id=sid, topic=config.topic.strip(), mode=config.mode)
        # Seed a running stub in SQLite immediately so /sessions/{id} works right away.
        stub = SessionRecord(
            id=sid,
            topic=config.topic.strip(),
            mode=config.mode,
            status="running",
            workspace=label,
            language=config.language,
            participants=list(config.participants),
            started_at=time.time(),
        )
        self.store.save(stub)
        if interactive:
            run.discussion = LiveDiscussion(sid, run.push, self.store.save_comments)
        with self._lock:
            finished = [key for key, old in self._active.items() if old.done]
            for key in finished[:-KEEP_FINISHED_RUNS]:
                del self._active[key]
            self._active[sid] = run

        def _worker() -> None:
            # A terminal event makes browsers immediately reload the stored record.
            terminal: SessionEvent | None = None

            def progress(event: SessionEvent) -> None:
                nonlocal terminal
                if event.type in ("session_completed", "session_cancelled", "session_failed"):
                    terminal = event
                else:
                    run.push(event)

            try:
                engine = TownHallEngine(self.adapter, on_event=progress, checkpoints=self.store,
                                        discussion=run.discussion, publish_answers=True)
                context = github.checkout(source) if source else nullcontext(config.workspace)
                with context as workspace:
                    cfg = replace(config, workspace=workspace, require_isolated_workspace=True) if source else config
                    rec = engine.run(cfg, session_id=sid, cancel_event=run.cancel_event)
                    rec.workspace = label
                self.store.save(rec)
                if terminal is not None:
                    run.push(terminal)
            except Exception as exc:
                if run.discussion:
                    run.discussion.close()
                failed = self.store.get(sid) or stub
                failed.status = "failed"
                failed.error = str(exc) or exc.__class__.__name__
                failed.finished_at = time.time()
                self.store.save(failed)
                run.push(SessionEvent("session_failed", sid, time.time()))
            finally:
                run.mark_done()

        threading.Thread(target=_worker, name=f"townhall-{sid}", daemon=True).start()
        return sid

    def cancel_session(self, session_id: str) -> bool:
        run = self.get_active(session_id)
        if run is None or run.done:
            return False
        run.cancel_event.set()
        return True

    def trigger_schedule_now(self, schedule_id: str) -> str | None:
        spec = self.store.get_schedule(schedule_id)
        if spec is None:
            return None
        config = spec.to_session_config()
        sid = uuid.uuid4().hex[:12]
        # Mark it first, so the scheduler does not start the same review at the same moment.
        self.store.mark_schedule_run(spec.id, time.time(), sid)
        return self.start_session(config, interactive=False, session_id=sid)


# ----------------------------------------------------------- HTML views
def _playground() -> str:
    return files("townhall").joinpath("playground.html").read_text(encoding="utf-8")


def _sprite() -> str:
    """Reuse the playground's icons in server-rendered pages."""
    defs = _playground().split("<defs>")[1].split("</defs>")[0]
    return ("<svg width='0' height='0' aria-hidden='true' style='position:absolute'>"
            f"<defs>{defs}</defs></svg>")


def _mark(participant_id: str) -> str:
    # A guest can come from any provider, so it never borrows a provider logo.
    name = participant_id if participant_id in SPEAKERS else "other"
    return f"<svg class='mark' aria-hidden='true'><use href='#mark-{name}'/></svg>"


_LABELS = {
    "completed": "Completada", "running": "En curso", "cancelled": "Cancelada", "failed": "Fallida",
    "council": "Consejo", "open_floor": "Debate abierto", "independent": "Posiciones iniciales",
    "debate": "Contraste", "synthesis": "Síntesis",
}


def _label(value: str) -> str:
    return _esc(_LABELS.get(value, value))


_CSS = """
a { color:var(--accent); text-decoration:none }
a:hover { text-decoration:underline; text-underline-offset:4px }
.wrap { max-width:1104px; margin:auto; padding:0 var(--s6) var(--s12) }
header,.intro,.item,.start,.row,.brand { display:flex; align-items:center; gap:var(--s4); flex-wrap:wrap }
header,.intro,.item,.start { justify-content:space-between }
header { padding:var(--s4) 0 }
.brand { gap:var(--s2); font:var(--heading); color:var(--ink); letter-spacing:-.04em }
.brand svg { width:32px; height:32px; color:var(--accent) }
.pill { display:inline-block; padding:var(--s1) var(--s2); border-radius:var(--r-control);
  font:var(--meta); background:var(--soft); border:1px solid var(--line); color:var(--quiet); overflow-wrap:anywhere }
.pill.ok { color:var(--accent) }
.pill.warn { color:var(--amber) }
.pill.bad,button.danger { color:var(--bad) }
.grid { display:grid; grid-template-columns:minmax(0,1fr); gap:var(--s6) }
@media(min-width:860px) { .grid-2 { grid-template-columns:minmax(0,1.25fr) minmax(0,1fr) } }
.card { background:var(--paper); border:1px solid var(--line); border-radius:var(--r-dialog); padding:var(--s6) }
h1,h2,h3,p,pre { margin:0 }
p,pre,.row + .row { margin-top:var(--s3) }
h1 { font:var(--display); letter-spacing:-.025em }
h2 { font:var(--title); margin-bottom:var(--s4) }
h3 { font:var(--label); margin:var(--s4) 0 var(--s2) }
label { display:block; font:var(--label); margin:var(--s4) 0 var(--s2) }
input[type=text],input[type=number],textarea,select {
  width:100%; min-width:0; padding:var(--s2) var(--s3); border-radius:var(--r-control);
  border:1px solid var(--edge); background:var(--paper); color:var(--ink); font:var(--body)
}
textarea { min-height:96px; resize:vertical; display:block }
.row > * { flex:1; min-width:120px }
button,.btn { display:inline-flex; align-items:center; justify-content:center; gap:var(--s2); min-height:40px;
  padding:var(--s2) var(--s4); border-radius:var(--r-control); border:1px solid var(--line);
  background:var(--paper); color:var(--ink); font:var(--label) }
button:hover:not(:disabled),.btn:hover { background:var(--soft) }
button.primary { background:var(--action); color:var(--on-action); border-color:transparent }
button.primary:hover:not(:disabled) { background:var(--hover) }
.list { list-style:none; margin:0; padding:0; display:grid; gap:var(--s2) }
.item { align-items:flex-start; padding:var(--s3) var(--s4); border-radius:var(--r-control);
  background:var(--soft); border:1px solid var(--line) }
.muted { color:var(--quiet); font:var(--copy) }
.mono { font:14px/20px var(--mono) }
pre { white-space:pre-wrap; overflow-wrap:anywhere }
pre.turn { font:var(--body); margin:var(--s2) 0 0 }
details { border:1px solid var(--line); border-radius:var(--r-control); padding:var(--s3) var(--s4);
  background:var(--soft); margin:var(--s2) 0 }
summary { font:var(--label); cursor:pointer }
.speaker { display:flex; align-items:center; gap:var(--s3); list-style:none }
.speaker::-webkit-details-marker { display:none }
.speaker .mark { width:20px; height:20px }
.speaker .when { margin-left:auto; font:var(--meta) }
.speaker .icon { width:16px; height:16px; color:var(--quiet); transform:rotate(-90deg) }
details[open] > .speaker .icon { transform:none }
ul.clean { margin:var(--s1) 0 var(--s3) var(--s6); padding:0 }
.intro { margin:var(--s4) 0 var(--s6) }
.intro a { font:var(--label) }
.leadCard { padding:0; overflow:hidden }
.setup { display:grid; grid-template-columns:320px minmax(0,1fr) }
.setup > *,.card { min-width:0; overflow-wrap:anywhere }
.setup > * { padding:var(--s6) }
.models { background:var(--soft); border-right:1px solid var(--line) }
.setup h3 { margin:0 0 var(--s2); font:var(--title) }
.setup #topic { padding:var(--s3); min-height:112px }
.sources { margin-top:var(--s6) }
.sources h3 { font:var(--label) }
.sources details,.options { background:var(--paper) }
.sources input,.sources select,.sources .muted { margin-top:var(--s2) }
.sources button { width:100%; color:var(--accent) }
.sources summary:hover,.options summary:hover { color:var(--accent) }
.roster { display:grid; gap:var(--s2); margin-top:var(--s4) }
.person { padding:var(--s3); border-radius:var(--r-card); border:1px solid transparent; min-width:0 }
.person:has(:checked) { border-color:var(--line); background:var(--paper) }
.person:has(:enabled):hover { border-color:var(--edge) }
.person label { display:flex; align-items:center; gap:var(--s2); margin:0 }
.person label input { margin-left:auto }
.person:has(.toggle:disabled) label { cursor:default; color:var(--quiet) }
.person small { display:block; font:var(--meta); color:var(--quiet) }
.person input[type=text],.person button { width:100%; margin-top:var(--s2) }
.person input[type=text] { font:var(--copy) }
.person button { padding:var(--s2) var(--s3); font:var(--copy); justify-content:space-between; color:var(--ink) }
.person button span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.person .icon { width:16px; height:16px; color:var(--quiet) }
#configure { width:min(744px,calc(100% - var(--s6))); max-height:calc(100dvh - var(--s8));
  background:var(--paper); color:var(--ink); border:1px solid var(--line); border-radius:var(--r-dialog);
  padding:var(--s6); box-shadow:var(--shadow); margin:auto }
#configure::backdrop { background:var(--scrim); backdrop-filter:blur(4px) }
.pickerActions { display:flex; justify-content:flex-end; gap:var(--s3); margin-top:var(--s4) }
@media(max-width:680px) { #configure { padding:var(--s3) } }
.person:not(:has(:checked)) > :not(label) { display:none }
.options,.bookings { margin-top:var(--s4) }
.start { margin-top:var(--s6) }
.start label { display:flex; align-items:center; gap:var(--s3); margin:0; font-weight:400 }
.start button { margin-left:auto }
@media(max-width:800px) {
 .wrap { padding-inline:var(--s3) }
 .setup { grid-template-columns:minmax(0,1fr) }
 .setup > *,.card:not(.leadCard) { padding:var(--s4) }
 .models { border:0; border-bottom:1px solid var(--line) }
 .start button { width:100% }
 .intro { margin-block:var(--s2) var(--s4) }
 h1 { font:var(--heading) }
 .person input[type=text] { font:var(--body) }
}
@media(min-width:560px) and (max-width:800px) {
 .roster { grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start }
}
"""


def _layout(title: str, body: str, *, mode_badge: str = "") -> bytes:
    badge = f'<span class="pill">{_esc(mode_badge)}</span>' if mode_badge else ""
    page = _playground()
    tokens = page.split("/* Town Hall tokens */")[1].split("/* End tokens */")[0]
    icon = '<link rel="icon"' + page.split('<link rel="icon"')[1].split(">", 1)[0] + ">"
    doc = (
        "<!doctype html><html lang='es'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{_esc(title)} · Town Hall</title>{icon}<style>{tokens}{_CSS}</style></head><body>{_sprite()}"
        "<div class='wrap'><header>"
        "<a class='brand' href='/'><svg aria-hidden='true'><use href='#logo'/>"
        f"</svg>Town Hall</a>{badge}"
        f"</header>{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _status_class(status: str) -> str:
    return {"completed": "ok", "running": "warn", "cancelled": "bad", "failed": "bad"}.get(status, "")


_GITHUB_PICKER = """
<button type="button" id="loadRepos"><svg aria-hidden="true" class="icon" viewBox="0 0 24 24"><path d="M5 4v16h14V4zM5 16h14M9 4v7l3-2 3 2V4"/></svg>Cargar mis repositorios de GitHub</button>
<label for="repos" hidden>Repositorio de GitHub</label>
<select id="repos" name="repository" hidden aria-describedby="gitStatus"></select>
<p class="muted" id="gitStatus" role="status">Usa la sesión de GitHub CLI de este equipo. Solo lectura.</p>
<script>
document.addEventListener("DOMContentLoaded", () => {
  const button = document.getElementById("loadRepos"), select = document.getElementById("repos");
  const path = document.getElementById("workspace"), status = document.getElementById("gitStatus");
  select.onchange = () => {
    path.disabled = !!select.value;
    status.textContent = select.value ? "Se revisará la rama predeterminada. Confirma la revisión y los destinatarios antes de enviar." :
      "Pregunta sin repositorio o carpeta local.";
  };
  button.onclick = async () => {
    button.disabled = true;
    status.textContent = "Buscando en GitHub…";
    try {
      const csrf = button.form.elements.csrf.value;
      const response = await fetch("/api/github/repositories", {method:"POST", body:new URLSearchParams({csrf})});
      const result = await response.json();
      if (!response.ok) { status.textContent = result.error; return; }
      select.replaceChildren(new Option("Sin repositorio de GitHub", ""));
      for (const repo of result.repositories) {
        select.add(new Option(repo.name + " · " + repo.branch + (repo.private ? " · privado" : " · público"),repo.name));
      }
      select.hidden = false; path.disabled = false;
      button.textContent = "Actualizar lista";
      status.textContent = result.repositories.length ? "Selecciona un repositorio propio." : "No se encontraron repositorios propios.";
      select.focus();
    } catch { status.textContent = "Error al conectar con el servidor local."; }
    finally { button.disabled = false; }
  };
});
</script>
"""


_CATALOG_ARGS = {"codex": ["debug", "models"], "gemini": ["models"], "opencode": ["models"]}


def _catalog_models(key: str) -> list[str]:
    """Read model IDs on demand without passing credentials or returning CLI diagnostics."""
    binary = discover_adapters().get(SPEAKERS[key][1])
    if not binary or not detected(binary):
        raise ValueError(f"{SPEAKERS[key][0]} no detectado.")
    try:
        result = _probe([binary, *_CATALOG_ARGS[key]], timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode:
        return []
    if key == "codex":
        try:
            catalog = json.loads(result.stdout)
        except ValueError:
            return []
        rows = catalog.get("models") if isinstance(catalog, dict) else None
        if not isinstance(rows, list):
            return []
        return list(dict.fromkeys(row["slug"] for row in rows
                                  if isinstance(row, dict) and row.get("visibility") == "list"
                                  and isinstance(row.get("slug"), str) and MODEL_ID.fullmatch(row["slug"])))
    models = set()
    for line in strip_ansi(result.stdout).splitlines():
        if key == "gemini":
            name = line.partition("\t")[0].strip()
            if name.startswith("gemini-") and MODEL_ID.fullmatch(name):
                models.add(name)
            continue
        name = line.strip()
        provider, _, model = name.partition("/")
        if MODEL_ID.fullmatch(name) and ":" not in provider and model and not model.startswith("/"):
            models.add(name)
    return sorted(models)


def _speaker_controls(adapters: dict[str, str | None], demo: bool, local: bool) -> str:
    rows = [f"<div class='roster' data-local='{int(local)}'>"]
    tools = {"codex": "OpenAI · ChatGPT", "claude": "Claude Code", "gemini": "Google · agy",
             "opencode": "Proveedor / modelo"}
    selected = 0
    for key, (name, provider) in SPEAKERS.items():
        if demo and key == "opencode":
            continue
        available = not demo and detected(adapters.get(provider))
        checked = available and selected < 2 and key != "opencode"
        selected += int(checked)
        hint = "Simulado" if demo else (tools[key] if available else "No detectado")
        rows.append(
            f"<div class='person' data-id='{key}' data-name='{name}'><label>{_mark(key)}<span>"
            f"{name}<small>{hint}</small></span>"
            f"<input class='toggle' type='checkbox' name='seat_{key}' value='on' "
            f"{'checked' if checked or demo else ''} {'' if available else 'disabled'}></label>"
        )
        if available:
            placeholder = "proveedor/modelo" if key == "opencode" else "Modelo predeterminado"
            rows.append(
                f"<input type='text' name='model_{key}' aria-label='Modelo de {name}' "
                f"maxlength='200' spellcheck='false' autocomplete='off' placeholder='{placeholder}'>"
                f"<input type='hidden' name='effort_{key}'>"
                f"<button type='button' hidden aria-haspopup='dialog' aria-label='Configurar {name}'>"
                "<span></span><svg class='icon' aria-hidden='true'><use href='#down'/></svg></button>"
            )
        rows.append("</div>")
    rows.append("</div>")
    return "".join(rows)


def _picker_script() -> str:
    start = '<script id="modelPicker">'
    return start + _playground().split(start)[1].split("</script>")[0] + "</script>"


_ROSTER_SCRIPT = """
<dialog id="configure" aria-labelledby="configureTitle">
  <h2 id="configureTitle">Elegir modelos</h2>
  <div id="localPicker"></div>
  <p class="muted" id="modelStatus" role="status"></p>
  <div class="pickerActions">
    <button id="discard" type="button">Cancelar</button>
    <button id="apply" type="button" class="primary">Aplicar</button>
  </div>
</dialog>
<script>
const modal = document.getElementById("configure"), apply = document.getElementById("apply");
const roster = document.querySelector(".roster"), form = roster.closest("form");
const people = [...roster.querySelectorAll(".person")].filter(row=>row.querySelector("button"));
const catalogs = new Map();
async function requestCatalog(id) {
  const csrf = form.elements.csrf.value;
  const response = await fetch("/api/models/"+id,{method:"POST",body:new URLSearchParams({csrf})});
  if (!response.ok) throw Error();
  const {models} = await response.json();
  if(models.length) catalogs.set(id,models);
  return models;
}
function selection() {
  return people.map(row=>{
    const {id,name} = row.dataset;
    return {id,name,enabled:form.elements["seat_"+id].checked,model:form.elements["model_"+id].value.trim(),
            effort:form.elements["effort_"+id].value,catalog:catalogs.get(id)};
  });
}
function edit(id) {
  const seats = selection();
  function update() {
    const issue=selectionIssue(seats,true);
    apply.disabled=!!issue;
    document.getElementById("modelStatus").textContent=issue || "El acceso a cada modelo depende de tu cuenta.";
  }
  const show=modelPicker(document.getElementById("localPicker"),seats,update,
    roster.dataset.local==="1"?requestCatalog:null);
  update();
  apply.onclick=()=>{
    for(const seat of seats) {
      form.elements["seat_"+seat.id].checked=seat.enabled;
      form.elements["model_"+seat.id].value=seat.model;
      form.elements["effort_"+seat.id].value=seat.effort;
    }
    syncRoster();modal.close();
  };
  modal.showModal();
  show(id);
}
document.getElementById("discard").onclick=()=>modal.close();
for(const row of people) {
  const button=row.querySelector("button");
  row.querySelector("input[type=text]").hidden=true;
  button.hidden=false;
  button.onclick=()=>edit(row.dataset.id);
}
function syncRoster() {
  const seats=selection(), participants=seats.filter(s=>s.enabled).map(s=>s.id);
  for(const [i,row] of people.entries()) {
    const seat=seats[i], button=row.querySelector("button");
    const model=modelSubtitle(seat,true);
    const label=model + (seat.effort?" · "+effortTitle(seat.effort,true):"");
    button.querySelector("span").textContent=label;
    button.title=(seat.model||model)+(seat.effort?" · "+seat.effort:"");
    button.setAttribute("aria-label",seat.name+" · "+label);
  }
  const moderator=form.elements.moderator;
  for (const option of moderator.options) {
    option.disabled=!!option.value && !participants.includes(option.value);
  }
  if (!participants.includes(moderator.value)) moderator.value="";
  const issue=selectionIssue(seats,true);
  form.querySelector("button[type=submit]").disabled=!!issue;
  document.getElementById("rosterStatus").textContent=issue || "Pulsa un modelo para cambiarlo o ajustar el razonamiento.";
}
roster.addEventListener("change",syncRoster);
window.addEventListener("pageshow",syncRoster);
syncRoster();
</script>
"""


def _plan_session(form: dict[str, str]) -> tuple[SessionConfig, dict]:
    ids = [key for key in SPEAKERS if form.get(f"seat_{key}")]
    models = {key: form.get(f"model_{key}", "").strip() for key in ids}
    efforts = {key: form.get(f"effort_{key}", "") for key in ids}
    people = select_participants(ids, models, efforts)
    answer_seconds, total_seconds = _time_limits(form)
    cfg = SessionConfig(
        topic=form.get("topic", "").strip(), participants=people, mode=form.get("mode") or "council",
        workspace=form.get("workspace", "").strip(), require_isolated_workspace=True,
        debate_rounds=int(form.get("rounds") or 1), max_duration_seconds=total_seconds,
        turn_timeout_seconds=answer_seconds,
        moderator_id=form.get("moderator") or ids[0],
        allow_follow_up=form.get("follow_up") == "on",
    )
    plan = preview(cfg, discover_adapters(), source="form")
    if form.get("repository"):
        if cfg.workspace:
            raise ValueError("Elige una carpeta local o un repositorio de GitHub.")
        plan["workspace"] = github.resolve(form["repository"])
    return cfg, plan


def _render_preview(rt: TownHallRuntime, cfg: SessionConfig, plan: dict, view: str = "") -> bytes:
    ws, calls = plan["workspace"], plan["calls"]
    fields = {
        "view": view, "csrf": rt.csrf_token, "topic": cfg.topic, "mode": cfg.mode, "workspace": cfg.workspace,
        "rounds": str(cfg.debate_rounds), "answer_minutes": f"{cfg.turn_timeout_seconds / 60:g}",
        "total_minutes": f"{cfg.max_duration_seconds / 60:g}" if cfg.max_duration_seconds else "",
        "moderator": cfg.moderator_id, "commit": ws.get("commit", ""),
        "follow_up": "on" if cfg.allow_follow_up else "",
    }
    recipients = []
    for p in cfg.participants:
        fields[f"seat_{p.id}"] = "on"
        fields[f"model_{p.id}"] = p.model
        fields[f"effort_{p.id}"] = p.effort
        effort = f" · razonamiento {_esc(p.effort)}" if p.effort else ""
        role = " · moderador preferido" if p.id == cfg.moderator_id else ""
        recipients.append(f"<li>{_esc(p.name)} · {_esc(p.model or 'modelo predeterminado')}{effort}{role}</li>")
    hidden = "".join(f"<input type='hidden' name='{k}' value='{_esc(v)}'>" for k, v in fields.items())
    source = "Solo la pregunta."
    consent = ""
    if ws["source"] == "github":
        visibility = "privado" if ws["private"] else "público"
        source = (f"GitHub · <strong>{_esc(ws['name'])}</strong> ({visibility}) · {_esc(ws['branch'])} "
                  f"· <code>{_esc(ws['commit'])}</code>. Copia temporal sin historial ni cambios en GitHub.")
        consent = (f"<input type='hidden' name='repository' value='{_esc(ws['name'])}'>"
                   "<label><input required type='checkbox' name='share_repository' value='yes'> "
                   "Autorizo que los modelos seleccionados lean esta revisión y puedan enviar su código "
                   "a sus proveedores. He comprobado que puedo compartirlo y que no contiene secretos.</label><br>")
    if cfg.workspace:
        source = (f"Pregunta y copia de <code>{_esc(cfg.workspace)}</code> en "
                  f"<code>{_esc(ws['commit'])}</code> ({_esc(ws['working_tree'])}). "
                  "Se excluyen los cambios sin confirmar.")
    audience = (
        f"Se prevén {calls['expected']} llamadas. Si intervienes tarde, se reserva como máximo "
        "una respuesta adicional por participante que no haya recibido tu comentario."
        if cfg.allow_follow_up else
        "Los comentarios se incluyen en los turnos pendientes. Al final podrían llegar solo al moderador."
    )
    limit = (f"No empiezan rondas nuevas después de {cfg.max_duration_seconds / 60:g} min."
             if cfg.max_duration_seconds else "Sin límite total: se hacen todas las rondas.")
    body = f"""
    <section class='card'>
      <h1>Antes de llamar a los modelos</h1>
      <pre>{_esc(cfg.topic)}</pre><p>{source}</p>
      <ul>{''.join(recipients)}</ul>
      <p><strong>Hasta {calls['maximum']} llamadas</strong> · {calls['independent']} respuestas iniciales,
       {calls['debate']} críticas, {calls['open_floor']} turnos abiertos y una síntesis. Sin invitado.</p>
      <p>{audience} Los comentarios se envían a los participantes y se guardan en la transcripción.</p>
      <p>Cada respuesta puede tardar hasta {cfg.turn_timeout_seconds / 60:g} min. {limit}
       Si todas agotaran su tiempo, el debate duraría {plan["longest_seconds"] / 60:g} min.
       Puedes detenerlo cuando quieras. Se guardará la transcripción en SQLite. El precio y los tokens dependen del proveedor.
       Detectar una herramienta no verifica tu cuenta ni tu cuota.</p>
      <form method='post' action='/sessions/start'>{hidden}{consent}
        <button type='button' onclick='history.back()'>Editar</button>
        <button type='submit' class='primary'>Enviar e iniciar el debate</button>
      </form>
    </section>"""
    return _layout("Revisar sesión", body, mode_badge="en vivo")


def _render_home(rt: TownHallRuntime) -> bytes:
    csrf = _esc(rt.csrf_token)
    sessions = rt.store.list_sessions(limit=25)
    schedules = rt.store.list_schedules()
    adapters = {} if rt.demo else discover_adapters()

    sess_items = []
    for s in sessions:
        guest = f" · 4º: <code>{_esc(s['guest_model'])}</code>" if s["guest_model"] else ""
        sess_items.append(
            "<li class='item'><div>"
            f"<a href='/sessions/{_esc(s['id'])}'><strong>{_esc(s['topic'][:120])}</strong></a>"
            f"<div class='muted'>{_esc(_fmt_time(s['started_at']))} · {_label(s['mode'])}{guest}</div>"
            "</div>"
            f"<span class='pill {_status_class(s['status'])}'>{_label(s['status'])}</span></li>"
        )
    sessions_html = (
        f"<ul class='list'>{''.join(sess_items)}</ul>"
        if sess_items
        else "<p class='muted'>Aún no hay sesiones guardadas. Lanza la primera arriba.</p>"
    )

    sched_items = []
    for sc in schedules:
        last_link = (
            f" · última: <a href='/sessions/{_esc(sc.last_session_id)}'>{_esc(sc.last_session_id)}</a>"
            if sc.last_session_id
            else ""
        )
        hours = f" · horario {_esc(sc.allowed_hours)}" if sc.allowed_hours else ""
        limits = f"{sc.turn_timeout_seconds / 60:g} min por respuesta" + (
            f", {sc.max_duration_seconds / 60:g} min en total" if sc.max_duration_seconds else "")
        toggle_label = "Pausar" if sc.enabled else "Activar"
        sched_items.append(
            "<li class='item'><div>"
            f"<strong>{_esc(sc.name)}</strong> "
            f"<span class='pill {'ok' if sc.enabled else ''}'>{'activa' if sc.enabled else 'pausada'}</span>"
            f"<div class='muted'>{_esc(sc.topic[:100])} · cada {sc.interval_hours:g}h{hours} · {limits}{last_link}</div>"
            "</div><div class='row' style='flex:none;max-width:100%;gap:var(--s1)'>"
            f"<form method='post' action='/schedules/{_esc(sc.id)}/run'><input type='hidden' name='csrf' value='{csrf}'><button type='submit'>Ejecutar</button></form>"
            f"<form method='post' action='/schedules/{_esc(sc.id)}/toggle'><input type='hidden' name='csrf' value='{csrf}'><button type='submit'>{toggle_label}</button></form>"
            f"<form method='post' action='/schedules/{_esc(sc.id)}/delete'><input type='hidden' name='csrf' value='{csrf}'><button type='submit' class='danger'>Borrar</button></form>"
            "</div></li>"
        )
    schedules_html = (
        f"<ul class='list'>{''.join(sched_items)}</ul>"
        if sched_items
        else "<p class='muted'>Sin programaciones todavía (por ejemplo, una revisión semanal de proyectos).</p>"
    )

    body = f"""
<div class='intro'>
  <h1>Nuevo debate</h1>
  <a href='/playground'>Explorar la demo →</a>
</div>
  <section class='card leadCard'>
    <form method='post' action='{"/sessions" if rt.demo else "/sessions/preview"}'>
      <input type='hidden' name='csrf' value='{csrf}'>
      <div class='setup'>
      <aside class='models' aria-labelledby='modelsTitle'>
        <h3 id='modelsTitle'>Modelos</h3>
        <p class='muted' id='rosterStatus' role='status'>{"Tres voces de ejemplo." if rt.demo else "Elige dos o más participantes."}</p>
        {_speaker_controls(adapters, rt.demo, rt.loopback_only)}
      </aside>
      <div>
      <h3>{"Título de la demo" if rt.demo else "¿Qué quieres debatir?"}</h3>
      <label for='topic' hidden>Pregunta o tarea de revisión</label>
      <textarea id='topic' name='topic' required placeholder='¿Qué pruebas faltan antes de publicar esta versión?'>{_esc(DemoAdapter.SAMPLE_TOPIC) if rt.demo else ""}</textarea>
      {"<p class='muted'>La demo usa respuestas de ejemplo en inglés. Cambiar el título no cambia el debate.</p>" if rt.demo else ""}
      <div class='sources' {"hidden" if rt.demo else ""}>
        <h3>Repositorio <span class='muted'>· opcional</span></h3>
        {_GITHUB_PICKER if not rt.demo and rt.loopback_only else ""}
        <details class='localPath'><summary>Usar una carpeta local</summary>
         <input id='workspace' name='workspace' type='text' aria-label='Carpeta local' placeholder='/ruta/al/proyecto' {"disabled" if rt.demo else ""}>
        </details>
      </div>
      <label for='view'>Vista del debate</label>
      <select id='view' name='view'>
        <option value='forum'>Foro · Conversación</option>
        <option value='studio'>Estudio · Respuestas en paralelo</option>
        <option value='plaza'>Plaza · Escenario</option>
      </select>
      <input type='hidden' name='room' value='yes'>
      <details class='options'><summary>Modo, rondas, tiempo y moderador</summary>
      <div class='row'>
        <div>
          <label for='mode'>Modo</label>
          <select id='mode' name='mode'>
            <option value='council'>Consejo</option>
            <option value='open_floor'>Debate por turnos</option>
          </select>
        </div>
        <div>
          <label for='rounds'>Rondas de debate</label>
          <input id='rounds' name='rounds' type='number' min='0' max='3' value='1'>
        </div>
        <div>
          <label for='answer_minutes'>Minutos por respuesta</label>
          <input id='answer_minutes' name='answer_minutes' type='number' min='1' max='60' value='10'>
        </div>
        <div>
          <label for='total_minutes'>Límite total (min.)</label>
          <input id='total_minutes' name='total_minutes' type='number' min='1' max='600' placeholder='Sin límite'>
        </div>
        <div>
          <label for='moderator'>Moderador</label>
          <select id='moderator' name='moderator'>
            {"" if rt.demo else "<option value=''>Primer participante</option>"}
            <option value='claude'>Claude</option>
            <option value='gemini'>Gemini</option>
            <option value='codex'>Codex</option>
            {"" if rt.demo else "<option value='opencode'>OpenCode</option>"}
          </select>
        </div>
      </div>
      </details>
      <div class='start'>
        <label><input class='toggle' type='checkbox' name='follow_up' checked> Permitir una respuesta extra por
        participante si intervengo al final</label>
        <button type='submit' class='primary'>{"Entrar en la sala" if rt.demo else "Revisar antes de enviar"} →</button>
      </div>
      </div>
      </div>
    </form>
  </section>
  {"" if rt.demo else _picker_script() + _ROSTER_SCRIPT}

  <details class='card bookings'>
    <summary>Programar revisión periódica</summary>
    <form method='post' action='/schedules'>
      <input type='hidden' name='csrf' value='{csrf}'>
      <label for='s-name'>Nombre</label>
      <input id='s-name' name='name' type='text' required placeholder='Revisión semanal de Huo'>
      <label for='s-topic'>Pregunta / objetivo</label>
      <input id='s-topic' name='topic' type='text' required placeholder='Revisa STATUS.md, tests y qué falta'>
      <label for='s-ws'>Carpeta / repo (opcional)</label>
      <input id='s-ws' name='workspace' type='text' placeholder='/ruta/al/proyecto'>
      <div class='row'>
        <div>
          <label for='s-hours'>Cada (horas)</label>
          <input id='s-hours' name='interval_hours' type='number' min='1' step='1' value='168'>
        </div>
        <div>
          <label for='s-window'>Franja horaria</label>
          <input id='s-window' name='allowed_hours' type='text' placeholder='09:00-21:00'>
        </div>
        <div>
          <label for='s-max'>Límite total (min.)</label>
          <input id='s-max' name='total_minutes' type='number' min='1' max='600' placeholder='Sin límite'>
        </div>
      </div>
      <div style='margin-top:var(--s4);text-align:right'>
        <button type='submit'>Guardar programación</button>
      </div>
    </form>
  </details>

<section class='card' style='margin-top:var(--s6)'>
  <h2>Historial de sesiones</h2>
  {sessions_html}
</section>

<section class='card' style='margin-top:var(--s6)'>
  <h2>Programaciones recurrentes</h2>
  {schedules_html}
</section>
"""
    return _layout("Inicio", body, mode_badge="demo" if rt.demo else "en vivo")


def _render_room(rt: TownHallRuntime, rec: SessionRecord) -> bytes:
    page = _playground()
    active = rt.get_active(rec.id)
    data = {"id": rec.id, "question": rec.topic, "demo": rt.demo, "csrf": rt.csrf_token,
            "repository": rec.workspace if rec.workspace.startswith("https://github.com/") else "",
            "participants": [p.to_dict() for p in rec.participants],
            "interactive": bool(active and active.discussion)}
    # Keep participant text out of executable markup and the public file offline.
    page = page.replace("form-action 'none'", "form-action 'self'; connect-src 'self'")
    encoded = json.dumps(data).replace("<", "\\u003c")
    return page.replace('id="roomData" type="application/json">null',
                        'id="roomData" type="application/json">' + encoded).encode("utf-8")


def _render_session(rt: TownHallRuntime, rec: SessionRecord) -> bytes:
    if rec.status == "running" and rt.get_active(rec.id):
        return _render_room(rt, rec)
    parts = ", ".join(f"{_esc(p.name)} (<code>{_esc(p.model)}</code>)" for p in rec.participants)

    result = rec.review_result()
    missing = result["missing_participant_ids"]
    total = len(rec.participants)
    coverage = f"Participantes con respuesta: {total - len(missing)}/{total}"
    if result["critique_attempts"]:
        coverage += f" · Críticas: {result['critique_replies']}/{result['critique_attempts']}"
    concl_html = ""
    if not result["review_complete"] and rec.status != "running":
        notes = []
        if rec.status == "failed" and rec.error:
            notes.append(rec.error)
        if missing:
            notes.append("Sin respuesta: " + ", ".join(missing))
        if result["failed_turns"]:
            notes.append("Turnos fallidos: " + ", ".join(
                f"{t['participant_id']} ({_LABELS.get(t['phase'], t['phase'])} · ronda {t['round']})"
                for t in result["failed_turns"]
            ))
        if rec.synthesis_failed:
            notes.append("Falló la síntesis del moderador.")
        concl_html = (
            "<section class='card'><h2>Revisión incompleta</h2>"
            + "".join(f"<p>{_esc(note)}</p>" for note in notes)
            + "<p>Consulta las respuestas individuales en la conversación.</p></section>"
        )
    elif rec.conclusion:
        c = rec.conclusion
        ag = "".join(f"<li>{_esc(x)}</li>" for x in c.agreements)
        dis = "".join(f"<li>{_esc(x)}</li>" for x in c.disagreements)
        act = "".join(f"<li>{_esc(x)}</li>" for x in c.action_items)
        concl_html = (
            "<section class='card' style='margin-bottom:var(--s4)'>"
            "<h2>Conclusión</h2>"
            f"<p>{_esc(c.conclusion)}</p>"
            "<h3>Resumen ejecutivo</h3>"
            f"<p class='muted'>{_esc(c.summary)}</p>"
            + (f"<h3>Acuerdos</h3><ul class='clean'>{ag}</ul>" if ag else "")
            + (f"<h3>Discrepancias abiertas</h3><ul class='clean'>{dis}</ul>" if dis else "")
            + (f"<h3>Plan de acción priorizado</h3><ol class='clean'>{act}</ol>" if act else "")
            + f"<p class='muted'>Moderador: {_esc(c.moderator_name)}</p></section>"
        )

    guest_html = ""
    if rec.guest_selection:
        g = rec.guest_selection
        votes_li = "".join(
            f"<li><strong>{_esc(v.voter_name)}:</strong> <code>{_esc(v.primary or 'inválido')}</code>"
            + (f" (2ª: <code>{_esc(v.secondary)}</code>)" if v.secondary else "")
            + (f" — {_esc(v.reason)}" if v.reason else "")
            + "</li>"
            for v in g.votes
        )
        guest_html = (
            "<section class='card' style='margin-bottom:var(--s4)'>"
            f"<h2>Elección del 4º modelo invitado · <code>{_esc(g.chosen_model)}</code> "
            f"<span class='pill'>{_esc(g.method)}</span></h2>"
            f"<ul class='clean'>{votes_li}</ul></section>"
        )

    turns_html = [
        f"<details open><summary>Tu intervención · {_esc(', '.join(item['sent_to']) or 'sin enviar')}</summary>"
        f"<pre class='turn'>{_esc(item['text'])}</pre></details>" for item in rec.comments
    ]
    for t in rec.turns:
        if t.phase == "vote_guest" or (t.phase == "synthesis" and result["review_complete"]):
            continue
        body_txt = t.content if t.ok else f"Error: {t.error or 'Respuesta vacía o inválida'}"
        turns_html.append(
            "<details open>"
            f"<summary class='speaker'>{_mark(t.participant_id)}<span>{_esc(t.participant_name)} "
            f"<span class='muted'>{_esc(t.model)}</span></span>"
            f"<span class='muted when'>{_label(t.phase)} · ronda {t.round_num}</span>"
            "<svg class='icon' aria-hidden='true'><use href='#down'/></svg></summary>"
            f"<pre class='turn'>{_esc(body_txt)}</pre></details>"
        )
    transcript_section = (
        "<section class='card'><h2>Conversación completa</h2>"
        + ("".join(turns_html) if turns_html else "<p class='muted'>Sin turnos registrados todavía.</p>")
        + "</section>"
    )

    budget_pill = " <span class='pill warn'>límite de tiempo</span>" if rec.budget_reached else ""
    body = f"""
<div style='display:flex;justify-content:space-between;align-items:center;gap:var(--s3);flex-wrap:wrap;margin-bottom:var(--s4)'>
  <div>
    <a href='/' class='muted'>← Volver</a>
    <h1>{_esc(rec.topic)}</h1>
    <div class='muted'>
      <span class='pill {_status_class(rec.status)}'>{_label(rec.status)}</span>{budget_pill}
      · {_label(rec.mode)} · {_esc(_fmt_time(rec.started_at))} · {parts}
      <div>{coverage}</div>
      {f"<div>Repositorio · {_esc(rec.workspace)}</div>" if rec.workspace else ""}
    </div>
  </div>
  <div class='row' style='flex:none;max-width:100%'>
    <a class='btn' href='/sessions/{_esc(rec.id)}.md'>Markdown</a>
    <a class='btn' href='/api/sessions/{_esc(rec.id)}'>JSON</a>
  </div>
</div>
{concl_html}{guest_html}{transcript_section}
"""
    return _layout(rec.topic[:48], body, mode_badge="demo" if rt.demo else "en vivo")


def make_handler(runtime: TownHallRuntime) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            pass

        def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, data: Any) -> None:
            self._send_bytes(
                status,
                json.dumps(data, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
            )

        def _redirect(self, location: str) -> None:
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

        def _read_form(self) -> dict[str, str]:
            length = min(int(self.headers.get("Content-Length", "0") or 0), 256_000)
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            parsed = urllib.parse.parse_qs(raw, keep_blank_values=True)
            return {k: (v[0] if v else "") for k, v in parsed.items()}

        def _host_allowed(self) -> bool:
            if not runtime.loopback_only:
                return True
            return _host_header_name(self.headers.get("Host", "")) in LOOPBACK_HOSTS

        def _check_csrf(self, form: dict[str, str]) -> bool:
            token = form.get("csrf") or self.headers.get("X-TownHall-CSRF", "")
            return secrets.compare_digest(token, runtime.csrf_token)

        def do_GET(self) -> None:
            if not self._host_allowed():
                self._send_json(421, {"error": "unexpected Host header"})
                return
            path = urllib.parse.urlsplit(self.path).path
            if path == "/healthz":
                self._send_json(200, {"ok": True, "demo": runtime.demo, "active": len(runtime.active_runs())})
                return
            if path == "/":
                self._send_bytes(200, _render_home(runtime), "text/html; charset=utf-8")
                return
            if path == "/playground":
                page = files("townhall").joinpath("playground.html").read_bytes()
                self._send_bytes(200, page, "text/html; charset=utf-8")
                return
            if path == "/api/sessions":
                self._send_json(200, {"sessions": runtime.store.list_sessions(limit=50)})
                return
            if path == "/api/schedules":
                self._send_json(200, {"schedules": [s.to_dict() for s in runtime.store.list_schedules()]})
                return
            if path.startswith("/api/sessions/") and path.endswith("/events"):
                sid = path[len("/api/sessions/"):-len("/events")].strip("/")
                self._stream_events(sid)
                return
            if path.startswith("/api/sessions/"):
                sid = path[len("/api/sessions/"):].strip("/")
                rec = runtime.store.get(sid)
                if rec is None:
                    self._send_json(404, {"error": "session not found"})
                else:
                    self._send_json(200, {**rec.to_dict(), "review_complete": rec.review_result()["review_complete"]})
                return
            if path.startswith("/sessions/") and path.endswith(".md"):
                sid = path[len("/sessions/"):-3].strip("/")
                rec = runtime.store.get(sid)
                if rec is None:
                    self._send_bytes(404, b"Not found", "text/plain; charset=utf-8")
                else:
                    self._send_bytes(200, render_markdown(rec).encode("utf-8"), "text/markdown; charset=utf-8")
                return
            if path.startswith("/sessions/"):
                sid = path[len("/sessions/"):].strip("/")
                rec = runtime.store.get(sid)
                if rec is None:
                    self._send_bytes(404, _layout("No encontrada", "<p>Sesión no encontrada.</p>"), "text/html; charset=utf-8")
                else:
                    self._send_bytes(200, _render_session(runtime, rec), "text/html; charset=utf-8")
                return
            self._send_bytes(404, _layout("404", "<p>Ruta no encontrada.</p>"), "text/html; charset=utf-8")

        def _stream_events(self, sid: str) -> None:
            run = runtime.get_active(sid)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if run is None:
                rec = runtime.store.get(sid)
                ev = {
                    "type": f"session_{rec.status}" if rec else "session_failed",
                    "session_id": sid,
                    "payload": {},
                }
                self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode("utf-8"))
                self.wfile.flush()
                return
            try:
                idx = max(0, min(len(run.events), int(self.headers.get("Last-Event-ID", "0"))))
            except ValueError:
                idx = 0
            while True:
                with run.cond:
                    if idx >= len(run.events) and not run.done:
                        run.cond.wait(timeout=12.0)
                    batch = run.events[idx:]
                    done = run.done
                try:
                    for ev in batch:
                        idx += 1
                        self.wfile.write(f"id: {idx}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8"))
                    if not batch and not done:
                        self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                except OSError:
                    return
                if done and idx >= len(run.events):
                    return

        def do_POST(self) -> None:
            if not self._host_allowed():
                self._send_json(421, {"error": "unexpected Host header"})
                return
            path = urllib.parse.urlsplit(self.path).path
            form = self._read_form()
            if not self._check_csrf(form):
                self._send_json(403, {"error": "invalid csrf token"})
                return

            if path.startswith("/api/sessions/") and path.endswith("/comments"):
                sid = path[len("/api/sessions/"):-len("/comments")]
                active = runtime.get_active(sid)
                if not active or not active.discussion or active.done or active.cancel_event.is_set():
                    self._send_json(409, {"error": "Discussion closed"})
                    return
                try:
                    number = active.discussion.submit(form.get("text", ""))
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                except RuntimeError:
                    self._send_json(409, {"error": "Discussion closed"})
                else:
                    self._send_json(201, {"id": number})
                return

            if path.startswith("/api/models/"):
                key = path.removeprefix("/api/models/")
                if key not in _CATALOG_ARGS:
                    self._send_json(404, {"error": "Catálogo no disponible."})
                    return
                if runtime.demo or not runtime.loopback_only:
                    self._send_json(403, {"error": "El catálogo requiere el servidor local en modo real."})
                    return
                try:
                    self._send_json(200, {"models": _catalog_models(key)})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if path == "/api/github/repositories":
                if runtime.demo or not runtime.loopback_only:
                    self._send_json(403, {"error": "GitHub requiere el servidor local en modo real."})
                    return
                try:
                    self._send_json(200, {"repositories": github.repositories()})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            view = form.get("view", "")
            if view not in ("forum", "studio", "plaza"):
                view = ""
            fragment = f"#{view}" if view else ""
            if not runtime.demo and path in ("/sessions/preview", "/sessions/start"):
                try:
                    if form.get("repository") and not runtime.loopback_only:
                        raise ValueError("GitHub solo está disponible en local.")
                    if path == "/sessions/start" and form.get("repository") and form.get("share_repository") != "yes":
                        raise ValueError("Confirma el envío del repositorio a los participantes.")
                    cfg, plan = _plan_session(form)
                    if not plan["ready"]:
                        raise ValueError(" ".join(plan["issues"]))
                    if path == "/sessions/preview":
                        self._send_bytes(200, _render_preview(runtime, cfg, plan, view), "text/html; charset=utf-8")
                        return
                    if form.get("commit") != plan["workspace"].get("commit", ""):
                        raise ValueError("El repositorio ha cambiado. Revisa la sesión otra vez.")
                except ValueError as exc:
                    body = f"<section class='card'><p>{_esc(exc)}</p><button onclick='history.back()'>Editar</button></section>"
                    self._send_bytes(400, _layout("Revisar sesión", body), "text/html; charset=utf-8")
                    return
                source = plan["workspace"] if form.get("repository") else None
                self._redirect(f"/sessions/{runtime.start_session(cfg, source=source)}{fragment}")
                return

            if path == "/sessions":
                topic = (form.get("topic") or "").strip()
                if not topic:
                    self._send_json(400, {"error": "topic is required"})
                    return
                mode = form.get("mode") if form.get("mode") in ("council", "open_floor") else "council"
                try:
                    rounds = max(0, min(3, int(form.get("rounds") or 1)))
                    answer_seconds, total_seconds = _time_limits(form)
                except ValueError:
                    self._send_json(400, {"error": "rounds and minutes must be numbers within their limits"})
                    return
                moderator = (form.get("moderator") or "claude").strip()
                workspace = (form.get("workspace") or "").strip()
                interactive_demo = runtime.demo and form.get("room") == "yes"
                cfg = SessionConfig(
                    topic=topic,
                    participants=_default_participants(),
                    mode=mode,
                    workspace=workspace,
                    guest_pool=[] if interactive_demo else list(DEFAULT_GUEST_POOL),
                    allow_follow_up=interactive_demo and form.get("follow_up") == "on",
                    debate_rounds=rounds,
                    max_duration_seconds=total_seconds,
                    turn_timeout_seconds=answer_seconds,
                    moderator_id=moderator,
                    isolate_workspace=not runtime.demo,
                )
                sid = runtime.start_session(cfg, interactive=interactive_demo)
                self._redirect(f"/sessions/{sid}{fragment}")
                return

            if path.startswith("/sessions/") and path.endswith("/cancel"):
                sid = path[len("/sessions/"):-len("/cancel")].strip("/")
                runtime.cancel_session(sid)
                self._redirect(f"/sessions/{sid}")
                return

            if path == "/schedules":
                name = (form.get("name") or "").strip()
                topic = (form.get("topic") or "").strip()
                if not name or not topic:
                    self._send_json(400, {"error": "name and topic are required"})
                    return
                try:
                    interval_hours = _bounded(form.get("interval_hours"), 168.0, 1.0, 87600.0)
                    answer_seconds, total_seconds = _time_limits(form)
                except ValueError:
                    self._send_json(400, {"error": "hours and minutes must be numbers within their limits"})
                    return
                spec = ScheduleSpec(
                    id=uuid.uuid4().hex[:10],
                    name=name,
                    topic=topic,
                    participants=_default_participants(),
                    workspace=(form.get("workspace") or "").strip(),
                    guest_pool=list(DEFAULT_GUEST_POOL),
                    max_duration_seconds=total_seconds,
                    turn_timeout_seconds=answer_seconds,
                    moderator_id="claude",
                    interval_hours=interval_hours,
                    allowed_hours=(form.get("allowed_hours") or "").strip(),
                )
                try:
                    check_schedule(spec)
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                runtime.store.save_schedule(spec)
                self._redirect("/")
                return

            if path.startswith("/schedules/") and path.endswith("/toggle"):
                sid = path[len("/schedules/"):-len("/toggle")].strip("/")
                spec = runtime.store.get_schedule(sid)
                if spec is not None:
                    runtime.store.set_schedule_enabled(sid, not spec.enabled)
                self._redirect("/")
                return

            if path.startswith("/schedules/") and path.endswith("/delete"):
                sid = path[len("/schedules/"):-len("/delete")].strip("/")
                runtime.store.delete_schedule(sid)
                self._redirect("/")
                return

            if path.startswith("/schedules/") and path.endswith("/run"):
                sid = path[len("/schedules/"):-len("/run")].strip("/")
                try:
                    session_id = runtime.trigger_schedule_now(sid)
                except ValueError as exc:
                    self._send_json(400, {"error": f"this schedule cannot run: {exc}"})
                    return
                self._redirect(f"/sessions/{session_id}" if session_id else "/")
                return

            self._send_json(404, {"error": "not found"})

    return Handler


def create_server(
    store: TownHallStore,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    adapter: ParticipantAdapter | dict[str, ParticipantAdapter] | None = None,
    demo: bool = False,
    poll_seconds: float = 60.0,
) -> tuple[http.server.ThreadingHTTPServer, TownHallRuntime]:
    runtime = TownHallRuntime(store, adapter=adapter, demo=demo, poll_seconds=poll_seconds)
    runtime.loopback_only = is_loopback_host(host)
    server = http.server.ThreadingHTTPServer((host, port), make_handler(runtime))
    return server, runtime
