"""
The extra facts the dashboard's story needs, beyond the fact tables in
html_export.build_dashboard_data():

- each player's most recent games, in order, with their mistakes, so the page
  can compare the last 20 games with the 20 before and draw the trend in
  groups of 10 games (calendar months give too few points for most players);
- one real position per kind of mistake, with the move played and the better
  one, for the "work on these" cards;
- how games ended, so a comparison can say who loses on time or gets mated;
- a scouting report per player for comparisons: the openings they play,
  read from the stored chess.com downloads, and a few facts about their games.

Practice progress is not here: it changes whenever someone practises, which
the dashboard cache can't see, so the page asks for it on every visit
(practice_progress()).
"""

from __future__ import annotations

import base64
import io
import logging
import os
import re
import sqlite3
from collections import defaultdict

import chess
import chess.pgn

from .archive_store import unpack_games
from .reports import SERIOUS

logger = logging.getLogger(__name__)

# The trend compares the last 20 games with the 20 before and draws up to 8
# groups of 10; 200 games leaves room for a time-control filter to still find
# 40 of them.
RECENT_GAMES = 200
# Openings are read from the most recent games only: what someone plays now.
OPENING_SAMPLE = 500
# "Early" for the scouting report: the first 10 of your own moves.
EARLY_MOVES = 10
STALEMATE_SAMPLE = 60

DRAWN = ("agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient")
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

_PIECES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "static", "pieces")
_PIECE_NAMES = [c + p for c in "wb" for p in "KQRBNP"]


def piece_images() -> dict:
    """The board pieces as data: URLs, so the exported file draws boards with
    no server and no network."""
    out = {}
    for name in _PIECE_NAMES:
        path = os.path.join(_PIECES_DIR, name + ".svg")
        try:
            with open(path, "rb") as f:
                out[name] = "data:image/svg+xml;base64," + base64.b64encode(f.read()).decode("ascii")
        except OSError:
            return {}
    return out


def _placeholders(n: int) -> str:
    return ",".join("?" * n)


def recent_games(conn: sqlite3.Connection, users: list[str], u_ix: dict, tc_ix: dict,
                 ph_ix: dict, sev_ix: dict, cat_ix: dict) -> tuple[dict, list]:
    """Each player's last RECENT_GAMES games, oldest first, as rows of
    [user, time class, moves, opening, middlegame, endgame moves], and every
    mistake in them as [row index, phase, severity, category]."""
    games, errors = [], []
    for user in users:
        rows = conn.execute("""
            SELECT url, time_class, moves_played, opening_moves, middlegame_moves, endgame_moves,
                   end_time
            FROM games WHERE username = ? AND time_class IS NOT NULL
            ORDER BY end_time DESC LIMIT ?
        """, (user, RECENT_GAMES)).fetchall()[::-1]
        index = {}
        for r in rows:
            index[r["url"]] = len(games)
            games.append([u_ix[user], tc_ix[r["time_class"]], r["moves_played"] or 0,
                          r["opening_moves"] or 0, r["middlegame_moves"] or 0,
                          r["endgame_moves"] or 0])
        if not index:
            continue
        urls = list(index)
        # end_time first, so idx_mistakes_time reads only these games' rows.
        since = min(r["end_time"] or 0 for r in rows)
        mistakes = conn.execute(f"""
            SELECT game_url, phase, severity, category FROM mistakes
            WHERE username = ? AND end_time >= ? AND phase IS NOT NULL
                  AND game_url IN ({_placeholders(len(urls))})
        """, [user, since, *urls]).fetchall()
        for m in mistakes:
            if m["phase"] in ph_ix and m["severity"] in sev_ix and m["category"] in cat_ix:
                errors.append([index[m["game_url"]], ph_ix[m["phase"]], sev_ix[m["severity"]],
                               cat_ix[m["category"]]])
    errors.sort()
    return {"dims": ["user", "tc"], "measures": ["moves", "opening", "middlegame", "endgame"],
            "data": games}, errors


# "Lately", as the dashboard measures it (windowsOf, catTrend and directionOf
# in dashboard_template.html): your last TREND_WINDOW games against the
# TREND_WINDOW before, in mistakes per 100 moves. A change counts once it is
# more than TREND_SHARE of the old rate and more than TREND_FLOOR. Change one
# side and change the other, so Achievements and the dashboard agree.
TREND_WINDOW = 20
TREND_MIN_WINDOW = 5
TREND_SHARE = 0.25
TREND_FLOOR = 0.3


