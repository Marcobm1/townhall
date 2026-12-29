"""Opt-in GitHub.com source snapshots for the loopback web UI."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
_COMMIT = re.compile(r"[a-f0-9]{40}")
_ARCHIVE_LIMIT = 40 * 1024 * 1024
_NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}
_GH_ERROR = "GitHub no responde. Comprueba que gh está instalado y conectado a github.com."


def _environment() -> dict[str, str]:
    keys = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME",
            "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "GH_CONFIG_DIR")
    return {**{k: os.environ[k] for k in keys if k in os.environ},
            "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "GH_PAGER": "cat",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"}


def _api(endpoint: str, *options: str, limit: int = 2_000_000) -> bytes:
    # gh uses the existing OS login. Do not fetch a token or put it in a subprocess environment.
    binary = shutil.which("gh")
    if not binary:
        raise ValueError(_GH_ERROR)
    try:
        with subprocess.Popen(
            [binary, "api", "--hostname", "github.com", endpoint, *options],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=_environment(), **_NO_WINDOW,
        ) as proc:
            deadline = threading.Timer(60, proc.kill)
            deadline.start()
            try:
                data = proc.stdout.read(limit + 1)
                if len(data) > limit:
                    proc.kill()
                    raise ValueError("El repositorio supera el límite de descarga.")
                if proc.wait():
                    raise ValueError(_GH_ERROR)
                return data
            finally:
                deadline.cancel()
    except OSError as exc:
        raise ValueError(_GH_ERROR) from exc


def repositories() -> list[dict]:
    data = _api("user/repos?affiliation=owner&sort=pushed&per_page=100", "--paginate",
                "--jq", ".[] | {name:.full_name, branch:.default_branch, private:.private}")
    try:
        items = [json.loads(line) for line in data.splitlines() if line.strip()]
        return [r for r in items if _REPO.fullmatch(r["name"]) and r["branch"]
                and r["name"].split("/")[1] not in (".", "..") and isinstance(r["private"], bool)]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(_GH_ERROR) from exc


def resolve(name: str) -> dict:
    item = next((r for r in repositories() if r["name"] == name), None)
    if not item:
        raise ValueError("Selecciona un repositorio propio de la lista.")
    branch = quote(item["branch"], safe="")
    commit = _api(f"repos/{name}/commits/{branch}", "--jq", ".sha").decode("ascii").strip()
    if not _COMMIT.fullmatch(commit):
        raise ValueError("No hay una revisión disponible para este repositorio.")
    return {**item, "source": "github", "commit": commit}


def _extract(raw: bytes, root: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if len(members) > 20_000 or sum(m.file_size for m in members) > 150 * 1024 * 1024:
            raise ValueError("El archivo supera el límite de 20 000 entradas o 150 MiB.")
        for member in members:
            if member.is_dir() or stat.S_ISLNK(member.external_attr >> 16):
                continue
            # Inspect the original header before zipfile normalizes Windows separators.
            parts = member.orig_filename.split("/")[1:]  # GitHub wraps the snapshot in a directory.
            if not parts or any(not part or part.endswith((".", " ")) or "\\" in part or ":" in part
                                or part.lower() == ".git" or re.fullmatch(
                                    r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", part) for part in parts):
                raise ValueError("El repositorio contiene una ruta no admitida.")
            if any(part.lower().startswith(".env") or part.lower() in (
                    ".ssh", ".aws", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519",
                    "credentials.json", "secrets.json") for part in parts):
                continue
            if parts[-1].lower().endswith((".key", ".pem", ".pfx", ".p12")):
                continue
            target = root.joinpath(*parts)
            if not target.resolve().is_relative_to(root.resolve()):
                raise ValueError("Ruta de archivo no admitida.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)


@contextmanager
def checkout(source: dict):
    """Build a throwaway local Git source without a remote, history or login material."""
    name, commit = source["name"], source["commit"]
    if (not _REPO.fullmatch(name) or name.split("/")[1] in (".", "..")
            or not _COMMIT.fullmatch(commit)):
        raise ValueError("Referencia de GitHub no válida.")
    with tempfile.TemporaryDirectory(prefix="townhall-github-") as tmp:
        root = Path(tmp) / "snapshot"
        root.mkdir()
        try:
            _extract(_api(f"repos/{name}/zipball/{commit}", limit=_ARCHIVE_LIMIT), root)
            for args in (["init", "-q", "--template="], ["add", "-f", "--all"],
                         ["commit", "--quiet", "-m", f"Snapshot {commit}"]):
                subprocess.run(
                    ["git", "-C", str(root), "-c", "user.name=Town Hall", "-c",
                     "user.email=snapshot@localhost", *args],
                    check=True, env=_environment(), timeout=45, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_NO_WINDOW,
                )
        except (OSError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
            raise ValueError("No se pudo preparar la copia temporal de GitHub.") from exc
        yield str(root)
