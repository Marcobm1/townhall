"""Read-only one-shot CLI & OpenAI-compatible HTTP adapters (standard library only).

Every CLI adapter:
  - Strips host secrets (`BATON_*`, `TOWNHALL_*`, `GITHUB_TOKEN`, `GH_TOKEN`,
    `GITHUB_PAT`, `ANTHROPIC_API_KEY`, `OPENCODE_PERMISSION`) via `sanitize_env()`.
  - Invokes native binaries directly (never through `shell=True` or `.cmd` wrappers
    on Windows when a native `.exe` exists).
  - Enforces strict read-only permissions per CLI (`--permission-mode plan` +
    `--allowedTools Read,Glob,Grep` for Claude Code; `-s read-only` for Codex;
    deny-first `townhall-ro` agent rules for OpenCode; no `--dangerously-skip-permissions`
    for Gemini `agy`, paired with `disposable_worktree` for git repositories).
  - Honors `request.timeout_seconds` and returns errors cleanly in `TurnResult.error`
    instead of crashing the entire Town Hall.
"""

from __future__ import annotations

import codecs
import glob
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from .models import TurnRequest, TurnResult
from .prompts import MAX_COMBINED_PROMPT_CHARS

_NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_WRAPPER_EXTS = (".cmd", ".ps1", ".bat")

# Every CLI reads its prompt from standard input. As an argument, Windows would cap it at 32,767
# characters. About 55,000 tokens fit the models these CLIs offer and leave them room to read files.
CLI_PROMPT_CHARS = 200_000
# agy 1.6.6 cuts the end of a message at 192,000 bytes and still answers. Accents, Greek and
# Cyrillic take up to two bytes per character.
AGY_PROMPT_CHARS = 95_000
AGY_PROMPT_BYTES = 190_000

STRIPPED_ENV_PREFIXES = ("BATON_", "TOWNHALL_")
STRIPPED_ENV_VARS = frozenset({
    "ANTHROPIC_API_KEY",   # avoid API billing instead of Claude subscription login
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "GITHUB_PAT",
    "GH_CONFIG_DIR",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "OPENCODE_PERMISSION", # prevent overriding deny-first OpenCode rules
})


