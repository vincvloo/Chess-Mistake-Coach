"""Practice mode: replaying your own mistakes."""

from __future__ import annotations

import chess
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ...db import get_settings, open_db
from ...practice_schedule import category_progress, practice_session, still_to_practise
from ...reports import (
    SERIOUS,
    practice_pool,
)
from ...today import daily_practice
from .common import templates

router = APIRouter()


@router.get("/practice", response_class=HTMLResponse)
@router.get("/practice/{mistake_id}", response_class=HTMLResponse)
def practice_page(request: Request, mistake_id: int | None = None, users: str = "",
                  tc: str = "", phase: str = "", category: str = "", extend: str = "",
                  due: str = "", daily: str = ""):
    """
    Today's practice for exactly one player (practice_schedule): positions
    due for review first, then ones never tried, worst first; solved ones
    wait for their next review day. Reachable from the dashboard's
    "Positions to review" panel (a specific `mistake_id`, always shown even
    if it isn't due), the home page's Practice button (no id, no category ->
    a category picker with each category's progress), a category link from
    that picker, or its "review everything due" button (`due=1`). `daily=1`
    is Home's "today's practice": a few positions a day (today.daily_practice).
    """
    user = next((u.strip() for u in users.split(",") if u.strip()), None)
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        if not user:
            user = settings["primary_user"]
        if not user:
            return HTMLResponse("<p>No user selected.</p>", status_code=400)

        due_only = due == "1"
        today = daily_practice(conn, user) if daily == "1" else None
        if not category and mistake_id is None and not due_only and today is None:
            categories = category_progress(conn, user, tc or None, phase or None)
            if not categories:
                return templates.TemplateResponse(request, "practice.html",
                    {"empty": True, "pickCategory": False, "username": user,
                     "settings": settings})
            return templates.TemplateResponse(request, "practice.html", {
                "empty": False, "pickCategory": True, "username": user,
                "categories": categories, "tc": tc, "phase": phase, "settings": settings,
                "due_total": sum(c["due"] for c in categories),
                "mastered_total": sum(c["mastered"] for c in categories),
            })

        if today is not None:
            queue = today["rows"]
        else:
            queue = practice_session(conn, user, time_class=tc or None, phase=phase or None,
                                     category=category or None, due_only=due_only)
        pool_available = 0
        if category and today is None:
            pool = still_to_practise(conn, user, practice_pool(
                conn, category, exclude_user=user, time_class=tc or None, phase=phase or None))
            pool_available = len(pool)
            if extend == "1":
                queue = list(queue) + pool
                pool_available = 0
        if mistake_id is not None and all(m["id"] != mistake_id for m in queue):
            # Asked for by id (the dashboard's "positions to review", or Back):
            # always shown, even if it isn't due -- as long as it's one of this
            # player's own serious mistakes, or another player's in an
            # extended session.
            row = conn.execute(
                f"SELECT * FROM practice_positions WHERE id = ? AND severity IN "
                f"({','.join('?' * len(SERIOUS))})", (mistake_id, *SERIOUS)).fetchone()
            if row is not None and (row["username"] == user.lower()
                                    or (extend == "1" and row["category"] == category)):
                queue = [row, *queue]
    finally:
        conn.close()

    if not queue:
        return templates.TemplateResponse(request, "practice.html",
            {"empty": True, "pickCategory": False, "username": user, "settings": settings,
             "allDone": True, "tc": tc, "phase": phase,
             "dailyDone": today is not None and today["done"] > 0,
             "dailyTotal": today["total"] if today else 0})

    if mistake_id is None:
        index = 0
    else:
        index = next((i for i, m in enumerate(queue) if m["id"] == mistake_id), None)
        if index is None:
            return HTMLResponse(
                "<p>That position isn't one of this player's mistakes "
                "(it may be outside the current filter).</p>", status_code=404)

    row = queue[index]
    board = chess.Board(row["fen"])
    legal_moves = [m.uci() for m in board.legal_moves]
    near_end = (index >= len(queue) - 3) and pool_available > 0 and extend != "1"

    data = {
        "mistakeId": row["id"],
        "fen": row["fen"],
        "colour": row["my_colour"],
        "moveNumber": row["move_number"],
        "phase": row["phase"],
        "category": row["category"],
        "cpLoss": row["cp_loss"],
        "gameUrl": row["game_url"],
        "opponent": row["opponent"] if "opponent" in row.keys() else None,
        "owner": row["username"],
        "practicingUser": user,
        "legalMoves": legal_moves,
        "queuePosition": index + 1,
        "queueTotal": len(queue),
        "nextId": queue[index + 1]["id"] if index + 1 < len(queue) else None,
        "prevId": queue[index - 1]["id"] if index > 0 else None,
        "users": user, "tc": tc, "phaseFilter": phase, "categoryFilter": category,
        "nearEnd": near_end, "poolAvailable": pool_available, "extended": extend == "1",
        "extendUrl": f"/practice/{row['id']}?users={user}&tc={tc}&phase={phase}"
                    f"&category={category}&extend=1",
        "dueOnly": due_only,
        "daily": {"done": today["done"], "total": today["total"]} if today else None,
    }
    return templates.TemplateResponse(request, "practice.html",
        {"empty": False, "pickCategory": False, "username": user, "data": data,
         "settings": settings})
