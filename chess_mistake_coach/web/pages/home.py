"""Home: the first-run account setup, the hub, the sample dashboard, and starting an
Update (a games analysis job) with its progress page."""

from __future__ import annotations

import os

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ...analysis import INACCURACY
from ...analysis_runner import DEFAULT_PARALLEL_THRESHOLD, DEFAULT_WORKERS
from ...db import get_settings, open_db, set_settings
from ...engine import ENGINE_HELP, find_engine
from ...opponent_scout import recent_opponents
from ...reports import (
    user_summaries,
)
from ...today import daily_practice, todays_coaching
from ..demo_data import demo_dashboard_sections
from ..jobs import BIG_UPDATE_THRESHOLD, FIRST_RUN_GAME_LIMIT, JobAlreadyRunningError, estimate_seconds_per_game
from .common import templates

router = APIRouter()


def _hub_context(request: Request, error: str | None = None) -> dict:
    """Context for the home page once a primary user (account) is set."""
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        users = user_summaries(conn)
        today = todays_coaching(conn, settings["primary_user"]) if settings["primary_user"] else None
        last_opponent = next(iter(recent_opponents(conn, settings["primary_user"], limit=1)), None)
        practice_today = daily_practice(conn, settings["primary_user"]) if settings["primary_user"] else None
    finally:
        conn.close()
    primary = next((u for u in users if u["username"] == settings["primary_user"]), None)
    others = [u for u in users if u["username"] != settings["primary_user"]]
    return {
        "onboarding": False,
        "primary_user": settings["primary_user"], "primary": primary, "others": others,
        "settings": settings, "error": error, "today": today, "last_opponent": last_opponent,
        "practice_today": practice_today,
    }


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        users = user_summaries(conn)
    finally:
        conn.close()

    if not settings["primary_user"]:
        return templates.TemplateResponse(request, "home.html", {
            "onboarding": True, "users": users, "error": None,
            "settings": settings, "first_run_limit": FIRST_RUN_GAME_LIMIT,
        })

    return templates.TemplateResponse(request, "home.html", _hub_context(request))


@router.post("/account")
def set_primary_user(request: Request, username: str = Form(...),
                     email: str = Form(""), start_job: str = Form("")):
    username = username.strip().lower()
    if not username:
        return RedirectResponse("/", status_code=303)

    conn = open_db(request.app.state.db_path)
    try:
        was_onboarding = not get_settings(conn)["primary_user"]
        set_settings(conn, primary_user=username)
        if email.strip():
            set_settings(conn, email=email.strip())
        settings = get_settings(conn)
    finally:
        conn.close()

    # Only the very first time a primary user is set (onboarding) does
    # submitting kick off a background analysis -- switching accounts later
    # via Settings never starts a job on its own.
    if was_onboarding and start_job == "1":
        if not settings["email"]:
            return RedirectResponse("/settings?needs_email=1", status_code=303)
        engine_path = request.app.state.engine_path or find_engine()
        if not engine_path or not os.path.isfile(engine_path):
            return _job_error(request, ENGINE_HELP, 400)
        try:
            status = request.app.state.jobs.start_job(
                [username], settings["email"], engine_path,
                settings["depth"], settings["threads"], settings["pause"],
                min_loss=settings["min_loss"], limit=FIRST_RUN_GAME_LIMIT)
            return RedirectResponse(f"/demo-dashboard?job={status.id}", status_code=303)
        except JobAlreadyRunningError as exc:
            return _job_error(request, str(exc), 409)

    return RedirectResponse("/", status_code=303)


@router.get("/demo-dashboard", response_class=HTMLResponse)
def demo_dashboard(request: Request):
    """The sample/demo dashboard shown during first-run onboarding while a
    real analysis job runs in the background (job id read client-side from
    ?job=, not used server-side -- see dashboard_template.html)."""
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
    finally:
        conn.close()
    dash = demo_dashboard_sections()
    return templates.TemplateResponse(request, "dashboard.html", {
        "dash": dash, "generated": dash["generated"], "demo": True, "users": "",
        "settings": settings})


def _job_error(request: Request, message: str, status_code: int):
    return templates.TemplateResponse(
        request, "home.html", _hub_context(request, message), status_code=status_code)


@router.post("/jobs")
def start_job(
    request: Request,
    user: str = Form(...),
    email: str = Form(""),
    depth: int = Form(14),
    threads: int = Form(2),
    pause: float = Form(0.6),
    min_loss: int = Form(INACCURACY),
    since: str = Form(""),
    time_class: str = Form(""),
    limit: str = Form(""),
):
    users = [u.strip() for u in user.split(",") if u.strip()]
    if not users:
        return _job_error(request, "Enter at least one Chess.com username.", 400)
    if not email.strip():
        # The Update control never shows an email field (it's a saved
        # setting) -- there's nothing to fix inline, so send the user to
        # where they can actually set it.
        return RedirectResponse("/settings?needs_email=1", status_code=303)

    engine_path = request.app.state.engine_path or find_engine()
    if not engine_path or not os.path.isfile(engine_path):
        return _job_error(request, ENGINE_HELP, 400)

    try:
        status = request.app.state.jobs.start_job(
            users, email.strip(), engine_path, depth, threads, pause,
            since=since.strip() or None,
            time_class=time_class.strip() or None,
            limit=int(limit) if limit.strip() else None,
            min_loss=min_loss)
    except JobAlreadyRunningError as exc:
        return _job_error(request, str(exc), 409)

    return RedirectResponse(f"/jobs/{status.id}", status_code=303)


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_progress_page(request: Request, job_id: str):
    status = request.app.state.jobs.get_status(job_id)
    if status is None:
        return HTMLResponse("<p>No such job.</p>", status_code=404)
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        speed = estimate_seconds_per_game(
            conn, settings["depth"], DEFAULT_PARALLEL_THRESHOLD, DEFAULT_WORKERS)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "progress.html", {
        "job_id": job_id, "users": status["users"], "settings": settings,
        "big_update_threshold": BIG_UPDATE_THRESHOLD, "speed": speed,
        "parallel_threshold": DEFAULT_PARALLEL_THRESHOLD, "workers": DEFAULT_WORKERS,
    })
