"""Build the distribution and run both consumers in a clean environment outside the checkout."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(folder):
    subprocess.run(
        [sys.executable, "-m", "build", "--outdir", str(folder)], cwd=ROOT, check=True,
    )
    wheel, = folder.glob("*.whl")
    env_dir = folder / "venv"
    venv.EnvBuilder(with_pip=True).create(env_dir)
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = {k: os.environ[k] for k in (
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME",
        "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    ) if k in os.environ}
    env.update(TOWNHALL_DB=str(folder / "sessions.db"), TOWNHALL_PYTHON=str(python),
               PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1")

    def run(*cmd):
        return subprocess.run(cmd, cwd=folder, env=env, stdout=subprocess.PIPE,
                              encoding="utf-8", check=True, timeout=60).stdout

    run(python, "-I", "-m", "pip", "install", "--no-index", "--no-deps", wheel)
    shutil.copyfile(ROOT / "examples/python/ask_council.py", folder / "example.py")
    print(run(python, "-I", "example.py"))
    run(python, "-I", "-c", "from importlib.resources import files; "
        "assert files('townhall').joinpath('playground.html').is_file()")
    cli = python.with_name("townhall.exe" if os.name == "nt" else "townhall")
    # Detection only. A preview must not launch these stand-ins or create SQLite files.
    env.update(TOWNHALL_CODEX_BIN=str(python), TOWNHALL_CLAUDE_BIN=str(python))
    plan = json.loads(run(cli, "run", "Your question", "--dry-run", "--participants", "codex,claude",
                          "--moderator", "codex", "--rounds", "1", "--lang", "en", "--json"))
    assert plan["ready"] and plan["calls"]["maximum"] == 5 and not Path(env["TOWNHALL_DB"]).exists()
    result = json.loads(run(cli, "demo", "--no-guest", "--json"))
    assert result["review_complete"] and result["conclusion"]["disagreements"]
    assert json.loads(run(cli, "show", result["id"], "--json")) == result
    shutil.copyfile(ROOT / "examples/node/ask-council.mjs", folder / "example.mjs")
    node_result = json.loads(run("node", "example.mjs"))
    assert node_result["recommendation"] == result["conclusion"]["conclusion"]
    print("Installed wheel passed the offline Python and Node consumer checks.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="townhall-consumer-") as tmp:
        check(Path(tmp))
