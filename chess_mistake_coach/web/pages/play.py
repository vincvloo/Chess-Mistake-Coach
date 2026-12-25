"""Play mode: games against the bot."""

from __future__ import annotations

import chess
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ...bot import PLAY_MAX_ELO, PLAY_MIN_ELO, STOCKFISH_MIN_ELO
from ...db import get_settings, open_db
from ...engine import find_maia_weights
from ...opponent_book import book_info
from ...reports import (
    adaptive_eligible_categories,
)
from .common import templates

router = APIRouter()

MAX_OPENING_PLIES = 12


def opening_start(start: str, colour: str, vs: str) -> dict | None:
    """A game that starts after an opponent's usual opening (from Scout):
    `start` is the moves as UCI, comma-separated, and must leave it to
    `colour` to move. Anything else is ignored: an ordinary game starts."""
    if colour not in ("white", "black") or not start:
        return None
    board = chess.Board()
    moves = []
    try:
        for uci in start.split(",")[:MAX_OPENING_PLIES]:
            move = chess.Move.from_uci(uci.strip())
            if move not in board.legal_moves:
                return None
            moves.append(move)
            board.push(move)
    except ValueError:
        return None
    if not moves or board.turn != (colour == "white"):
        return None
    return {"fen": board.fen(), "moves": [m.uci() for m in moves], "colour": colour,
            "san": chess.Board().variation_san(moves), "vs": vs.strip()[:30]}


@router.get("/play", response_class=HTMLResponse)
def play_page(request: Request, users: str = "", start: str = "", colour: str = "", vs: str = "",
              elo: str = ""):
    """
    Phase 5: play a full game against Stockfish or Maia, optionally steered
    toward whichever game phase this player statistically struggles in (once
    they have enough mistake data for at least one time class -- see
    reports.adaptive_eligible_categories()). The board/move UI reuses
    practice.html's hand-rolled JS approach rather than a client-side chess
    library.
    """
    user = next((u.strip() for u in users.split(",") if u.strip()), None)
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        if not user:
            user = settings["primary_user"]
        if not user:
            return HTMLResponse("<p>No user selected.</p>", status_code=400)

        time_classes = sorted(r["time_class"] for r in conn.execute(
            "SELECT DISTINCT time_class FROM games WHERE username = ? AND time_class IS NOT NULL",
            (user.lower(),)).fetchall())
        # Category names per time class, for the adaptive toggle's tooltip --
        # eligibility itself is scoped per time class (see reports.py), so
        # the JS re-checks this map when the player changes the dropdown
        # rather than gating on one flat yes/no for the whole page.
        eligible_by_tc = {
            tc: sorted(adaptive_eligible_categories(conn, user, tc)) for tc in time_classes
        }
        # From Scout: a bot that plays like this opponent (their own moves).
        book = book_info(conn, vs.strip()) if vs.strip() else None
    finally:
        conn.close()

    maia_bands = sorted(find_maia_weights().keys())
    return templates.TemplateResponse(request, "play.html", {
        "username": user, "settings": settings, "time_classes": time_classes,
        "eligible_by_tc": eligible_by_tc, "maia_available": bool(maia_bands),
        "maia_bands": maia_bands, "min_elo": PLAY_MIN_ELO, "max_elo": PLAY_MAX_ELO,
        "stockfish_min_elo": STOCKFISH_MIN_ELO, "opening": opening_start(start, colour, vs),
        "book": book, "start_elo": _start_elo(elo, settings["bot_elo"]),
    })


def _start_elo(elo: str, default: int) -> int:
    """The difficulty to start with: an opponent's rating from Scout's link,
    within the bot's range, else your usual setting."""
    try:
        return max(PLAY_MIN_ELO, min(PLAY_MAX_ELO, int(elo)))
    except ValueError:
        return default
