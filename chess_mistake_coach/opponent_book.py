"""A scouted player's own moves, so the bot can play like them.

When Scout reads someone's recent games, the moves they chose in their first
BOOK_PLIES plies are counted position by position. In a "play like them"
game the bot then picks one of their moves whenever the position is one they
reached, as often as they played it, and hands over to the engine once they
would be out of their usual lines.
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone

import chess

from .dashboard_insights import first_moves

BOOK_PLIES = 24  # each side's first 12 moves


def _key(board: chess.Board) -> str:
    """The position without move counters, so transpositions meet."""
    return board.epd()


def build_book(games: list[dict], username: str) -> tuple[dict, int]:
    """({position: {uci: times played}}, games read) for the positions where
    it was `username`'s turn, from Chess.com game records."""
    username = username.lower()
    book: dict = defaultdict(lambda: defaultdict(int))
    read = 0
    for g in games:
        if g.get("rules", "chess") != "chess" or "SetUp" in (g.get("pgn") or "")[:2000]:
            continue
        white, black = g.get("white") or {}, g.get("black") or {}
        if str(white.get("username", "")).lower() == username:
            colour = chess.WHITE
        elif str(black.get("username", "")).lower() == username:
            colour = chess.BLACK
        else:
            continue
        board = chess.Board()
        tokens = first_moves(g.get("pgn") or "", BOOK_PLIES)
        if not tokens:
            continue
        read += 1
        for san in tokens:
            try:
                move = board.parse_san(san)
            except ValueError:
                break
            if board.turn == colour:
                book[_key(board)][move.uci()] += 1
            board.push(move)
    return {k: dict(v) for k, v in book.items()}, read


def save_book(conn: sqlite3.Connection, username: str, book: dict, games: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO opponent_books (username, display_name, games, built_at, book) "
        "VALUES (?, ?, ?, ?, ?)",
        (username.lower(), username, games,
         datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), json.dumps(book)))
    conn.commit()


def book_info(conn: sqlite3.Connection, username: str | None) -> dict | None:
    """{"name", "games"} if there's a book for this player, else None."""
    if not username:
        return None
    row = conn.execute("SELECT display_name, games FROM opponent_books WHERE username = ?",
                       (username.lower(),)).fetchone()
    return {"name": row[0], "games": row[1]} if row else None


def book_move(conn: sqlite3.Connection, username: str | None, board: chess.Board,
              rng: random.Random | None = None) -> dict | None:
    """One of `username`'s own moves in this position, picked as often as
    they played it: {"move", "count", "total"}. None when they never reached
    it (or there's no book), so the engine plays instead."""
    if not username:
        return None
    row = conn.execute("SELECT book FROM opponent_books WHERE username = ?",
                       (username.lower(),)).fetchone()
    if row is None:
        return None
    moves = json.loads(row[0]).get(_key(board))
    if not moves:
        return None
    legal = {m: n for m, n in moves.items() if chess.Move.from_uci(m) in board.legal_moves}
    if not legal:
        return None
    ucis = sorted(legal)
    pick = (rng or random).choices(ucis, weights=[legal[u] for u in ucis])[0]
    return {"move": chess.Move.from_uci(pick), "count": legal[pick], "total": sum(legal.values())}
