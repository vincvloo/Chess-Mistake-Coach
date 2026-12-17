"""Spaced repetition in practice mode."""

import re
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from chess_mistake_coach import practice_schedule as ps
from chess_mistake_coach.db import open_db, save_game
from chess_mistake_coach.web.app import create_app

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
T0 = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)
DAY = timedelta(days=1)


def _mistake(user, url, n, cp_loss, category="hung a pawn"):
    return {"game_url": url, "username": user, "date": "2024-01-01", "end_time": 1000 + n,
            "time_class": "blitz", "my_rating": 1500, "my_colour": "white", "move_number": n,
            "phase": "opening", "severity": "blunder", "cp_loss": cp_loss, "category": category,
            "played": "f3", "best": "e4", "clock_seconds": 20.0, "fen": START}


def _db(tmp_path, losses=(500, 400, 300), category="hung a pawn", user="alice"):
    path = str(tmp_path / "p.db")
    conn = open_db(path)
    url = f"https://x/{user}"
    save_game(conn, {"url": url, "username": user, "end_time": 1000, "date": "2024-01-01",
                     "time_class": "blitz", "my_colour": "white", "my_rating": 1500,
                     "opp_rating": 1400, "result": "win", "eco": "C00", "moves_played": 20,
                     "opening_moves": 10, "middlegame_moves": 8, "endgame_moves": 2},
              [_mistake(user, url, i + 1, cp, category) for i, cp in enumerate(losses)],
              depth=14)
    conn.close()
    return path


def _ids(conn, user="alice"):
    """Mistake ids, worst first."""
    return [r[0] for r in conn.execute(
        "SELECT id FROM mistakes WHERE username = ? ORDER BY cp_loss DESC", (user,))]


def _try(conn, mistake_id, when, verdict="best", hint=False, user="alice"):
    conn.execute("INSERT INTO practice_attempts (practicing_user, mistake_id, owner, category, "
                 "verdict, hint_used, created_at) VALUES (?, ?, 'alice', 'hung a pawn', ?, ?, ?)",
                 (user, mistake_id, verdict, int(hint), when.isoformat(timespec="seconds")))
    conn.commit()


def _queue(conn, now, **kw):
    return [r["id"] for r in ps.practice_session(conn, "alice", now=now, **kw)]


def test_solved_first_time_is_mastered_and_leaves_the_queue(tmp_path):
    conn = open_db(_db(tmp_path))
    worst, middle, mild = _ids(conn)
    assert _queue(conn, T0) == [worst, middle, mild]          # never tried: worst first
    _try(conn, worst, T0)
    assert ps.reviews(conn, "alice")[worst].mastered
    assert _queue(conn, T0) == [middle, mild]
    assert _queue(conn, T0 + 365 * DAY) == [middle, mild]     # and stays gone


def test_a_hint_or_a_wrong_move_brings_it_back_tomorrow(tmp_path):
    conn = open_db(_db(tmp_path))
    worst, middle, mild = _ids(conn)
    _try(conn, worst, T0, verdict="mistake")
    _try(conn, middle, T0, hint=True)
    assert _queue(conn, T0 + timedelta(hours=23)) == [mild]
    # Due ones come first, longest-waiting first, then the never-tried.
    assert _queue(conn, T0 + DAY) == [worst, middle, mild]
    assert _queue(conn, T0 + DAY, due_only=True) == [worst, middle]


def test_after_a_miss_it_comes_back_after_1_then_3_then_7_days(tmp_path):
    conn = open_db(_db(tmp_path, losses=(500,)))
    (m,) = _ids(conn)
    _try(conn, m, T0, verdict="mistake")
    t = T0 + DAY
    for wait in (3, 7):
        assert _queue(conn, t) == [m]
        _try(conn, m, t)
        assert _queue(conn, t + (wait * DAY) - timedelta(minutes=1)) == []
        t += wait * DAY
    assert _queue(conn, t) == [m]
    _try(conn, m, t)
    assert ps.reviews(conn, "alice")[m].mastered and _queue(conn, t + 100 * DAY) == []


def test_replaying_the_answer_just_shown_doesnt_count(tmp_path):
    conn = open_db(_db(tmp_path, losses=(500,)))
    (m,) = _ids(conn)
    _try(conn, m, T0, verdict="mistake")
    _try(conn, m, T0 + timedelta(seconds=20))                 # same sitting
    r = ps.reviews(conn, "alice")[m]
    assert r.step == 0 and r.tries == 2 and r.due_at == T0 + DAY


def test_a_miss_at_any_point_starts_over(tmp_path):
    conn = open_db(_db(tmp_path, losses=(500,)))
    (m,) = _ids(conn)
    _try(conn, m, T0)                                         # mastered...
    _try(conn, m, T0 + 30 * DAY, verdict="mistake")           # ...until missed
    r = ps.reviews(conn, "alice")[m]
    assert not r.mastered and r.due_at == T0 + 31 * DAY


