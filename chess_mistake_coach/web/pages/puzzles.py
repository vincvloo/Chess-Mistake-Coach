"""Puzzles: the library, today's puzzle and Puzzle Rush."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from ... import gamification
from ...db import get_settings, open_db
from ...puzzles import (
    DEFAULT_MAX_RATING,
    DEFAULT_MIN_RATING,
    THEME_GROUPS,
    pick_random_puzzle,
    puzzle_position_payload,
    source_stats_for_filter,
)
from .common import templates

router = APIRouter()


@router.get("/puzzles", response_class=HTMLResponse)
def puzzles_page(request: Request, users: str = "", minRating: int | None = None,
                 maxRating: int | None = None, themes: list[str] = Query(default=[])):
    """
    Lichess puzzle solving mode. Picks one random puzzle from the locally
    imported `puzzles` table matching the rating range/theme filter (see
    scripts/import_puzzles.py for how that table gets populated) -- unlike
    practice mode there's no per-user queue to page through, puzzles aren't
    tied to any tracked player's own mistakes. `themes` arrives as one
    query param per checked box (`?themes=fork&themes=pin`, the natural
    shape a <form> with repeated checkbox names submits as), not a
    comma-joined string.

    When the request carries no rating range (first visit, no form submitted
    yet) the range is pre-filled from the player's own skill rating, if they
    have one; once they submit the form, what they typed always wins.
    """
    user = next((u.strip() for u in users.split(",") if u.strip()), None)
    theme_list = [t.strip() for t in themes if t.strip()]
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        if not user:
            user = settings["primary_user"]
        if not user:
            return HTMLResponse("<p>No user selected.</p>", status_code=400)

        smart = None
        if minRating is None and maxRating is None:
            smart = gamification.smart_rating_window(conn, user)
        lo, hi = smart or (DEFAULT_MIN_RATING, DEFAULT_MAX_RATING)
        minRating = lo if minRating is None else minRating
        maxRating = hi if maxRating is None else maxRating

        row = pick_random_puzzle(conn, minRating, maxRating, theme_list or None)
        source_stats = None if row is not None else source_stats_for_filter(
            conn, minRating, maxRating, theme_list or None)
    finally:
        conn.close()

    return _puzzle_response(request, user, settings, row, {
        "minRating": minRating, "maxRating": maxRating, "themes": theme_list,
        "sourceStats": source_stats, "smartRange": smart is not None, "mode": "normal"})


def _puzzle_response(request: Request, user: str, settings: dict, row, extra: dict):
    ctx = {"username": user, "settings": settings, "themeGroups": THEME_GROUPS, **extra}
    if row is None:
        return templates.TemplateResponse(request, "puzzles.html", {**ctx, "found": False})
    return templates.TemplateResponse(request, "puzzles.html", {
        **ctx, "found": True, "data": puzzle_position_payload(row, user)})


def _resolve_user(conn, users: str):
    user = next((u.strip() for u in users.split(",") if u.strip()), None)
    settings = get_settings(conn)
    return (user or settings["primary_user"]), settings


@router.get("/puzzles/daily", response_class=HTMLResponse)
def daily_puzzle_page(request: Request, users: str = ""):
    """Today's puzzle -- the same one for everyone, picked at random the first
    time it's asked for each (UTC) day."""
    conn = open_db(request.app.state.db_path)
    try:
        user, settings = _resolve_user(conn, users)
        if not user:
            return HTMLResponse("<p>No user selected.</p>", status_code=400)
        row = gamification.get_or_assign_daily_puzzle(conn)
        solved = gamification.daily_solved(conn, user)
        source_stats = None if row is not None else source_stats_for_filter(
            conn, DEFAULT_MIN_RATING, DEFAULT_MAX_RATING, None)
    finally:
        conn.close()
    return _puzzle_response(request, user, settings, row, {
        "minRating": DEFAULT_MIN_RATING, "maxRating": DEFAULT_MAX_RATING, "themes": [],
        "sourceStats": source_stats, "smartRange": False, "mode": "daily",
        "dailySolved": solved})


@router.get("/puzzles/rush", response_class=HTMLResponse)
def puzzle_rush_page(request: Request, users: str = ""):
    """Timed puzzle rush: solve as many as possible before the clock runs out.
    Only the final score is stored (POST /api/puzzles/rush/finish)."""
    conn = open_db(request.app.state.db_path)
    try:
        user, settings = _resolve_user(conn, users)
        if not user:
            return HTMLResponse("<p>No user selected.</p>", status_code=400)
        window = gamification.smart_rating_window(conn, user)
        row = pick_random_puzzle(conn, *(window or (None, None)))
        if row is None and window:
            row = pick_random_puzzle(conn)
        best = gamification.best_rush_score(conn, user)
        source_stats = None if row is not None else source_stats_for_filter(
            conn, DEFAULT_MIN_RATING, DEFAULT_MAX_RATING, None)
    finally:
        conn.close()
    return _puzzle_response(request, user, settings, row, {
        "minRating": DEFAULT_MIN_RATING, "maxRating": DEFAULT_MAX_RATING, "themes": [],
        "sourceStats": source_stats, "smartRange": False, "mode": "rush",
        "rushSeconds": gamification.RUSH_DURATION_S, "rushBest": best})
