"""
What the Home page says about today: your streak, today's puzzle, the one
kind of mistake to work on, and what the last Update found.

Everything here is a quick read except the focus (most frequent costly
mistake in your recent games), which scans the player's mistakes: about
0.7 s on a 50,000-game history. It's remembered until that player's data
changes (new mistakes or games), so Home stays instant between Updates.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone

from . import gamification
from .coaching import explain
from .reports import SERIOUS

RECENT_GAMES = 100
# The catch-all for errors no specific test explains. Too vague to practise
# on purpose, so the focus picks the most frequent specific kind instead.
VAGUE = {"positional or planning error"}

_focus_memo: dict[tuple, dict | None] = {}
_memo_lock = threading.Lock()


def _focus_key(conn: sqlite3.Connection, user: str) -> tuple:
    games = conn.execute("SELECT COUNT(*), MAX(end_time) FROM games WHERE username = ?",
                         (user,)).fetchone()
    newest_mistake = conn.execute("SELECT MAX(id) FROM mistakes WHERE username = ?",
                                  (user,)).fetchone()[0]
    return (user, *games, newest_mistake)


def focus(conn: sqlite3.Connection, user: str) -> dict | None:
    """The most frequent costly mistake in this player's last RECENT_GAMES
    games, with how often it happened and what it means. None without games."""
    user = user.lower()
    key = _focus_key(conn, user)
    with _memo_lock:
        if key in _focus_memo:
            return _focus_memo[key]
    result = _compute_focus(conn, user)
    with _memo_lock:
        for old in [k for k in _focus_memo if k[0] == user]:
            del _focus_memo[old]
        _focus_memo[key] = result
    return result


def _compute_focus(conn: sqlite3.Connection, user: str) -> dict | None:
    recent = conn.execute(
        "SELECT COUNT(*), MIN(end_time) FROM (SELECT end_time FROM games WHERE username = ? "
        "ORDER BY end_time DESC LIMIT ?)", (user, RECENT_GAMES)).fetchone()
    games, since = recent
    if not games:
        return None
    rows = conn.execute(
        f"SELECT category, COUNT(*) FROM mistakes WHERE username = ? AND end_time >= ? "
        f"AND severity IN ({','.join('?' * len(SERIOUS))}) GROUP BY category "
        f"ORDER BY 2 DESC, 1", (user, since, *SERIOUS)).fetchall()
    rows = [r for r in rows if r[0] not in VAGUE] or rows
    if not rows:
        return {"games": games, "category": None}
    total = conn.execute(
        f"SELECT COUNT(*) FROM mistakes WHERE username = ? AND end_time >= ? "
        f"AND severity IN ({','.join('?' * len(SERIOUS))})", (user, since, *SERIOUS)).fetchone()[0]
    (category, count), runner_up = rows[0], (rows[1] if len(rows) > 1 else None)
    return {"games": games, "category": category, "count": count,
            "share": count / total if total else 0, "lesson": explain(category),
            "runner_up": runner_up[0] if runner_up else None}


def last_update(conn: sqlite3.Connection, user: str) -> dict | None:
    """What the most recent Update for this player found."""
    user = user.lower()
    run = conn.execute("SELECT started_at, finished_at, games_new FROM runs "
                       "WHERE username = ? ORDER BY id DESC LIMIT 1", (user,)).fetchone()
    if run is None:
        return None
    found = conn.execute(
        f"SELECT COUNT(*), COALESCE(SUM(m.severity = 'blunder'), 0) FROM mistakes m "
        f"JOIN games g ON g.url = m.game_url AND g.username = m.username "
        f"WHERE g.username = ? AND g.analysed_at >= ? "
        f"AND m.severity IN ({','.join('?' * len(SERIOUS))})",
        (user, run[0], *SERIOUS)).fetchone()
    return {"when": run[1] or run[0], "games_new": run[2] or 0,
            "costly": found[0], "blunders": found[1]}


def ago(iso: str, now: datetime | None = None) -> str:
    """'today', 'yesterday', '5 days ago' for an ISO timestamp."""
    then = datetime.fromisoformat(iso)
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    days = (now.astimezone().date() - then.astimezone().date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def todays_coaching(conn: sqlite3.Connection, user: str) -> dict:
    has_puzzles = conn.execute("SELECT 1 FROM puzzles LIMIT 1").fetchone() is not None
    update = last_update(conn, user)
    return {
        "streak": gamification.get_streak(conn, user),
        "daily": {"available": has_puzzles,
                  "solved": has_puzzles and gamification.daily_solved(conn, user)},
        "focus": focus(conn, user),
        # Not "update": in a template that would find the dict's own update() method.
        "last_update": update,
        "last_update_ago": ago(update["when"]) if update else None,
    }


def warm(db_path: str, user: str | None) -> None:
    """Work out the focus ahead of the first visit (at start-up). Never raises."""
    if not user:
        return
    try:
        conn = sqlite3.connect(db_path)
        try:
            focus(conn, user)
        finally:
            conn.close()
    except Exception:
        pass


def daily_practice(conn: sqlite3.Connection, user: str) -> dict:
    """Today's few practice positions (practice_schedule.daily_positions),
    chosen from your focus first, then what you get wrong more often lately."""
    from .dashboard_insights import recent_trend
    from .practice_schedule import daily_positions
    user = user.lower()
    found = focus(conn, user) or {}
    trend = recent_trend(conn, user) or {}
    priorities = [found.get("category"), *(t["category"] for t in trend.get("worse", []))]
    return daily_positions(conn, user, priorities)
