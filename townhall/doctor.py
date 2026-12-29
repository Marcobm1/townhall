"""Local diagnostics that require neither a provider session nor a database."""

import os
import subprocess
from pathlib import Path

from .cli_adapters import discover_adapters, strip_ansi


def _probe(command: list[str], *, timeout: int = 5) -> subprocess.CompletedProcess[str]:
    # CLI probes need process startup settings, not provider credentials.
    keys = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP",
            "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    return subprocess.run(
        command, env={**env, "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
        capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


def _version(binary: str) -> str:
    try:
        result = _probe([binary, "--version"])
    except (OSError, subprocess.TimeoutExpired):
        return "version unavailable"
    output = strip_ansi(result.stdout.strip() or result.stderr.strip()).strip()
    return output.splitlines()[0] if result.returncode == 0 and output else "version unavailable"


def _git_status(workspace: Path) -> str:
    if not workspace.is_dir():
        return "workspace is not a directory"
    try:
        result = _probe(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                         "-C", str(workspace), "status", "--porcelain=v1", "--untracked-files=normal"])
    except FileNotFoundError:
        return "git not found"
    except (OSError, subprocess.TimeoutExpired):
        return "status unavailable"
    if result.returncode:
        return "not a git repository" if "not a git repository" in result.stderr else "status unavailable"
    return "dirty" if result.stdout else "clean"


def print_diagnostics(workspace: Path) -> None:
    for name, binary in discover_adapters().items():
        detail = f"{binary} ({_version(binary)})" if binary else "not found"
        print(f"{name:12s}  {detail}")
    print(f"Workspace: {workspace.absolute()}")
    print(f"Git: {_git_status(workspace)}")
