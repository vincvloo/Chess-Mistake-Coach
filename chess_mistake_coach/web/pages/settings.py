"""Settings: preferences, phone access and its PIN, and backups (download and restore)."""

from __future__ import annotations

import os
import shutil
import tempfile
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.background import BackgroundTask

from ...analysis import INACCURACY
from ...backup import (
    AUTO_KEEP,
    BackupError,
    backup_filename,
    create_backup,
    default_backup_dir,
    list_auto_backups,
    restore_backup,
)
from ...db import get_settings, open_db, set_settings
from .. import phone_access
from .common import templates

router = APIRouter()


def _app_port(request: Request) -> int | None:
    """The port the app's own server listens on (None under a test client)."""
    config = getattr(getattr(request.app.state, "server", None), "config", None)
    return getattr(config, "port", None)


def _phone_context(request: Request, message: str) -> dict:
    phone = request.app.state.phone
    port = _app_port(request)
    return {
        "enabled": phone.enabled, "has_pin": bool(phone.pin_hash),
        "urls": [f"http://{addr}:{port}" for addr in phone.addresses],
        "error": phone.error, "can_listen": port is not None,
        "message": PHONE_MESSAGES.get(message, ""),
        "bad": message in PHONE_PROBLEMS, "digits": phone_access.PIN_DIGITS,
        "pattern": "[0-9]{%d,%d}" % phone_access.PIN_DIGITS,
    }


PHONE_MESSAGES = {
    "on": "Phone access is on.",
    "off": "Phone access is off. Phones can't reach the app any more.",
    "pin": "PIN changed. Phones need to enter the new one.",
    "badpin": "The PIN must be {}-{} digits.".format(*phone_access.PIN_DIGITS),
    "mismatch": "The two PINs don't match.",
    "nopin": "Choose a PIN first.",
}
PHONE_PROBLEMS = {"badpin", "mismatch", "nopin"}


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, needs_email: str = "", saved: str = "",
                  restored: str = "", restore_error: str = "", phone: str = ""):
    db_path = request.app.state.db_path
    conn = open_db(db_path)
    try:
        settings = get_settings(conn)
    finally:
        conn.close()
    folder = default_backup_dir(db_path)
    return templates.TemplateResponse(request, "settings.html",
        {"settings": settings, "needs_email": bool(needs_email), "saved": bool(saved),
         "restored": bool(restored), "restore_error": restore_error,
         "auto_backups": list_auto_backups(folder), "backup_folder": folder,
         "auto_keep": AUTO_KEEP, "phone": _phone_context(request, phone)})


@router.post("/settings/phone")
def settings_phone(request: Request, action: str = Form(...), pin: str = Form(""),
                   pin2: str = Form("")):
    """Turn phone access on or off, or change its PIN. Only reachable from
    this computer (phone_access.COMPUTER_ONLY)."""
    phone = request.app.state.phone
    pin, pin2 = pin.strip(), pin2.strip()
    back = lambda code: RedirectResponse(f"/settings?phone={code}#phone", status_code=303)  # noqa: E731
    changes: dict = {}
    if pin or action == "pin":
        if not phone_access.valid_pin(pin):
            return back("badpin")
        if pin != pin2:
            return back("mismatch")
        # A new secret signs every phone out: they need the new PIN.
        changes.update(phone_pin_hash=phone_access.hash_pin(pin),
                       phone_secret=phone_access.new_secret())
    if action == "on":
        if not (phone.pin_hash or changes):
            return back("nopin")
        changes["phone_access"] = True
    elif action == "off":
        changes["phone_access"] = False

    conn = open_db(request.app.state.db_path)
    try:
        set_settings(conn, **changes)
        settings = get_settings(conn)
    finally:
        conn.close()
    phone.enabled = settings["phone_access"]
    phone.pin_hash = settings["phone_pin_hash"]
    phone.secret = settings["phone_secret"]

    port = _app_port(request)
    if phone.enabled and port and not phone.servers:
        phone.start(request.app, port)
    elif not phone.enabled:
        phone.stop()
    return back({"on": "on", "off": "off"}.get(action, "pin"))


@router.get("/pin", response_class=HTMLResponse)
def pin_page(request: Request, next: str = "/"):
    if not getattr(request.state, "phone", False):
        return RedirectResponse("/", status_code=303)    # this computer never needs it
    client = request.client.host if request.client else ""
    return templates.TemplateResponse(request, "pin.html", {
        "next": phone_access.safe_next(next), "error": "",
        "wait": request.app.state.phone.lockout.wait_seconds(client)})