def sanitize_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a clean copy of the process environment with host secrets removed."""
    source = os.environ if base is None else base
    out: dict[str, str] = {}
    for k, v in source.items():
        ku = k.upper()
        if ku in STRIPPED_ENV_VARS or any(ku.startswith(p) for p in STRIPPED_ENV_PREFIXES):
            continue
        out[k] = v
    return out


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def _combined_prompt(request: TurnRequest) -> str:
    parts = [p.strip() for p in (request.system_prompt, request.user_prompt) if p and p.strip()]
    return "\n\n".join(parts)


def _normalize_command_prefix(binary: str | Sequence[str]) -> list[str]:
    if isinstance(binary, str):
        return [binary]
    return [str(part) for part in binary]


# ----------------------------------------------------------- binary discovery
def find_claude() -> str | None:
    explicit = os.environ.get("TOWNHALL_CLAUDE_BIN") or os.environ.get("BATON_CLAUDE_BIN")
    if explicit:
        return explicit
    found = shutil.which("claude")
    if found:
        return found
    pattern = str(
        Path.home()
        / ".vscode"
        / "extensions"
        / "anthropic.claude-code-*"
        / "resources"
        / "native-binary"
        / ("claude.exe" if os.name == "nt" else "claude")
    )
    matches = sorted(glob.glob(pattern))
    return matches[-1] if matches else None


def _resolve_codex_native(wrapper: str) -> str | None:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        arch, triple = "arm64", "aarch64-pc-windows-msvc"
    else:
        arch, triple = "x64", "x86_64-pc-windows-msvc"
    root = os.path.join(os.path.dirname(wrapper), "node_modules", "@openai")
    candidates = (
        os.path.join(root, f"codex-win32-{arch}", "vendor", triple, "bin", "codex.exe"),
        os.path.join(root, "codex", "node_modules", "@openai", f"codex-win32-{arch}",
                     "vendor", triple, "bin", "codex.exe"),
        os.path.join(root, "codex", "vendor", triple, "bin", "codex.exe"),
        os.path.join(root, f"codex-win32-{arch}", "vendor", triple, "codex", "codex.exe"),
        os.path.join(root, "codex", "bin", "codex.exe"),
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def find_codex() -> str | None:
    explicit = os.environ.get("TOWNHALL_CODEX_BIN") or os.environ.get("BATON_CODEX_BIN")
    if explicit:
        return explicit
    if os.name != "nt":
        return shutil.which("codex")
    native = shutil.which("codex.exe")
    if native:
        return native
    wrapper = shutil.which("codex")
    if wrapper and wrapper.lower().endswith(_WRAPPER_EXTS):
        return _resolve_codex_native(wrapper)
    return wrapper


def find_agy() -> str | None:
    explicit = os.environ.get("TOWNHALL_AGY_BIN") or os.environ.get("BATON_AGY_BIN")
    if explicit:
        return explicit
    if os.name != "nt":
        return shutil.which("agy")
    native = shutil.which("agy.exe")
    if native:
        return native
    found = shutil.which("agy")
    if found and found.lower().endswith(_WRAPPER_EXTS):
        candidate = Path(found).with_suffix(".exe")
        return str(candidate) if candidate.is_file() else None
    return found


def find_opencode() -> str | None:
    explicit = os.environ.get("TOWNHALL_OPENCODE_BIN") or os.environ.get("BATON_OPENCODE_BIN")
    if explicit:
        return explicit
    found = shutil.which("opencode")
    if found and found.lower().endswith(_WRAPPER_EXTS):
        exe = Path(found).parent / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
        return str(exe) if exe.is_file() else None
    return found


def discover_adapters() -> dict[str, str | None]:
    """Report detected local CLI binaries without invoking any model."""
    return {
        "claude-code": find_claude(),
        "codex": find_codex(),
        "gemini": find_agy(),
        "opencode": find_opencode(),
    }


# ----------------------------------------------------------- OpenCode RO rules
def opencode_readonly_config() -> dict:
    """Deny-first OpenCode 2.x agent configuration allowing read/glob/grep only."""

    def _rule(action: str, effect: str, resource: str = "*") -> dict:
        return {"action": action, "resource": resource, "effect": effect}

    rules = (
        [_rule("*", "deny")]
        + [_rule(a, "allow") for a in ("read", "glob", "grep")]
        + [_rule(a, "deny") for a in ("opencode_*", "skill", "subagent", "execute")]
    )
    return {
        "$schema": "https://opencode.ai/config.json",
        "agents": {
            "townhall-ro": {
                "mode": "primary",
                "description": "Read-only participant for Town Hall deliberations",
                "permissions": rules,
            }
        },
    }


# ----------------------------------------------------------- shared runner
def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Best-effort termination of a CLI subprocess and any children it spawned."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
                stdin=subprocess.DEVNULL,
                **_NO_WINDOW,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=3)
    except (OSError, subprocess.SubprocessError):
        pass


def _exec_cli(
    cmd: list[str],
    request: TurnRequest,
    *,
    stdin_text: str | None = None,
    extra_env: Mapping[str, str] | None = None,
    on_line: Callable[[str], None] | None = None,
    plain_text: bool = False,
) -> tuple[subprocess.CompletedProcess[str] | None, float, str]:
    env = sanitize_env()
    if extra_env:
        env.update(extra_env)

    # When no workspace is chosen, run inside a clean empty temp dir so CLIs
    # never accidentally inherit and read the host server's own repository.
    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    if request.workspace and os.path.isdir(request.workspace):
        cwd = request.workspace
    else:
        temp_dir = tempfile.TemporaryDirectory(prefix="townhall-empty-")
        cwd = temp_dir.name

    t0 = time.monotonic()
    cancel = request.cancel_event
    if cancel is not None and cancel.is_set():
        if temp_dir is not None:
            temp_dir.cleanup()
        return None, 0.0, "Cancelled"

    group = {} if os.name == "nt" else {"start_new_session": True}
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            **group,
            **_NO_WINDOW,
        )
    except OSError as exc:
        if temp_dir is not None:
            temp_dir.cleanup()
        return None, time.monotonic() - t0, str(exc)

    out_chunks: list[str] = []
    err_chunks: list[str] = []

    def _drain(stream, bucket: list[str]) -> None:
        if stream is None:
            return
        try:
            if stream is proc.stdout and request.on_text and on_line:
                for line in stream:
                    bucket.append(line)
                    on_line(strip_ansi(line))
            else:
                # read1 returns available bytes even if a CLI has not emitted a newline. Keep them as
                # they arrive: a helper process that outlives the CLI can hold the pipe open, and
                # waiting for its end would lose an answer that was already complete.
                live = stream is proc.stdout and request.on_text and plain_text
                decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                while data := stream.buffer.read1(4096):
                    text = decoder.decode(data)
                    bucket.append(text)
                    if live:
                        request.on_text(strip_ansi(text))
                bucket.append(decoder.decode(b"", final=True))
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()

    if stdin_text is not None and proc.stdin is not None:
        def _feed() -> None:
            try:
                # Bytes, because text mode would turn every line break into two characters on Windows.
                proc.stdin.buffer.write(stdin_text.encode("utf-8", errors="replace"))
                proc.stdin.buffer.flush()
            except (OSError, ValueError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

        threading.Thread(target=_feed, daemon=True).start()

    deadline = t0 + max(0.1, float(request.timeout_seconds))
    err_msg = ""
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                _kill_process_tree(proc)
                err_msg = "Cancelled"
                break
            now = time.monotonic()
            if now >= deadline:
                _kill_process_tree(proc)
                err_msg = f"Timed out after {int(request.timeout_seconds)}s"
                break
            time.sleep(min(0.1, max(0.01, deadline - now)))
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
    finally:
        if temp_dir is not None:
            try:
                temp_dir.cleanup()
            except OSError:
                pass

    dur = time.monotonic() - t0
    if err_msg:
        return None, dur, err_msg
    completed = subprocess.CompletedProcess(
        args=cmd,
        returncode=int(proc.returncode or 0),
        stdout="".join(out_chunks).replace("\r\n", "\n"),
        stderr="".join(err_chunks).replace("\r\n", "\n"),
    )
    return completed, dur, ""


def _error_result(request: TurnRequest, error: str, duration: float = 0.0) -> TurnResult:
    return TurnResult(
        participant_id=request.participant.id,
        participant_name=request.participant.name,
        model=request.participant.model,
        phase=request.phase,
        round_num=request.round_num,
        content="",
        duration_seconds=duration,
        error=error,
        created_at=time.time(),
    )


# ----------------------------------------------------------- Claude Code
class ClaudeCLIAdapter:
    """One-shot read-only Claude Code CLI adapter (`claude -p --permission-mode plan`)."""

    max_prompt_chars = CLI_PROMPT_CHARS

    def __init__(self, binary: str | Sequence[str] | None = None):
        self._binary = binary

    def _cmd_prefix(self) -> list[str] | None:
        if self._binary is not None:
            return _normalize_command_prefix(self._binary)
        found = find_claude()
        return [found] if found else None

    def run_turn(self, request: TurnRequest) -> TurnResult:
        prefix = self._cmd_prefix()
        if not prefix:
            return _error_result(request, "Claude Code CLI not found (set TOWNHALL_CLAUDE_BIN).")
        cmd = [
            *prefix,
            "-p",
            "--permission-mode", "plan",
            "--output-format", "stream-json" if request.on_text else "json",
            "--strict-mcp-config",
            "--setting-sources", "local",
            "--allowedTools", "Read,Glob,Grep",
        ]
        if request.participant.model:
            cmd.extend(["--model", request.participant.model])
        if request.participant.effort:
            cmd.extend(["--effort", request.participant.effort])

        if request.on_text:
            cmd.extend(["--verbose", "--include-partial-messages"])
        final = {}

        def handle_line(line: str) -> None:
            obj = _json_event(line)
            if obj.get("type") == "result":
                final.update(obj)
            event = obj.get("event")
            if obj.get("type") != "stream_event" or not isinstance(event, dict) or obj.get("parent_tool_use_id"):
                return
            delta = event.get("delta")
            if (event.get("type") == "content_block_delta" and isinstance(delta, dict)
                    and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str)):
                request.on_text(delta["text"])

        # Claude Code loads the user's private notes about a project as instructions. An answer
        # is shown to models from other providers, so those notes stay out of the debate.
        proc, dur, err = _exec_cli(cmd, request, stdin_text=_combined_prompt(request), on_line=handle_line,
                                   extra_env={"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"})
        if err or proc is None:
            return _error_result(request, err or "Claude CLI execution failed", dur)
        if proc.returncode != 0:
            detail = strip_ansi(proc.stderr or proc.stdout).strip()[-400:]
            return _error_result(request, f"Claude exited {proc.returncode}: {detail}", dur)

        raw = json.dumps(final) if request.on_text else strip_ansi(proc.stdout).strip()
        text, tok_in, tok_out = _parse_claude_output(raw)
        if not text:
            return _error_result(request, "Claude returned no final answer", dur)
        return TurnResult(
            participant_id=request.participant.id,
            participant_name=request.participant.name,
            model=request.participant.model,
            phase=request.phase,
            round_num=request.round_num,
            content=text,
            duration_seconds=dur,
            tokens_in=tok_in,
            tokens_out=tok_out,
            created_at=time.time(),
        )


def _token_count(usage: dict, *names: str) -> int | None:
    for name in names:
        if name in usage:
            value = usage[name]
            return value if type(value) is int and value >= 0 else None
    return None


def _json_event(line: str) -> dict:
    try:
        value = json.loads(line)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _parse_claude_output(raw: str) -> tuple[str, int | None, int | None]:
    try:
        data = json.loads(raw)
    except ValueError:
        return raw, None, None
    if isinstance(data, dict):
        result = "" if data.get("is_error") else str(data.get("result") or data.get("content") or "").strip()
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tok_in = _token_count(usage, "input_tokens")
        tok_out = _token_count(usage, "output_tokens")
        return result, tok_in, tok_out
    return raw, None, None


# ----------------------------------------------------------- Codex
class CodexCLIAdapter:
    """One-shot read-only Codex CLI adapter (`codex exec -s read-only -`)."""

    max_prompt_chars = CLI_PROMPT_CHARS

    def __init__(self, binary: str | Sequence[str] | None = None):
        self._binary = binary

    def _cmd_prefix(self) -> list[str] | None:
        if self._binary is not None:
            return _normalize_command_prefix(self._binary)
        found = find_codex()
        return [found] if found else None

    def run_turn(self, request: TurnRequest) -> TurnResult:
        prefix = self._cmd_prefix()
        if not prefix:
            return _error_result(request, "Codex CLI not found (set TOWNHALL_CODEX_BIN).")
        cmd = [*prefix, "exec", "-s", "read-only", "--color", "never"]
        if request.workspace and os.path.isdir(request.workspace):
            cmd.extend(["-C", request.workspace])
            if not os.path.exists(os.path.join(request.workspace, ".git")):
                cmd.append("--skip-git-repo-check")
        else:
            cmd.append("--skip-git-repo-check")
        if request.participant.model:
            cmd.extend(["-m", request.participant.model])
        if request.participant.effort:
            cmd.extend(["-c", f"model_reasoning_effort={json.dumps(request.participant.effort)}"])
        cmd.append("-")

        proc, dur, err = _exec_cli(cmd, request, stdin_text=_combined_prompt(request), plain_text=True)
        if err or proc is None:
            return _error_result(request, err or "Codex CLI execution failed", dur)
        if proc.returncode != 0:
            detail = strip_ansi(proc.stderr or proc.stdout).strip()[-400:]
            return _error_result(request, f"Codex exited {proc.returncode}: {detail}", dur)
        answer = strip_ansi(proc.stdout).strip()
        if not answer:
            return _error_result(request, "Codex returned no answer text", dur)

        return TurnResult(
            participant_id=request.participant.id,
            participant_name=request.participant.name,
            model=request.participant.model,
            phase=request.phase,
            round_num=request.round_num,
            content=answer,
            duration_seconds=dur,
            created_at=time.time(),
        )


# ----------------------------------------------------------- Gemini (agy)
class GeminiCLIAdapter:
    """One-shot Gemini Antigravity CLI adapter (`agy --output-format stream-json`).

    `agy` runs once and exits when its prompt arrives on standard input. `-p` would need the
    prompt as an argument.

    Never passes `--dangerously-skip-permissions`. Pair with `disposable_worktree`
    when inspecting git repositories so any accidental write is discarded.
    """

    requires_isolated_workspace = True
    max_prompt_chars = AGY_PROMPT_CHARS

    def __init__(self, binary: str | Sequence[str] | None = None):
        self._binary = binary

    def _cmd_prefix(self) -> list[str] | None:
        if self._binary is not None:
            return _normalize_command_prefix(self._binary)
        found = find_agy()
        return [found] if found else None

    def run_turn(self, request: TurnRequest) -> TurnResult:
        prefix = self._cmd_prefix()
        if not prefix:
            return _error_result(request, "Gemini Antigravity CLI (agy) not found (set TOWNHALL_AGY_BIN).")
        prompt = _combined_prompt(request)
        if len(prompt.encode("utf-8", errors="replace")) > AGY_PROMPT_BYTES:
            return _error_result(request, "The prompt is too long for Gemini (agy), which would cut its end.")
        cmd = [*prefix, "--output-format", "stream-json"]
        if request.participant.model:
            cmd.extend(["--model", request.participant.model])
        if request.participant.effort:
            cmd.extend(["--effort", request.participant.effort])

        def handle_line(line: str) -> None:
            event = _json_event(line)
            step = event.get("step_update")
            if (event.get("event") == "step_update" and isinstance(step, dict)
                    and step.get("step_type") == "agent_response" and isinstance(step.get("text_delta"), str)):
                request.on_text(step["text_delta"])
            if event.get("type") == "message" and event.get("role") == "assistant" and event.get("delta") is True:
                if isinstance(event.get("content"), str):
                    request.on_text(event["content"])

        proc, dur, err = _exec_cli(cmd, request, stdin_text=prompt, on_line=handle_line)
        if err or proc is None:
            return _error_result(request, err or "Gemini CLI execution failed", dur)
        if proc.returncode != 0:
            detail = strip_ansi(proc.stderr or proc.stdout).strip()[-400:]
            return _error_result(request, f"Gemini (agy) exited {proc.returncode}: {detail}", dur)

        raw = strip_ansi(proc.stdout).strip()
        text, tok_in, tok_out = _parse_agy_stream_json(raw)
        if not text or text == raw and (request.on_text or raw.startswith("{")):
            return _error_result(request, "Gemini returned no final answer", dur)
        return TurnResult(
            participant_id=request.participant.id,
            participant_name=request.participant.name,
            model=request.participant.model,
            phase=request.phase,
            round_num=request.round_num,
            content=text,
            duration_seconds=dur,
            tokens_in=tok_in,
            tokens_out=tok_out,
            created_at=time.time(),
        )


def _parse_agy_stream_json(output: str) -> tuple[str, int | None, int | None]:
    """Extract `result.response` and token usage from agy's NDJSON stream."""
    last_result: dict = {}
    for line in output.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("event") == "result" and isinstance(ev.get("result"), dict):
            last_result = ev["result"]
    if not last_result:
        return output, None, None
    response = "" if last_result.get("status") == "ERROR" else str(last_result.get("response") or "").strip()
    usage = last_result.get("usage") if isinstance(last_result.get("usage"), dict) else {}
    tok_in = _token_count(usage, "input_tokens", "prompt_tokens")
    tok_out = _token_count(usage, "output_tokens", "completion_tokens")
    return response, tok_in, tok_out


