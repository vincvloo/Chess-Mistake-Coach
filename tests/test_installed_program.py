"""The installed Windows program: where it keeps data, its bundled Stockfish,
updates, and the packaging files (packaging/windows)."""

import os
import re
import sys
from pathlib import Path

import pytest

from chess_mistake_coach import engine, paths
from chess_mistake_coach.web import updater

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging" / "windows"


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Pretend to be the packaged program, installed in tmp_path/program."""
    program = tmp_path / "program"
    program.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(program / "Second Look.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv("CHESS_MISTAKE_COACH_HOME", raising=False)
    monkeypatch.delenv("CHESS_ENGINE", raising=False)
    return program


def test_a_project_folder_keeps_its_data_in_the_project(monkeypatch):
    monkeypatch.delenv("CHESS_MISTAKE_COACH_HOME", raising=False)
    assert not paths.installed()
    assert paths.default_db() == os.path.join(paths.PROJECT_ROOT, "chess_tracker.db")
    assert paths.bundled_engine() is None


def test_the_installed_program_keeps_data_in_a_per_user_folder(installed, tmp_path):
    expected = tmp_path / "local" / "Second Look"
    if sys.platform != "win32":
        expected = Path(os.path.expanduser("~")) / ".chess-mistake-coach"
    assert paths.data_dir() == str(expected)
    if sys.platform == "win32":
        assert paths.default_db() == str(expected / "chess_tracker.db")
        assert expected.is_dir()          # created so the database can be made there


def test_the_data_folder_can_be_overridden(installed, tmp_path, monkeypatch):
    monkeypatch.setenv("CHESS_MISTAKE_COACH_HOME", str(tmp_path / "elsewhere"))
    assert paths.default_db() == str(tmp_path / "elsewhere" / "chess_tracker.db")


def test_the_bundled_stockfish_is_found_first(installed, monkeypatch):
    monkeypatch.setattr(engine.shutil, "which", lambda name: "/somewhere/else/stockfish")
    assert engine.find_engine() == "/somewhere/else/stockfish"      # none bundled yet
    exe = installed / "stockfish" / "stockfish" / "stockfish-windows-x86-64.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert paths.bundled_engine() == str(exe)
    assert engine.find_engine() == str(exe)


def test_an_explicit_engine_still_wins(installed, tmp_path, monkeypatch):
    (installed / "stockfish").mkdir()
    (installed / "stockfish" / "stockfish.exe").write_bytes(b"")
    mine = tmp_path / "my-stockfish.exe"
    mine.write_bytes(b"")
    monkeypatch.setenv("CHESS_ENGINE", str(mine))
    assert engine.find_engine() == str(mine)


def test_the_installed_program_never_runs_git(installed, monkeypatch):
    def no_git(*a, **k):
        raise AssertionError("git must not run")
    monkeypatch.setattr(updater, "_git", no_git)
    assert updater.check_for_update("git", Path(".")) == {"available": False,
                                                          "reason": "installed program"}
    result = updater.apply_update("git", Path("."))
    assert result["ok"] is False and "installer" in result["message"]


# ---- packaging files ------------------------------------------------------------

def test_every_data_folder_of_the_package_is_packed():
    """A template or static folder missing from the build would only show up
    as a broken page in the installed program."""
    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    packed = set(re.findall(r"Join-Path \$pkg '([^']+)'", build))
    pkg = ROOT / "chess_mistake_coach"
    data_dirs = {str(p.parent.relative_to(pkg)).replace("/", "\\")
                 for p in pkg.rglob("*") if p.is_file() and p.suffix not in (".py", ".pyc")
                 and "__pycache__" not in p.parts}
    assert data_dirs == {"web\\templates", "web\\static", "web\\static\\pieces", "templates"}
    # PyInstaller's --add-data copies a folder with everything inside it.
    for folder in data_dirs:
        assert any(folder == top or folder.startswith(top + "\\") for top in packed), folder


def test_the_entry_point_supports_worker_processes():
    """freeze_support() must run before the app starts, or each analysis
    worker would start another copy of the app."""
    entry = (PACKAGING / "app_entry.py").read_text(encoding="utf-8")
    assert entry.index("multiprocessing.freeze_support()") < entry.index("serve_main(")


def test_the_installer_keeps_its_identity_and_runs_without_admin_rights():
    iss = (PACKAGING / "installer.iss").read_text(encoding="utf-8")
    assert "AppId={{6F0B7C9E-3A57-4B7E-9D2C-5C1E0F6A9B41}" in iss
    assert "PrivilegesRequired=lowest" in iss
    # The data folder is never part of the install, so uninstalling keeps it.
    assert "Second Look\\chess_tracker" not in iss


def test_the_stockfish_download_is_pinned_to_a_checksum():
    build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
    assert re.search(r'\$StockfishSha256 = "[0-9a-f]{64}"', build)
    assert "Get-FileHash" in build


def test_every_python_package_is_listed_for_pip():
    """pyproject.toml names its packages one by one: a folder missing from
    the list would work from a checkout but be left out of a real install."""
    listed = set(re.search(r'^packages = \[(.*)\]', (ROOT / "pyproject.toml").read_text(encoding="utf-8"),
                           re.M).group(1).replace('"', "").replace(" ", "").split(","))
    found = {".".join(p.parent.relative_to(ROOT).parts)
             for p in (ROOT / "chess_mistake_coach").rglob("__init__.py")}
    assert listed == found
