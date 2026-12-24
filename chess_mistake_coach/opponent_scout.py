"""
Scouting any Chess.com player before a game: what their recent games say
about them, read from Chess.com's downloads alone.

No Stockfish, so it's quick: the openings they play, how their games end,
how they handle the clock, and a few tips drawn from that. The player is not
added to the ones you track, but their downloads are kept like anyone's, so
scouting them again only asks Chess.com for the current month.
"""

from __future__ import annotations

import io
import logging
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone

import chess
import chess.pgn

from .archive_store import unpack_games
from .chesscom import ChessComClient
from .dashboard_insights import first_moves, material_for, scouting

logger = logging.getLogger(__name__)

RECENT_MONTHS = 3     # months with games, newest first ...
ENOUGH_GAMES = 40     # ... or more, until there are this many games ...
MAX_MONTHS = 12       # ... but never further back than this
DRAWS = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}
LOW_CLOCK_SECONDS = 30  # "low" is under this, or under a tenth of the starting time if less
NEXT_GAME_SECONDS = 3600  # a game started within the hour counts as "right after"

# Chess.com usernames: letters, digits, underscores and hyphens. Checked
# before the name goes into a Chess.com address.
USERNAME = re.compile(r"^[A-Za-z0-9_-]{2,30}$")

_CLOCK = re.compile(r"\[%clk (\d+):(\d+):(\d+(?:\.\d+)?)\]")


def download_recent(client: ChessComClient, username: str) -> list[dict]:
    """Their standard-chess games from the last few months they played."""
    current = datetime.now(timezone.utc).strftime("%Y-%m")
    games: list[dict] = []
    for n, url in enumerate(reversed(client.archives(username)), 1):
        games.extend(g for g in client.month(url, username, current)
                     if isinstance(g, dict) and g.get("rules") == "chess")
        if (n >= RECENT_MONTHS and len(games) >= ENOUGH_GAMES) or n >= MAX_MONTHS:
            break
    return games


def _start_seconds(time_control: str | None) -> float | None:
    """'180+2' -> 180. None for daily games ('1/86400'), which have no clock to run low."""
    if not time_control or "/" in time_control:
        return None
    try:
        return float(time_control.split("+")[0])
    except ValueError:
        return None


def _lowest_clock(pgn: str, colour: str) -> float | None:
    """The least time one side had left after any of their moves."""
    text = pgn.split("\n\n", 1)[1] if "\n\n" in pgn else pgn
    clocks = [int(h) * 3600 + int(m) * 60 + float(s) for h, m, s in _CLOCK.findall(text)]
    mine = clocks[0::2] if colour == "white" else clocks[1::2]
    return min(mine) if mine else None


def _ahead_at_the_end(pgn: str, colour: str) -> bool:
    try:
        board = chess.pgn.read_game(io.StringIO(pgn)).end().board()
    except Exception:
        return False
    return material_for(board, chess.WHITE if colour == "white" else chess.BLACK) > 0


def _pct(part: float, whole: float) -> int:
    return round(100 * part / whole) if whole else 0