# ----------------------------------------------------------- OpenCode
def _opencode_text(line: str) -> dict | None:
    """The text part of one `--format json` event, or None for tools, steps and errors."""
    event = _json_event(line)
    part = event.get("part")
    is_text = event.get("type") == "text" and isinstance(part, dict) and part.get("type") == "text"
    return part if is_text and isinstance(part.get("text"), str) else None


class OpenCodeCLIAdapter:
    """One-shot read-only OpenCode CLI adapter using deny-first `townhall-ro` rules."""

    max_prompt_chars = CLI_PROMPT_CHARS

    def __init__(self, binary: str | Sequence[str] | None = None):
        self._binary = binary

    def _cmd_prefix(self) -> list[str] | None:
        if self._binary is not None:
            return _normalize_command_prefix(self._binary)
        found = find_opencode()
        return [found] if found else None

    def run_turn(self, request: TurnRequest) -> TurnResult:
        prefix = self._cmd_prefix()
        if not prefix:
            return _error_result(request, "OpenCode CLI not found (set TOWNHALL_OPENCODE_BIN).")
        cmd = [
            *prefix,
            "run",
            "--standalone",
            "--auto",
            "--agent", "townhall-ro",
            "-m", request.participant.model,
            "--archived",
            "--title", f"Town Hall {request.session_id}",
            "--format", "json",
        ]
        extra_env = {"OPENCODE_CONFIG_CONTENT": json.dumps(opencode_readonly_config())}

        def handle_line(line: str) -> None:
            if part := _opencode_text(line):
                request.on_text(part["text"])

        proc, dur, err = _exec_cli(cmd, request, stdin_text=_combined_prompt(request), extra_env=extra_env,
                                   on_line=handle_line)
        if err or proc is None:
            return _error_result(request, err or "OpenCode CLI execution failed", dur)
        if proc.returncode != 0:
            detail = strip_ansi(proc.stderr or proc.stdout).strip()[-400:]
            return _error_result(request, f"OpenCode exited {proc.returncode}: {detail}", dur)

        # Notes written between tool calls are earlier messages. The last one is the answer.
        parts = [part for line in strip_ansi(proc.stdout).splitlines() if (part := _opencode_text(line))]
        answer = "\n".join(p["text"] for p in parts if p.get("messageID") == parts[-1].get("messageID")).strip()
        if not answer:
            return _error_result(request, "OpenCode returned no answer text", dur)
        return TurnResult(
            participant_id=request.participant.id,
            participant_name=request.participant.name,
            model=request.participant.model,
            phase=request.phase,
            round_num=request.round_num,
            content=answer,
            duration_seconds=dur,
            created_at=time.time(),
        )