@router.post("/pin", response_class=HTMLResponse)
def pin_submit(request: Request, pin: str = Form(""), next: str = Form("/")):
    if not getattr(request.state, "phone", False):
        return RedirectResponse("/", status_code=303)
    phone = request.app.state.phone
    client = request.client.host if request.client else ""
    target = phone_access.safe_next(next)
    wait = phone.lockout.wait_seconds(client)
    if not wait:
        if phone.pin_hash and phone_access.check_pin(pin.strip(), phone.pin_hash):
            phone.lockout.succeeded(client)
            response = RedirectResponse(target, status_code=303)
            response.set_cookie(phone_access.COOKIE, phone.token(),
                                max_age=phone_access.COOKIE_MAX_AGE, httponly=True,
                                samesite="strict", path="/")
            return response
        phone.lockout.failed(client)
        wait = phone.lockout.wait_seconds(client)
    return templates.TemplateResponse(request, "pin.html", {
        "next": target, "wait": wait, "error": "" if wait else "Wrong PIN."},
        status_code=429 if wait else 401)


@router.get("/backup/download")
def backup_download(request: Request, full: str = ""):
    """A fresh backup of your data as a file download. `full` also includes the
    Chess.com downloads and puzzle library (much larger)."""
    db_path = request.app.state.db_path
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.remove(tmp)        # create_backup wants to make the file itself
    try:
        info = create_backup(db_path, tmp, full=bool(full))
    except BackupError as exc:
        return HTMLResponse(f"<p>{exc}</p>", status_code=400)
    conn = open_db(db_path)
    try:
        set_settings(conn, last_backup_at=info["created_at"])
    finally:
        conn.close()
    return FileResponse(tmp, filename=backup_filename(bool(full)),
                        media_type="application/octet-stream",
                        background=BackgroundTask(os.remove, tmp))


@router.post("/backup/restore")
def backup_restore(request: Request, backup: UploadFile = File(...)):
    """Replace your data with an uploaded backup. Refused while an analysis or
    puzzle import is running; a safety copy of the current data is kept."""
    if _busy(request):
        return _back_to_settings(restore_error=_BUSY_MESSAGE)
    back = _back_to_settings
    fd, tmp = tempfile.mkstemp(suffix=".db")
    try:
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(backup.file, out)
        restore_backup(request.app.state.db_path, tmp)
        _after_restore(request)
    except BackupError as exc:
        return back(restore_error=str(exc))
    finally:
        os.remove(tmp)
    return back(restored=1)


@router.post("/backup/restore-saved")
def backup_restore_saved(request: Request, name: str = Form(...)):
    """Restore one of the backups the app made on its own (listed on Settings)."""
    if _busy(request):
        return _back_to_settings(restore_error=_BUSY_MESSAGE)
    db_path = request.app.state.db_path
    # Only a name from the list: never a path the request made up.
    match = next((b for b in list_auto_backups(default_backup_dir(db_path)) if b["name"] == name),
                 None)
    if match is None:
        return _back_to_settings(restore_error="That backup isn't there any more.")
    try:
        restore_backup(db_path, match["path"])
        _after_restore(request)
    except BackupError as exc:
        return _back_to_settings(restore_error=str(exc))
    return _back_to_settings(restored=1)


def _after_restore(request: Request) -> None:
    """The data was replaced: forget dashboards computed from the old data,
    and take phone access (on/off, PIN) from the restored settings."""
    request.app.state.dashboard_cache.clear()
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
    finally:
        conn.close()
    phone = request.app.state.phone
    phone.enabled = settings["phone_access"]
    phone.pin_hash = settings["phone_pin_hash"]
    phone.secret = settings["phone_secret"]
    port = _app_port(request)
    if not phone.enabled:
        phone.stop()
    elif port and not phone.servers:
        phone.start(request.app, port)


_BUSY_MESSAGE = "An update or puzzle import is running. Wait for it to finish, then restore."


def _busy(request: Request) -> bool:
    return bool(request.app.state.jobs.get_active_job_id()
                or request.app.state.puzzle_import.get_active_job_id())


def _back_to_settings(**params):
    query = "&".join(f"{k}={quote(str(v))}" for k, v in params.items())
    return RedirectResponse(f"/settings?{query}", status_code=303)


@router.post("/settings")
def save_settings(request: Request, email: str = Form(""), depth: int = Form(14),
                  threads: int = Form(2), pause: float = Form(0.6),
                  min_loss: int = Form(INACCURACY)):
    conn = open_db(request.app.state.db_path)
    try:
        set_settings(conn, email=email.strip(), depth=depth, threads=threads,
                    pause=pause, min_loss=min_loss)
    finally:
        conn.close()
    return RedirectResponse("/settings?saved=1", status_code=303)