def scout_report(games: list[dict], username: str, you: str | None = None,
                 your_ratings: dict[str, int] | None = None, your_first: str | None = None) -> dict:
    """Everything the Scout page shows about `username`, from their games."""
    username = username.lower()
    rows = []
    for g in games:
        white, black = g.get("white") or {}, g.get("black") or {}
        if str(white.get("username", "")).lower() == username:
            colour, them, opp = "white", white, black
        elif str(black.get("username", "")).lower() == username:
            colour, them, opp = "black", black, white
        else:
            continue
        code = them.get("result", "")
        outcome = "win" if code == "win" else "draw" if code in DRAWS else "loss"
        rows.append({"colour": colour, "outcome": outcome, "code": code,
                     "end": g.get("end_time", 0), "tc": g.get("time_class") or "?",
                     "rating": them.get("rating"), "opp": str(opp.get("username", "")).lower(),
                     "start": _start_seconds(g.get("time_control")), "pgn": g.get("pgn") or ""})
    rows.sort(key=lambda r: r["end"])
    if not rows:
        return {"username": username, "games": 0}

    def date(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")

    by_tc: dict = {}
    for r in rows:
        entry = by_tc.setdefault(r["tc"], {"tc": r["tc"], "games": 0, "rating": None})
        entry["games"] += 1
        entry["rating"] = r["rating"] or entry["rating"]
    time_classes = sorted(by_tc.values(), key=lambda t: -t["games"])

    outcomes = Counter(r["outcome"] for r in rows)
    losses = [r for r in rows if r["outcome"] == "loss"]
    lost_how = Counter(r["code"] for r in losses)

    colours = {c: {"games": 0, "wins": 0, "draws": 0} for c in ("white", "black")}
    for r in rows:
        colours[r["colour"]]["games"] += 1
        colours[r["colour"]]["wins"] += r["outcome"] == "win"
        colours[r["colour"]]["draws"] += r["outcome"] == "draw"

    as_white: dict = defaultdict(lambda: [0, 0])
    as_black: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in rows:
        moves = first_moves(r["pgn"])
        if len(moves) < 2:
            continue
        won = int(r["outcome"] == "win")
        if r["colour"] == "white":
            as_white[moves[0]][0] += 1
            as_white[moves[0]][1] += won
        else:
            as_black[moves[0]][moves[1]][0] += 1
            as_black[moves[0]][moves[1]][1] += won

    clocked = low = low_lost = 0
    for r in rows:
        if r["start"] is None:
            continue
        lowest = _lowest_clock(r["pgn"], r["colour"])
        if lowest is None:
            continue
        clocked += 1
        if lowest < min(LOW_CLOCK_SECONDS, r["start"] / 10):
            low += 1
            low_lost += r["outcome"] == "loss"

    after_loss = [0, 0]
    for prev, nxt in zip(rows[:-1], rows[1:], strict=True):
        if prev["outcome"] == "loss" and 0 < nxt["end"] - prev["end"] <= NEXT_GAME_SECONDS:
            after_loss[0] += 1
            after_loss[1] += nxt["outcome"] == "win"

    stalemates_ahead = sum(1 for r in rows if r["code"] == "stalemate"
                           and _ahead_at_the_end(r["pgn"], r["colour"]))

    met = [r for r in rows if you and r["opp"] == you.lower()]

    report = {
        "username": username, "games": len(rows), "first": date(rows[0]["end"]),
        "last": date(rows[-1]["end"]), "timeClasses": time_classes,
        "results": {"wins": outcomes["win"], "draws": outcomes["draw"], "losses": outcomes["loss"]},
        "lostHow": {"time": lost_how["timeout"], "mated": lost_how["checkmated"],
                    "resigned": lost_how["resigned"], "abandoned": lost_how["abandoned"]},
        "colours": colours,
        "asWhite": {m: v for m, v in as_white.items()},
        "asBlack": {f: dict(r) for f, r in as_black.items()},
        "clock": {"games": clocked, "low": low, "lowLost": low_lost},
        "afterLoss": after_loss, "stalematesAhead": stalemates_ahead,
        "againstYou": {"games": len(met),
                       # from your side: their losses are your wins
                       "yourWins": sum(r["outcome"] == "loss" for r in met),
                       "draws": sum(r["outcome"] == "draw" for r in met),
                       "yourLosses": sum(r["outcome"] == "win" for r in met)},
    }
    report["tips"] = _tips(report)
    report["practice"] = _practice_lines(report, your_first)
    report["favourite"] = _favourite(time_classes, your_ratings or {})
    return report


def _tips(rep: dict) -> list[dict]:
    """Up to three things to do against them, strongest first."""
    tips = []
    losses = rep["results"]["losses"]
    clock = rep["clock"]
    time_share = rep["lostHow"]["time"] / losses if losses >= 8 else 0
    low_share = clock["low"] / clock["games"] if clock["games"] >= 15 else 0
    if max(time_share, low_share) >= 0.25:
        tips.append((max(time_share, low_share), {
            "title": "Keep it complicated when their clock runs low.",
            "detail": f"They get into time trouble in {_pct(clock['low'], clock['games'])}% of their "
                      f"games, and {_pct(rep['lostHow']['time'], losses)}% of their losses are on time."}))
    mated = rep["lostHow"]["mated"] / losses if losses >= 8 else 0
    if mated >= 0.35:
        tips.append((mated, {
            "title": "Go after the king.",
            "detail": f"{_pct(rep['lostHow']['mated'], losses)}% of their losses end in checkmate "
                      "rather than a resignation."}))
    w, b = rep["colours"]["white"], rep["colours"]["black"]
    if w["games"] >= 15 and b["games"] >= 15:
        score = {c: (v["wins"] + v["draws"] / 2) / v["games"] for c, v in (("white", w), ("black", b))}
        weak, strong = sorted(score, key=score.get)
        if score[strong] - score[weak] >= 0.12:
            tips.append(((score[strong] - score[weak]) * 2, {
                "title": f"They're weaker with {weak.capitalize()}.",
                "detail": f"They score {round(100 * score[weak])}% with {weak.capitalize()}, "
                          f"against {round(100 * score[strong])}% with {strong.capitalize()}."}))
    games_after, wins_after = rep["afterLoss"]
    overall = rep["results"]["wins"] / rep["games"]
    if games_after >= 12 and wins_after / games_after <= overall - 0.10:
        tips.append(((overall - wins_after / games_after) * 2, {
            "title": "Catch them right after a loss.",
            "detail": f"They win {_pct(wins_after, games_after)}% of the games they start within an "
                      f"hour of losing, against {round(100 * overall)}% overall."}))
    if rep["stalematesAhead"] >= 2:
        tips.append((0.3, {
            "title": "Never resign a lost ending against them.",
            "detail": f"{rep['stalematesAhead']} of their games ended in stalemate while they "
                      "were ahead in material."}))
    return [t for _, t in sorted(tips, key=lambda t: -t[0])[:3]]


def _practice_lines(rep: dict, your_first: str | None) -> list[dict]:
    """The positions to practise from against the bot, each ending on your
    move: their usual answer to your first move, and their usual first move."""
    def line(sans, colour):
        board = chess.Board()
        try:
            moves = [board.push_san(s) for s in sans]
        except ValueError:
            return None
        return {"colour": colour, "moves": [m.uci() for m in moves],
                "san": chess.Board().variation_san(moves)}

    lines = []
    replies = rep["asBlack"].get(your_first or "")
    if replies:
        lines.append(line([your_first, max(replies, key=lambda m: replies[m][0])], "white"))
    if rep["asWhite"]:
        lines.append(line([max(rep["asWhite"], key=lambda m: rep["asWhite"][m][0])], "black"))
    return [x for x in lines if x]


def _favourite(time_classes: list[dict], your_ratings: dict[str, int]) -> dict | None:
    """Your rating against theirs, in the time control you both play most."""
    for t in time_classes:
        if t["rating"] and your_ratings.get(t["tc"]):
            return {"tc": t["tc"], "yours": your_ratings[t["tc"]], "theirs": t["rating"]}
    return None


RECENT_OPPONENTS = 12


def recent_opponents(conn: sqlite3.Connection, you: str | None,
                     limit: int = RECENT_OPPONENTS) -> list[dict]:
    """The people you played last, newest first, once each, from your own
    stored downloads (no network): one click on Scout to look them up."""
    if not you:
        return []
    you = you.lower()
    seen: dict[str, dict] = {}
    try:
        for (body,) in conn.execute("SELECT body FROM archives WHERE username = ? "
                                    "ORDER BY month DESC LIMIT 2", (you,)):
            games = [g for g in unpack_games(body) if isinstance(g, dict)]
            for g in sorted(games, key=lambda g: -g.get("end_time", 0)):
                white, black = g.get("white") or {}, g.get("black") or {}
                mine, theirs = (white, black) if str(white.get("username", "")).lower() == you else (black, white)
                name = str(theirs.get("username", ""))
                if not USERNAME.match(name) or name.lower() in seen or name.lower() == you:
                    continue
                code = mine.get("result", "")
                seen[name.lower()] = {
                    "username": name, "timeClass": g.get("time_class"),
                    "result": "win" if code == "win" else "draw" if code in DRAWS else "loss"}
                if len(seen) == limit:
                    return list(seen.values())
    except Exception:  # a damaged download must not break the page
        logger.exception("Could not read %s's stored downloads", you)
    return list(seen.values())


def your_side(conn: sqlite3.Connection, you: str | None) -> tuple[dict[str, int], str | None]:
    """Your latest rating per time control, and the first move you play most
    with White (to say what they answer it with)."""
    if not you:
        return {}, None
    ratings = {r["time_class"]: r["my_rating"] for r in conn.execute("""
        SELECT time_class, my_rating FROM games g WHERE username = ? AND my_rating IS NOT NULL
          AND end_time = (SELECT MAX(end_time) FROM games WHERE username = g.username
                            AND time_class = g.time_class AND my_rating IS NOT NULL)
    """, (you,))}
    mine = scouting(conn, [you]).get(you, {}).get("asWhite", {})
    first = max(mine, key=lambda m: mine[m][0]) if mine else None
    return ratings, first
