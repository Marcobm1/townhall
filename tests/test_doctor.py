import subprocess
import sys

from townhall import doctor
from townhall.cli import main


def test_doctor_only_probes_versions_and_skips_database(tmp_path, monkeypatch, capsys):
    database = tmp_path / "unused.sqlite3"
    monkeypatch.setattr(doctor, "discover_adapters", lambda: {
        "working": sys.executable, "broken": str(tmp_path / "missing"), "absent": None,
    })
    assert main(["--db", str(database), "doctor", "--workspace", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert f"{sys.executable} (Python " in output
    assert "version unavailable" in output and "not found" in output
    assert "Git: not a git repository" in output
    assert not database.exists()


def test_doctor_reports_clean_and_dirty_git(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(doctor, "discover_adapters", dict)
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    assert main(["doctor"]) == 0
    assert "Git: clean" in capsys.readouterr().out
    (tmp_path / "untracked").touch()
    assert main(["doctor"]) == 0
    assert "Git: dirty" in capsys.readouterr().out
