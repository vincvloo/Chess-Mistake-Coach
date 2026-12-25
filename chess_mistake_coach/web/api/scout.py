"""Scouting any Chess.com player: download their recent games and report."""

from __future__ import annotations

import logging

import requests
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse

from ... import opponent_scout
from ...opponent_book import build_book, save_book
from ...chesscom import ChessComClient, ChessComError
from ...db import get_settings, open_db

logger = logging.getLogger(__name__)

router = APIRouter()


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


@router.post("/scout")
def scout(request: Request, body: dict = Body(default_factory=dict)):
    """A plain (not async) route, so the slow download runs in a worker
    thread rather than holding up the rest of the app."""
    username = str(body.get("username", "")).strip().lstrip("@")
    if not opponent_scout.USERNAME.match(username):
        return _error("That isn't a Chess.com username: letters, numbers, - and _ only.", 400)
    username = username.lower()
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
        if not settings["email"]:
            return _error("Chess.com asks apps to send an email address with each download. "
                          "Add yours in Settings first.", 409)
        try:
            games = opponent_scout.download_recent(ChessComClient(settings["email"], conn), username)
        except ChessComError:
            return _error(f"There's no Chess.com player called {username}.", 404)
        except (requests.exceptions.RequestException, RuntimeError):
            logger.exception("Scouting %s: couldn't download their games", username)
            return _error("Couldn't reach Chess.com. Check your connection and try again.", 502)
        you = settings["primary_user"]
        ratings, your_first = opponent_scout.your_side(conn, you)
        report = opponent_scout.scout_report(games, username, you, ratings, your_first)
        report["you"] = you
        report["yourFirstMove"] = your_first
        # Their own moves, kept so the bot can play like them (opponent_book).
        book, read = build_book(games, username)
        if book:
            save_book(conn, username, book, read)
        report["bookGames"] = read if book else 0
        return report
    finally:
        conn.close()
