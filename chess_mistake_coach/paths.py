"""Where the app keeps its data, and where an installed copy keeps Stockfish.

Run from a project folder (a git checkout, `pip install -e .`) the database
lives in that folder, as it always has. Run as the installed Windows program
(packaging/windows), the program folder is read-only territory, so data goes
to a per-user folder instead, and is left alone by the uninstaller:

    %LOCALAPPDATA%\\Second Look\\chess_tracker.db

CHESS_MISTAKE_COACH_HOME overrides the data folder in both cases.
"""

from __future__ import annotations

import glob
import os
import sys

APP_NAME = "Second Look"  # the data folder of the installed program
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def installed() -> bool:
    """True when running as the packaged program (PyInstaller sets sys.frozen)."""
    return bool(getattr(sys, "frozen", False))


def program_dir() -> str:
    """The installed program's folder (where its .exe is), or the project folder."""
    return os.path.dirname(os.path.abspath(sys.executable)) if installed() else PROJECT_ROOT


def data_dir() -> str:
    env = os.environ.get("CHESS_MISTAKE_COACH_HOME")
    if env:
        return env
    if not installed():
        return PROJECT_ROOT
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return os.path.join(os.environ["LOCALAPPDATA"], APP_NAME)
    return os.path.join(os.path.expanduser("~"), ".chess-mistake-coach")


def default_db() -> str:
    """The database to use when none is given. Creates its folder if needed."""
    folder = data_dir()
    if installed():
        os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "chess_tracker.db")


def bundled_engine() -> str | None:
    """The Stockfish shipped inside the installed program, if any."""
    if not installed():
        return None
    found = sorted(glob.glob(os.path.join(program_dir(), "stockfish", "**", "stockfish*.exe"),
                             recursive=True))
    return found[0] if found else None
