"""The app itself: health check, Stop, and the in-app software Update."""

from __future__ import annotations

import ipaddress
import os
import sys
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ... import paths
from .. import updater

router = APIRouter()


# How long a "no update available" (or "couldn't check") result is trusted
# before /api/update/check runs a real `git fetch` again -- avoids a network
# call on every single home-page load within a session.
_UPDATE_CHECK_TTL_SECONDS = 600


def _is_loopback(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return host == "localhost"


@router.get("/health")
def health(request: Request):
    """Lets a second launch (e.g. double-clicking the shortcut again) see that
    the app is already running and just open a window onto it. "started"
    differs each time the app starts, so a page waiting through an update's
    restart knows when the new copy is answering (it can be back within a
    second, too fast to catch it gone)."""
    return {"app": "chess-mistake-coach", "started": request.app.state.started}


@router.post("/shutdown")
async def shutdown(request: Request):
    """
    The in-app Stop button. Only accepted from this computer itself (with
    `serve --host 0.0.0.0` other devices on the network can't stop it). If an
    update or puzzle import is running, answers {"busy": ...} first so the
    page can ask; with {"force": true} it cancels that work (what's analysed
    so far is kept) and stops.
    """
    if not _is_loopback(request.client.host if request.client else None):
        return JSONResponse({"error": "the app can only be stopped from this computer"},
                            status_code=403)
    server = getattr(request.app.state, "server", None)
    if server is None:
        return JSONResponse({"error": "not running under the app's own server"}, status_code=503)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    busy = _busy_work(request)
    if busy and not body.get("force"):
        return {"stopping": False, "busy": busy}
    _close_app(request, server)
    return {"stopping": True}


def _busy_work(request: Request) -> str | None:
    """What's running that closing the app would interrupt, in words."""
    if request.app.state.jobs.get_active_job_id():
        return "update"
    if request.app.state.puzzle_import.get_active_job_id():
        return "puzzle import"
    return None


def _close_app(request: Request, server) -> None:
    """Cancels running work (what's analysed so far is kept), then closes
    the app a moment later -- after the page has had its answer."""
    jobs, imports = request.app.state.jobs, request.app.state.puzzle_import
    for registry in (jobs, imports):
        job = registry.get_active_job_id()
        if job:
            registry.cancel(job)
    threading.Timer(0.3, lambda: setattr(server, "should_exit", True)).start()


@router.get("/update/check")
def update_check(request: Request):
    """Whether a newer commit is available upstream -- powers the quiet
    banner on the home page. Never surfaces *why* a check came back
    negative (not a git checkout, no network, etc.): those all collapse to
    "no update", since none of them are the user's problem to solve."""
    cache = request.app.state.update_cache
    now = datetime.now(timezone.utc)
    if cache["checked_at"] is not None:
        age = (now - cache["checked_at"]).total_seconds()
        if age < _UPDATE_CHECK_TTL_SECONDS:
            return {"available": cache["result"]["available"]}

    git_path = updater.find_git()
    if git_path is None:
        result = {"available": False, "reason": "git not found"}
    else:
        result = updater.check_for_update(git_path, updater.repo_root())
    cache["checked_at"] = now
    cache["result"] = result
    return {"available": result["available"]}


@router.post("/update/apply")
async def update_apply(request: Request):
    """Runs the actual update -- only reached by clicking the banner's own
    button, so (unlike /update/check) a real failure message is fine to
    show. Pulls the new code, then closes the app and has relaunch.py
    reinstall and start it again on the same port; the page waits for it.
    Like Stop, asks first ({"busy": ...}) if work is running."""
    try:
        body = await request.json()
    except ValueError:
        body = {}
    server = getattr(request.app.state, "server", None)
    busy = _busy_work(request) if server is not None else None
    if busy and not body.get("force"):
        return {"ok": False, "busy": busy}
    git_path = updater.find_git()
    if git_path is None:
        return {"ok": False, "message": "git wasn't found on this machine."}
    repo = updater.repo_root()
    result = updater.apply_update(git_path, repo)
    # A fresh check next time the banner asks, rather than trusting the
    # stale cached "yes" through to the next TTL window.
    request.app.state.update_cache = {"checked_at": None, "result": None}
    if not result["ok"]:
        return result
    port = getattr(getattr(server, "config", None), "port", None)
    if server is None or not port:
        return {"ok": True, "restarting": False,
                "message": "Updated. Close and reopen the app to finish."}
    try:
        updater.start_relauncher(repo, port, updater.restart_command(sys.argv[1:], port),
                                 os.path.join(paths.data_dir(), "update.log"),
                                 reinstall=result.get("reinstall", True))
    except OSError:
        return {"ok": True, "restarting": False,
                "message": "Updated. Close and reopen the app to finish."}
    _close_app(request, server)
    return {"ok": True, "restarting": True}