def test_one_players_practice_doesnt_affect_another(tmp_path):
    conn = open_db(_db(tmp_path))
    worst = _ids(conn)[0]
    _try(conn, worst, T0, user="bob")
    assert worst in _queue(conn, T0)


def test_category_progress_counts(tmp_path):
    conn = open_db(_db(tmp_path, losses=(500, 400, 300, 200)))
    a, b, c, _d = _ids(conn)
    _try(conn, a, T0)                                         # mastered
    _try(conn, b, T0, verdict="mistake")                      # due tomorrow
    _try(conn, c, T0, verdict="mistake")
    _try(conn, c, T0 + DAY)                                   # waiting 3 days
    (p,) = ps.category_progress(conn, "alice", now=T0 + DAY + timedelta(hours=1))
    assert p == {"category": "hung a pawn", "total": 4, "due": 1, "waiting": 1,
                 "mastered": 1, "new": 1}


def test_other_players_positions_follow_the_same_schedule(tmp_path):
    conn = open_db(_db(tmp_path))
    rows = conn.execute("SELECT * FROM mistakes ORDER BY cp_loss DESC").fetchall()
    _try(conn, rows[0]["id"], T0)
    _try(conn, rows[1]["id"], T0, verdict="mistake")
    assert [r["id"] for r in ps.still_to_practise(conn, "alice", rows, now=T0)] == [rows[2]["id"]]


# ---- the practice page -----------------------------------------------------------------------

def test_the_picker_shows_due_new_and_mastered_and_a_review_button(tmp_path):
    db = _db(tmp_path)
    conn = open_db(db)
    worst, middle, _ = _ids(conn)
    now = datetime.now(timezone.utc)
    _try(conn, worst, now - timedelta(days=2))                # mastered
    _try(conn, middle, now - timedelta(days=2), verdict="mistake")   # due
    conn.close()
    page = TestClient(create_app(db)).get("/practice", params={"users": "alice"}).text
    assert "1</span> position due for review today" in page
    assert "due=1" in page and "Review them" in page
    row = re.search(r"<td>Hung a pawn</td>(.*?)</tr>", page, re.S).group(1)
    cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td>(.*?)</td>", row, re.S)]
    assert cells[:4] == ["3", "1", "1", "1"]                  # positions, due, new, mastered


def test_reviewing_due_positions_then_done_for_today(tmp_path):
    db = _db(tmp_path, losses=(500,))
    conn = open_db(db)
    (m,) = _ids(conn)
    _try(conn, m, datetime.now(timezone.utc) - timedelta(days=2), verdict="mistake")
    conn.close()
    client = TestClient(create_app(db))
    page = client.get("/practice", params={"users": "alice", "due": "1"}).text
    assert "1 left to review" in page and f'"mistakeId": {m}' in page

    conn = open_db(db)
    _try(conn, m, datetime.now(timezone.utc))
    conn.close()
    done = client.get("/practice", params={"users": "alice", "category": "hung a pawn"}).text
    assert "Done for today" in done


def test_a_position_asked_for_by_id_is_shown_even_when_not_due(tmp_path):
    """The dashboard links straight to positions; those always open."""
    db = _db(tmp_path)
    conn = open_db(db)
    worst = _ids(conn)[0]
    _try(conn, worst, datetime.now(timezone.utc))             # mastered
    conn.close()
    r = TestClient(create_app(db)).get(f"/practice/{worst}", params={"users": "alice"})
    assert r.status_code == 200 and f'"mistakeId": {worst}' in r.text


def test_another_players_position_by_id_is_refused_outside_an_extended_session(tmp_path):
    db = _db(tmp_path)
    conn = open_db(db)
    url = "https://x/bob"
    save_game(conn, {"url": url, "username": "bob", "end_time": 1000, "date": "2024-01-01",
                     "time_class": "blitz", "my_colour": "white", "my_rating": 1500,
                     "opp_rating": 1400, "result": "win", "eco": "C00", "moves_played": 20,
                     "opening_moves": 10, "middlegame_moves": 8, "endgame_moves": 2},
              [_mistake("bob", url, 1, 900)], depth=14)
    bobs = _ids(conn, "bob")[0]
    conn.close()
    client = TestClient(create_app(db))
    assert client.get(f"/practice/{bobs}", params={"users": "alice"}).status_code == 404
    ok = client.get(f"/practice/{bobs}", params={"users": "alice", "category": "hung a pawn",
                                                 "extend": "1"})
    assert ok.status_code == 200 and "@bob" in ok.text