# ----------------------------------------------------------- OpenAI-compatible HTTP
def _read_completion_stream(response, request: TurnRequest, started: float) -> str:
    parts = []
    usage = {}
    finished = False
    for line in response:
        if request.cancel_event and request.cancel_event.is_set():
            raise OSError("Cancelled")
        if time.monotonic() - started > request.timeout_seconds:
            raise TimeoutError("Stream timed out")
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        event = _json_event(data.decode("utf-8", errors="replace"))
        if not event or "error" in event:
            raise OSError("Invalid stream event")
        if isinstance(event.get("usage"), dict):
            usage = event["usage"]
        for choice in event.get("choices") or []:
            if not isinstance(choice, dict) or choice.get("index", 0) != 0:
                continue
            delta = choice.get("delta")
            if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                parts.append(delta["content"])
                request.on_text(delta["content"])
            if choice.get("finish_reason") == "stop":
                finished = True
    if not finished:
        raise OSError("Incomplete completion stream")
    return json.dumps({"choices": [{"message": {"content": "".join(parts)}}], "usage": usage})


class OpenAIHTTPAdapter:
    """Standard-library adapter for OpenAI-compatible `/v1/chat/completions` servers.

    Ideal for local `llama-server`, Ollama, LM Studio, or any self-hosted endpoint.
    """

    prompt_only = True  # No local process or tool dispatch.

    def __init__(self, base_url: str, *, api_key: str = "", max_prompt_chars: int = MAX_COMBINED_PROMPT_CHARS):
        # Local servers often run with a small context window. Raise this if yours has more.
        self.max_prompt_chars = max_prompt_chars
        url = (base_url or "").strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        self.base_url = url
        self._api_key = (api_key or "").strip()

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"

    def run_turn(self, request: TurnRequest) -> TurnResult:
        """Call the server on a helper thread, so Stop and the time limit hold while it is silent."""
        started = time.monotonic()
        abandoned = threading.Event()
        results: list[TurnResult] = []

        def on_text(text: str) -> None:
            if not abandoned.is_set():
                request.on_text(text)

        def call() -> None:
            try:
                results.append(self._call(replace(request, on_text=on_text) if request.on_text else request))
            except Exception as exc:
                results.append(_error_result(request, str(exc) or exc.__class__.__name__))

        worker = threading.Thread(target=call, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.05)
            elapsed = time.monotonic() - started
            stopped = request.cancel_event is not None and request.cancel_event.is_set()
            if not results and (stopped or elapsed > request.timeout_seconds):
                abandoned.set()
                reason = "Cancelled" if stopped else f"Timed out after {int(request.timeout_seconds)}s"
                return _error_result(request, reason, elapsed)
        return results[0]

    def _call(self, request: TurnRequest) -> TurnResult:
        t0 = time.monotonic()
        payload = json.dumps({
            "model": request.participant.model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "stream": request.on_text is not None,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(self.endpoint, data=payload, headers=headers, method="POST")
        try:
            # `run_turn` enforces the limit. This longer one only ends a helper thread left behind.
            with urllib.request.urlopen(req, timeout=request.timeout_seconds + 5) as resp:
                if request.on_text and "text/event-stream" in resp.headers.get("Content-Type", ""):
                    raw = _read_completion_stream(resp, request, t0)
                else:
                    raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:240]
            except OSError:
                pass
            return _error_result(request, f"HTTP {exc.code}: {body}", time.monotonic() - t0)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return _error_result(request, f"HTTP error: {exc}", time.monotonic() - t0)

        dur = time.monotonic() - t0
        try:
            data = json.loads(raw)
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            content = str(msg.get("content") or "").strip()
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            tok_in = _token_count(usage, "prompt_tokens")
            tok_out = _token_count(usage, "completion_tokens")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            return _error_result(request, f"Malformed JSON response: {exc}", dur)

        return TurnResult(
            participant_id=request.participant.id,
            participant_name=request.participant.name,
            model=request.participant.model,
            phase=request.phase,
            round_num=request.round_num,
            content=content,
            duration_seconds=dur,
            tokens_in=tok_in,
            tokens_out=tok_out,
            created_at=time.time(),
        )


def build_default_adapters(
    *,
    local_base_url: str = "",
    local_api_key: str = "",
) -> dict[str, object]:
    """Build the standard provider->adapter registry for real Town Hall runs."""
    registry: dict[str, object] = {
        "claude-code": ClaudeCLIAdapter(),
        "codex": CodexCLIAdapter(),
        "gemini": GeminiCLIAdapter(),
        "opencode": OpenCodeCLIAdapter(),
    }
    if local_base_url:
        registry["local"] = OpenAIHTTPAdapter(local_base_url, api_key=local_api_key)
    return registry
