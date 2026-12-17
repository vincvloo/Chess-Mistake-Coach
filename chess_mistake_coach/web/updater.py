"""Checking for and applying updates from the app's own git repo.

End users install this app as a real git checkout (`pip install -e .`
against a local clone). This lets the web app stay current by itself: a
quiet background check against the configured upstream, and a one-click
update that pulls the new code, closes the app, refreshes its installed
dependencies once it has closed, and starts it again (see relaunch.py).

The reinstall has to wait until the app has closed: on Windows the running
app holds its own launcher (`chess-mistake-coach.exe`) open, so reinstalling
while it runs fails halfway and can leave the package uninstalled.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from .. import paths

# Git commands here talk to whatever the user's own remote/upstream is --
# never assume it's GitHub specifically. A network hiccup or a slow remote
# must not hang the background check indefinitely.
_GIT_TIMEOUT = 10


def find_git() -> str | None:
    """Anyone who could `git clone` this repo already has git on PATH --
    no extra install-location guessing needed, unlike find_engine()."""
    return shutil.which("git")


def repo_root() -> Path:
    """The checkout root: chess_mistake_coach/web/updater.py -> chess_mistake_coach/web
    -> chess_mistake_coach -> repo root, per pyproject.toml's package layout
    (chess_mistake_coach/ sits directly under it)."""
    return Path(__file__).resolve().parent.parent.parent


def _git(git_path: str, repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [git_path, "-C", str(repo), *args],
        capture_output=True, text=True, timeout=_GIT_TIMEOUT)


def check_for_update(git_path: str, repo: Path) -> dict:
    """
    {"available": bool, "reason": str | None}. "reason" explains a False
    result that isn't really "you're up to date" (not a git checkout, no
    upstream configured, the fetch itself failed) so the caller can stay
    silent rather than show a confusing banner over something that isn't
    the user's fault.
    """
    if paths.installed():
        # The installed program updates by installing a newer version.
        return {"available": False, "reason": "installed program"}
    try:
        inside = _git(git_path, repo, "rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return {"available": False, "reason": "not a git checkout"}

        upstream = _git(git_path, repo, "rev-parse", "--abbrev-ref",
                        "--symbolic-full-name", "@{u}")
        if upstream.returncode != 0:
            # Also the normal case on a dev feature branch with no upstream
            # configured -- correctly makes this a no-op there.
            return {"available": False, "reason": "no upstream configured"}

        fetch = _git(git_path, repo, "fetch", "--quiet")
        if fetch.returncode != 0:
            return {"available": False, "reason": f"fetch failed: {fetch.stderr.strip()}"}

        head = _git(git_path, repo, "rev-parse", "HEAD")
        remote = _git(git_path, repo, "rev-parse", "@{u}")
        if head.returncode != 0 or remote.returncode != 0:
            return {"available": False, "reason": "couldn't read commits"}

        return {"available": head.stdout.strip() != remote.stdout.strip(), "reason": None}
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"available": False, "reason": str(exc)}


def apply_update(git_path: str, repo: Path) -> dict:
    """
    {"ok": bool, "message": str, "reinstall": bool}. Pulls the new code
    only. "reinstall" says whether the update changed the app's dependencies
    (pyproject.toml); if so, the installed package is refreshed after the
    app has closed (relaunch.py). Code-only updates need no reinstall: the
    app is installed in editable mode, so it runs the new code as is. Only
    called when the user clicks Update, so unlike check_for_update() it's
    fine (expected, even) to surface a real error here.
    """
    if paths.installed():
        return {"ok": False, "message": "To update, download and run the newest installer."}
    try:
        # Untracked files (logs, a database kept in the folder) don't count:
        # a fast-forward pull never touches them, and refuses cleanly if an
        # incoming file would land on one.
        status = _git(git_path, repo, "status", "--porcelain", "--untracked-files=no")
        if status.returncode != 0:
            return {"ok": False, "message": "Couldn't check the app folder for local changes."}
        if status.stdout.strip():
            return {"ok": False, "message": "There are local changes in the app folder, "
                    "so an automatic update was skipped to avoid overwriting anything."}

        before = _git(git_path, repo, "rev-parse", "HEAD").stdout.strip()
        # --ff-only: never merges, never rebases -- fails cleanly with
        # nothing changed if history has diverged for any reason, rather
        # than doing anything that could need manual conflict resolution.
        pull = _git(git_path, repo, "pull", "--ff-only")
        if pull.returncode != 0:
            return {"ok": False, "message": f"Update failed: {pull.stderr.strip()}"}

        changed = _git(git_path, repo, "diff", "--name-only", before, "HEAD", "--",
                       "pyproject.toml")
        reinstall = changed.returncode != 0 or bool(changed.stdout.strip())
        return {"ok": True, "message": "Updated.", "reinstall": reinstall}
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"ok": False, "message": f"Update failed: {exc}"}


def restart_command(argv: list[str], port: int) -> list[str]:
    """The command that starts the app again after an update: the same
    `serve` options it was started with, on the same port (the open page
    reconnects there), without opening another window (the page is still
    open)."""
    args: list[str] = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg == "--port":
            skip = True
            continue
        if arg.startswith("--port="):
            continue
        args.append(arg)
    if not args or args[0] != "serve":
        args = ["serve", *args]
    if "--no-browser" not in args:
        args.append("--no-browser")
    return [sys.executable, "-m", "chess_mistake_coach", *args, "--port", str(port)]


def start_relauncher(repo: Path, port: int, command: list[str], log_path: str,
                     reinstall: bool) -> None:
    """Starts relaunch.py in its own process, detached from this one, so it
    outlives the app: it waits for the app to close, reinstalls if asked,
    then runs `command`."""
    helper = [sys.executable, "-m", "chess_mistake_coach.web.relaunch",
              "--port", str(port), "--repo", str(repo), "--log", log_path,
              *(["--reinstall"] if reinstall else []), "--", *command]
    options: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                     "stderr": subprocess.DEVNULL, "cwd": str(repo), "close_fds": True}
    if sys.platform == "win32":
        options["creationflags"] = (subprocess.DETACHED_PROCESS
                                    | subprocess.CREATE_NEW_PROCESS_GROUP
                                    | subprocess.CREATE_NO_WINDOW)
    else:
        options["start_new_session"] = True
    subprocess.Popen(helper, **options)