def recent_trend(conn: sqlite3.Connection, user: str) -> dict | None:
    """Which kinds of serious mistake you make more or less often lately,
    with the dashboard's default filters (every time control and phase):
    {"games": k, "better": [...], "worse": [...]}, each item
    {"category", "before", "recent"} in mistakes per 100 moves, biggest change
    first. None with too few games to compare."""
    games = conn.execute("""
        SELECT url, moves_played, end_time FROM games WHERE username = ? AND time_class IS NOT NULL
        ORDER BY end_time DESC LIMIT ?
    """, (user, 2 * TREND_WINDOW)).fetchall()
    k = min(TREND_WINDOW, len(games) // 2)
    if k < TREND_MIN_WINDOW:
        return None
    recent, before = games[:k], games[k:2 * k]
    side = {g["url"]: "recent" for g in recent} | {g["url"]: "before" for g in before}
    moves = {"recent": sum(g["moves_played"] or 0 for g in recent),
             "before": sum(g["moves_played"] or 0 for g in before)}
    if not moves["recent"] or not moves["before"]:
        return None
    counts: dict = defaultdict(lambda: {"recent": 0, "before": 0})
    for m in conn.execute(f"""
        SELECT game_url, category FROM mistakes
        WHERE username = ? AND end_time >= ? AND phase IS NOT NULL AND category IS NOT NULL
              AND severity IN ({_placeholders(len(SERIOUS))})
              AND game_url IN ({_placeholders(len(side))})
    """, [user, min(g["end_time"] or 0 for g in games[:2 * k]), *SERIOUS, *side]):
        counts[m["category"]][side[m["game_url"]]] += 1
    better, worse = [], []
    for cat, n in counts.items():
        a = n["before"] / moves["before"] * 100
        b = n["recent"] / moves["recent"] * 100
        tolerance = max(TREND_FLOOR, TREND_SHARE * a)
        item = {"category": cat, "before": a, "recent": b}
        if b - a > tolerance:
            worse.append(item)
        elif a - b > tolerance:
            better.append(item)
    better.sort(key=lambda x: (x["recent"] - x["before"], x["category"]))
    worse.sort(key=lambda x: (x["before"] - x["recent"], x["category"]))
    return {"games": k, "better": better, "worse": worse}


def _arrow(board: chess.Board, san: str) -> list[str] | None:
    try:
        move = board.parse_san(san)
    except ValueError:
        return None
    return [chess.square_name(move.from_square), chess.square_name(move.to_square)]


def example_positions(conn: sqlite3.Connection, users: list[str]) -> dict:
    """{user: {category: position}}: the most recent serious mistake of each
    kind, with the squares of the move played and of the better move."""
    out: dict = {}
    for user in users:
        rows = conn.execute(f"""
            SELECT category, fen, played, best, date, time_class, move_number, phase,
                   cp_loss, my_colour, MAX(end_time * 1000 + move_number) AS latest
            FROM mistakes
            WHERE username = ? AND severity IN ({_placeholders(len(SERIOUS))})
                  AND fen IS NOT NULL AND played IS NOT NULL AND best IS NOT NULL
            GROUP BY category
        """, [user, *SERIOUS]).fetchall()
        for r in rows:
            try:
                board = chess.Board(r["fen"])
            except ValueError:
                continue
            played, best = _arrow(board, r["played"]), _arrow(board, r["best"])
            if not played or not best:
                continue
            out.setdefault(user, {})[r["category"]] = {
                "fen": r["fen"], "played": r["played"], "best": r["best"],
                "playedSquares": played, "bestSquares": best,
                "date": r["date"], "tc": r["time_class"], "move": r["move_number"],
                "phase": r["phase"], "cpLoss": r["cp_loss"],
                "colour": "black" if board.turn == chess.BLACK else "white",
            }
    return out


def result_facts(conn: sqlite3.Connection, users: list[str], u_ix: dict, tc_ix: dict) -> dict:
    """How games ended, per player and time control."""
    rows = conn.execute(f"""
        SELECT username, time_class, COUNT(*) AS games,
               SUM(result = 'win') AS wins,
               SUM(result IN ({_placeholders(len(DRAWN))})) AS draws,
               SUM(result = 'timeout') AS lost_time,
               SUM(result = 'checkmated') AS lost_mated
        FROM games WHERE username IN ({_placeholders(len(users))}) AND time_class IS NOT NULL
        GROUP BY username, time_class
    """, [*DRAWN, *users]).fetchall()
    return {"dims": ["user", "tc"],
            "measures": ["games", "wins", "draws", "lostTime", "lostMated"],
            "data": [[u_ix[r["username"]], tc_ix[r["time_class"]], r["games"], r["wins"] or 0,
                      r["draws"] or 0, r["lost_time"] or 0, r["lost_mated"] or 0]
                     for r in rows]}


_COMMENT = re.compile(r"\{[^}]*\}|\([^)]*\)|\$\d+")
_MOVE_NUMBER = re.compile(r"^\d+\.+$|^\d+\.+")


def first_moves(pgn: str, plies: int = 2) -> list[str]:
    """The first moves of a game, as written (SAN), without reading the whole
    game: chess.com's PGN is headers, a blank line, then the moves."""
    text = pgn.split("\n\n", 1)[1] if "\n\n" in pgn else pgn
    out = []
    for token in _COMMENT.sub(" ", text).split():
        token = _MOVE_NUMBER.sub("", token)
        if not token or token in ("1-0", "0-1", "1/2-1/2", "*"):
            continue
        out.append(token)
        if len(out) == plies:
            break
    return out


def material_for(board: chess.Board, colour: chess.Color) -> int:
    return sum(PIECE_VALUES.get(p.piece_type, 0) * (1 if p.color == colour else -1)
               for p in board.piece_map().values())


def scouting(conn: sqlite3.Connection, users: list[str]) -> dict:
    """{user: report} for a comparison: openings (from the stored downloads),
    stalemates while ahead, and mistakes early in the game against later."""
    out = {}
    for user in users:
        recent = conn.execute("""
            SELECT url, my_colour, result FROM games WHERE username = ?
            ORDER BY end_time DESC LIMIT ?
        """, (user, OPENING_SAMPLE)).fetchall()
        wanted = {r["url"]: r for r in recent}
        # Each stalemate is read move by move to see who was ahead: the most
        # recent ones are plenty (a player with 51,000 games had 243).
        stalemated = {r["url"]: r["my_colour"] for r in conn.execute(
            "SELECT url, my_colour FROM games WHERE username = ? AND result = 'stalemate' "
            "ORDER BY end_time DESC LIMIT ?", (user, STALEMATE_SAMPLE))}
        needed = set(wanted) | set(stalemated)
        pgns: dict[str, str] = {}
        try:
            for (body,) in conn.execute("SELECT body FROM archives WHERE username = ?", (user,)):
                for g in unpack_games(body):
                    if isinstance(g, dict) and g.get("url") in needed and g.get("pgn"):
                        pgns[g["url"]] = g["pgn"]
        except Exception:  # a damaged download must not break the dashboard
            logger.exception("Could not read %s's stored downloads", user)

        as_white: dict = defaultdict(lambda: [0, 0])
        as_black: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
        for url, g in wanted.items():
            moves = first_moves(pgns[url]) if url in pgns else []
            if len(moves) < 2:
                continue
            won = 1 if g["result"] == "win" else 0
            if g["my_colour"] == "white":
                as_white[moves[0]][0] += 1
                as_white[moves[0]][1] += won
            elif g["my_colour"] == "black":
                as_black[moves[0]][moves[1]][0] += 1
                as_black[moves[0]][moves[1]][1] += won

        ahead = 0
        for url, colour in stalemated.items():
            if url not in pgns:
                continue
            try:
                board = chess.pgn.read_game(io.StringIO(pgns[url])).end().board()
            except Exception:
                continue
            me = chess.WHITE if colour == "white" else chess.BLACK
            if material_for(board, me) > 0:
                ahead += 1

        early = conn.execute(f"""
            SELECT
              (SELECT COALESCE(SUM(MIN(moves_played, {EARLY_MOVES})), 0) FROM games
               WHERE username = ?) AS early_moves,
              (SELECT COALESCE(SUM(moves_played), 0) FROM games WHERE username = ?) AS all_moves,
              (SELECT COUNT(*) FROM mistakes WHERE username = ? AND move_number <= {EARLY_MOVES}
                 AND severity IN ({_placeholders(len(SERIOUS))})) AS early_errors,
              (SELECT COUNT(*) FROM mistakes WHERE username = ?
                 AND severity IN ({_placeholders(len(SERIOUS))})) AS all_errors
        """, [user, user, user, *SERIOUS, user, *SERIOUS]).fetchone()

        out[user] = {
            "openingGames": sum(v[0] for v in as_white.values()) + sum(
                n[0] for replies in as_black.values() for n in replies.values()),
            "asWhite": {m: v for m, v in as_white.items()},
            "asBlack": {first: dict(replies) for first, replies in as_black.items()},
            "stalematesAhead": ahead,
            "earlyMoves": early["early_moves"], "earlyErrors": early["early_errors"],
            "laterMoves": early["all_moves"] - early["early_moves"],
            "laterErrors": early["all_errors"] - early["early_errors"],
        }
    return out


def practice_progress(conn: sqlite3.Connection, users: list[str]) -> dict:
    """{user: {category: [mastered, total]}} for the practice bars."""
    from .practice_schedule import category_progress
    out = {}
    for user in users:
        try:
            out[user] = {p["category"]: [p["mastered"], p["total"]]
                         for p in category_progress(conn, user)}
        except sqlite3.Error:
            logger.exception("Could not read %s's practice progress", user)
    return out
