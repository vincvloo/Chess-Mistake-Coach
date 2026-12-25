"""
Spaced repetition for practice mode: which of your past mistakes to show today.

Worked out from the practice history (practice_attempts), so there's nothing
extra to store and old attempts count straight away. For each position you've
tried:

- solved on the first try without a hint: mastered, it leaves the queue;
- failed (a wrong move, or solved only with a hint): it comes back the next day;
- after a failure, solving it again moves it on: back in 3 days, then 7, then
  mastered. A failure at any point starts that over.

Solves on the same sitting as the previous try (within REVIEW_GAP of it) don't
move a position on: replaying the answer you were just shown proves little.

The practice page shows what's due first (longest-waiting first), then
positions never tried, worst first, as before.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .reports import PRACTICE_QUEUE_LIMIT, SERIOUS, _scope

INTERVALS = (timedelta(days=1), timedelta(days=3), timedelta(days=7))
REVIEW_GAP = timedelta(hours=12)
PASSING = ("best", "also_fine")


@dataclass
class Review:
    mistake_id: int
    step: int            # 0 after a failure, +1 per later solve; len(INTERVALS) = mastered
    last: datetime       # the try that set `step`
    tries: int

    @property
    def mastered(self) -> bool:
        return self.step >= len(INTERVALS)

    @property
    def due_at(self) -> datetime | None:
        return None if self.mastered else self.last + INTERVALS[self.step]

    def is_due(self, now: datetime) -> bool:
        return not self.mastered and now >= self.due_at


def _parse(ts: str) -> datetime:
    t = datetime.fromisoformat(ts)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def reviews(conn: sqlite3.Connection, user: str) -> dict[int, Review]:
    """Where each position this player has tried stands, by mistake id."""
    rows = conn.execute(
        "SELECT mistake_id, verdict, hint_used, created_at FROM practice_attempts "
        "WHERE practicing_user = ? ORDER BY created_at, id", (user.lower(),)).fetchall()
    out: dict[int, Review] = {}
    for mistake_id, verdict, hint_used, created_at in rows:
        t = _parse(created_at)
        passed = verdict in PASSING and not hint_used
        r = out.get(mistake_id)
        if r is None:
            out[mistake_id] = Review(mistake_id, len(INTERVALS) if passed else 0, t, 1)
            continue
        r.tries += 1
        if not passed:
            r.step, r.last = 0, t
        elif t - r.last >= REVIEW_GAP:
            r.step, r.last = min(r.step + 1, len(INTERVALS)), t
    return out


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def due_ids(conn: sqlite3.Connection, user: str, now: datetime | None = None) -> list[int]:
    """Positions due for review, longest-waiting first."""
    now = _now(now)
    due = [r for r in reviews(conn, user).values() if r.is_due(now)]
    return [r.mistake_id for r in sorted(due, key=lambda r: r.due_at)]


def practice_session(conn: sqlite3.Connection, user: str, time_class: str | None = None,
                     phase: str | None = None, category: str | None = None,
                     due_only: bool = False, now: datetime | None = None) -> list[sqlite3.Row]:
    """Today's practice queue for one player's own mistakes: due reviews first,
    then (unless `due_only`) positions never tried, worst first."""
    u = user.lower()
    _, _, where, params = _scope(u, time_class, phase)
    where += f" AND severity IN ({','.join('?' * len(SERIOUS))})"
    params = [*params, *SERIOUS]
    if category:
        where += " AND category = ?"
        params.append(category)

    order = due_ids(conn, u, now)
    rank = {mid: i for i, mid in enumerate(order)}
    due = sorted(conn.execute(
        f"SELECT * FROM practice_positions {where} AND id IN (SELECT value FROM json_each(?))",
        [*params, json.dumps(order)]).fetchall(), key=lambda r: rank[r["id"]])
    due = due[:PRACTICE_QUEUE_LIMIT]
    if due_only or len(due) >= PRACTICE_QUEUE_LIMIT:
        return due
    new = conn.execute(
        f"SELECT * FROM practice_positions {where} AND id NOT IN "
        f"(SELECT mistake_id FROM practice_attempts WHERE practicing_user = ?) "
        f"ORDER BY cp_loss DESC, end_time DESC, id DESC LIMIT ?",
        [*params, u, PRACTICE_QUEUE_LIMIT - len(due)]).fetchall()
    return due + new


def still_to_practise(conn: sqlite3.Connection, user: str, rows: list[sqlite3.Row],
                      now: datetime | None = None) -> list[sqlite3.Row]:
    """Of `rows` (e.g. other players' mistakes), those this player hasn't tried
    or that are due again: mastered and waiting ones are left out."""
    now = _now(now)
    state = reviews(conn, user)
    return [r for r in rows if r["id"] not in state or state[r["id"]].is_due(now)]


def category_progress(conn: sqlite3.Connection, user: str, time_class: str | None = None,
                      phase: str | None = None, now: datetime | None = None) -> list[dict]:
    """Per category of this player's serious mistakes: how many there are, how
    many are due for review, never tried, waiting for a later day, and mastered.
    Most common categories first."""
    now = _now(now)
    u = user.lower()
    _, _, where, params = _scope(u, time_class, phase)
    where += f" AND severity IN ({','.join('?' * len(SERIOUS))})"
    params = [*params, *SERIOUS]
    totals = conn.execute(
        f"SELECT category, COUNT(*) FROM practice_positions {where} GROUP BY category", params).fetchall()

    state = reviews(conn, u)
    progress = {cat: {"category": cat, "total": n, "due": 0, "waiting": 0, "mastered": 0}
                for cat, n in totals}
    tried = conn.execute(
        f"SELECT id, category FROM practice_positions {where} AND id IN (SELECT value FROM json_each(?))",
        [*params, json.dumps(list(state))]).fetchall()
    for mid, cat in tried:
        r = state[mid]
        key = "mastered" if r.mastered else "due" if r.is_due(now) else "waiting"
        progress[cat][key] += 1
    for p in progress.values():
        p["new"] = p["total"] - p["due"] - p["waiting"] - p["mastered"]
    return sorted(progress.values(), key=lambda p: (-p["total"], p["category"]))


# ---- today's practice: a few positions a day -------------------------------------------

DAILY_POSITIONS = 5


def tried_today(conn: sqlite3.Connection, user: str) -> list[int]:
    """The positions this player tried today (local time), first try first."""
    return [r[0] for r in conn.execute(
        "SELECT mistake_id FROM practice_attempts "
        "WHERE practicing_user = ? AND date(created_at, 'localtime') = date('now', 'localtime') "
        "GROUP BY mistake_id ORDER BY MIN(created_at), mistake_id", (user.lower(),))]


def daily_positions(conn: sqlite3.Connection, user: str, priorities: list[str] | tuple = (),
                    now: datetime | None = None) -> dict:
    """Today's DAILY_POSITIONS positions, for a few minutes' practice:
    reviews that are due first, then new ones in `priorities` (your focus,
    then what's getting worse lately), then your worst. Positions tried today
    count as done, so the set stays the same all day as you work through it.
    {"rows": still to do, in order, "done": how many done, "total"}."""
    done = tried_today(conn, user)
    skip = set(done)
    need = max(0, DAILY_POSITIONS - len(done))
    picked: list = []

    def take(rows):
        for r in rows:
            if len(picked) >= need:
                return
            if r["id"] not in skip:
                skip.add(r["id"])
                picked.append(r)

    take(practice_session(conn, user, due_only=True, now=now))
    for category in dict.fromkeys(c for c in priorities if c):
        take(practice_session(conn, user, category=category, now=now))
    take(practice_session(conn, user, now=now))
    return {"rows": picked, "done": min(len(done), DAILY_POSITIONS), "total": DAILY_POSITIONS}
