"""Seeing how you do: the dashboard, achievements and the leaderboard."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ... import gamification
from ...dashboard_insights import recent_trend
from ...db import get_settings, open_db
from ...html_export import dashboard_sections, with_live_facts
from ...reports import SERIOUS, practice_stats
from .common import templates

router = APIRouter()


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, users: str = ""):
    user_list = [u.strip() for u in users.split(",") if u.strip()]
    conn = open_db(request.app.state.db_path)
    try:
        if not user_list and get_settings(conn)["primary_user"]:
            user_list = [get_settings(conn)["primary_user"]]
        if not user_list:
            return HTMLResponse("<p>No users selected.</p>", status_code=400)
        settings = get_settings(conn)
        data = request.app.state.dashboard_cache.get(conn, user_list)
        if data["lists"]["users"]:
            data = with_live_facts(conn, data)
    finally:
        conn.close()

    if not data["lists"]["users"]:
        return HTMLResponse("<p>No stored games for these users yet.</p>")
    dash = dashboard_sections(data)
    return templates.TemplateResponse(request, "dashboard.html", {
        "dash": dash, "generated": dash["generated"], "demo": False,
        "users": ",".join(data["lists"]["users"]), "settings": settings})


@router.get("/achievements", response_class=HTMLResponse)
def achievements_page(request: Request, users: str = ""):
    """
    Your progress for one player: streak, rating and badges at a glance,
    which kinds of mistake you make more or less often lately (measured as on
    the dashboard: recent_trend), and practice-mode usage (practice_stats()).
    """
    user = next((u.strip() for u in users.split(",") if u.strip()), None)
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        if not user:
            user = settings["primary_user"]
        if not user:
            return HTMLResponse("<p>No user selected.</p>", status_code=400)
        n_games = conn.execute("SELECT COUNT(*) FROM games WHERE username = ?",
                               (user,)).fetchone()[0]
        if not n_games:
            return templates.TemplateResponse(request, "achievements.html",
                {"username": user, "empty": True, "settings": settings})
        n_serious = conn.execute(
            f"SELECT COUNT(*) FROM mistakes WHERE username = ? "
            f"AND severity IN ({','.join('?' * len(SERIOUS))})", (user, *SERIOUS)).fetchone()[0]
        trend = recent_trend(conn, user)
        stats = practice_stats(conn, user)
        # Attempts made before badges existed still count: award whatever
        # the history already qualifies for.
        gamification.evaluate_badges(conn, user)
        progress = {
            "streak": gamification.get_streak(conn, user),
            "badges": gamification.get_badges(conn, user),
            "rating": gamification.get_skill_rating(conn, user),
            "rush_best": gamification.best_rush_score(conn, user),
            "activity": gamification.activity_days(conn, user),
        }
    finally:
        conn.close()

    return templates.TemplateResponse(request, "achievements.html", {
        "username": user, "empty": False, "settings": settings,
        "n_games": n_games, "n_serious": n_serious, "trend": trend,
        "practice": stats, "progress": progress,
    })


@router.get("/leaderboard", response_class=HTMLResponse)
def leaderboard_page(request: Request):
    """Every tracked player with some gamification activity, side by side --
    purely local: only the players in this machine's own database."""
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        rows = gamification.leaderboard(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "leaderboard.html", {
        "rows": rows, "settings": settings, "primary_user": settings["primary_user"]})
