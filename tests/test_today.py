"""Home's Today panel: streak, today's puzzle, the focus, and the last Update."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from chess_mistake_coach import gamification, today
from chess_mistake_coach.db import open_db, save_game, set_settings
from chess_mistake_coach.web.app import create_app

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def _game(user, n, analysed_at="2026-12-01T10:00:00+00:00"):
    return {"url": f"https://x/{user}/{n}", "username": user, "end_time": 1_700_000_000 + n,
            "date": "2026-12-01", "time_class": "blitz", "my_colour": "white",
            "my_rating": 1500, "opp_rating": 1500, "result": "win", "eco": "C00",
            "moves_played": 40, "opening_moves": 10, "middlegame_moves": 20,
            "endgame_moves": 10}


def _mistake(game, category, severity="blunder"):
    return {"game_url": game["url"], "username": game["username"], "date": game["date"],
            "end_time": game["end_time"], "time_class": "blitz", "my_rating": 1500,
            "my_colour": "white", "move_number": 10, "phase": "middlegame",
            "severity": severity, "cp_loss": 400, "category": category, "played": "a3",
            "best": "e4", "clock_seconds": 30.0, "fen": "8/8/8/8/8/8/8/K6k w - - 0 1"}


def _db(tmp_path):
    path = str(tmp_path / "t.db")
    conn = open_db(path)
    set_settings(conn, primary_user="alice")
    conn.close()
    return path


def _add(path, user, n, categories):
    conn = open_db(path)
    g = _game(user, n)
    save_game(conn, g, [_mistake(g, c) for c in categories], depth=14)
    conn.close()


def test_the_focus_is_the_most_frequent_costly_mistake_in_recent_games(tmp_path, monkeypatch):
    monkeypatch.setattr(today, "RECENT_GAMES", 3)
    path = _db(tmp_path)
    _add(path, "alice", 1, ["hung a pawn"] * 5)                       # too old to count
    _add(path, "alice", 2, ["allowed forced mate", "hung a pawn"])
    _add(path, "alice", 3, ["allowed forced mate"])
    _add(path, "alice", 4, ["allowed forced mate", "left a piece undefended"])
    conn = open_db(path)
    conn.execute("UPDATE mistakes SET severity = 'inaccuracy' WHERE category = 'left a piece undefended'")
    conn.commit()
    f = today.focus(conn, "Alice")
    assert f["category"] == "allowed forced mate" and f["count"] == 3 and f["games"] == 3
    assert f["share"] == 3 / 4 and f["runner_up"] == "hung a pawn"
    assert f["lesson"]                                                # explained in plain words


def test_the_focus_is_remembered_until_the_players_data_changes(tmp_path, monkeypatch):
    path = _db(tmp_path)
    _add(path, "alice", 1, ["hung a pawn"])
    calls = []
    real = today._compute_focus
    monkeypatch.setattr(today, "_compute_focus", lambda c, u: calls.append(u) or real(c, u))
    today._focus_memo.clear()
    conn = open_db(path)
    today.focus(conn, "alice")
    today.focus(conn, "alice")
    assert calls == ["alice"]
    _add(path, "bob", 1, ["hung a pawn"])                             # someone else's games
    today.focus(conn, "alice")
    assert calls == ["alice"]
    _add(path, "alice", 2, ["allowed forced mate"] * 2)               # this player's new games
    assert today.focus(conn, "alice")["category"] == "allowed forced mate"
    assert calls == ["alice", "alice"]
    assert sum(1 for k in today._focus_memo if k[0] == "alice") == 1  # old entry dropped


def test_the_vague_catch_all_is_skipped_for_a_specific_kind(tmp_path):
    path = _db(tmp_path)
    _add(path, "alice", 1, ["positional or planning error"] * 5 + ["hung a pawn"] * 2)
    conn = open_db(path)
    assert today.focus(conn, "alice")["category"] == "hung a pawn"
    path2 = str(tmp_path / "only_vague.db")
    open_db(path2).close()
    _add(path2, "alice", 1, ["positional or planning error"])
    assert today.focus(open_db(path2), "alice")["category"] == "positional or planning error"


def test_no_games_and_no_costly_mistakes(tmp_path):
    path = _db(tmp_path)
    conn = open_db(path)
    assert today.focus(conn, "alice") is None
    save_game(conn, _game("alice", 1), [], depth=14)
    assert today.focus(conn, "alice") == {"games": 1, "category": None}


def test_last_update_counts_what_it_found(tmp_path):
    path = _db(tmp_path)
    _add(path, "alice", 1, ["hung a pawn"])                           # analysed before the run
    conn = open_db(path)
    conn.execute("UPDATE games SET analysed_at = '2026-12-01T00:00:00+00:00'")
    conn.execute("INSERT INTO runs (username, started_at, finished_at, requests_made, "
                 "games_new, depth) VALUES ('alice', '2026-12-10T09:00:00+00:00', "
                 "'2026-12-10T09:05:00+00:00', 3, 2, 14)")
    for n in (2, 3):
        g = _game("alice", n)
        save_game(conn, g, [_mistake(g, "hung a pawn"),
                            _mistake(g, "allowed forced mate", "mistake"),
                            _mistake(g, "left a piece undefended", "inaccuracy")], depth=14)
    conn.execute("UPDATE games SET analysed_at = '2026-12-10T09:02:00+00:00' "
                 "WHERE url != 'https://x/alice/1'")
    conn.commit()
    u = today.last_update(conn, "alice")
    assert u == {"when": "2026-12-10T09:05:00+00:00", "games_new": 2, "costly": 4, "blunders": 2}
    assert today.last_update(conn, "bob") is None


def test_ago():
    assert today.ago("2026-12-16T08:00:00+00:00", NOW) == "today"
    assert today.ago("2026-12-15T08:00:00+00:00", NOW) == "yesterday"
    assert today.ago("2026-12-11T08:00:00+00:00", NOW) == "5 days ago"


def test_home_shows_today(tmp_path):
    path = _db(tmp_path)
    _add(path, "alice", 1, ["hung a pawn", "hung a pawn"])
    conn = open_db(path)
    conn.execute("INSERT INTO puzzles (puzzle_id, fen, moves, rating, themes) "
                 "VALUES ('p1', 'f', 'a1a2 a2a3', 900, ' fork ')")
    conn.execute("INSERT INTO runs (username, started_at, finished_at, requests_made, "
                 "games_new, depth) VALUES ('alice', '2026-12-10T09:00:00+00:00', "
                 "'2026-12-10T09:05:00+00:00', 1, 0, 14)")
    conn.commit()
    gamification.record_activity(conn, "alice")
    conn.close()
    page = TestClient(create_app(path)).get("/").text
    assert "1 day" in page and "practised today" in page
    assert "Not solved yet" in page and 'href="/puzzles/daily?users=alice"' in page
    assert "Hung a pawn" in page and "2 times, 100% of your costly mistakes" in page
    assert 'href="/practice?users=alice&category=hung%20a%20pawn"' in page
    assert "no new games. Press Update after you've played." in page


def test_home_before_any_analysis_or_puzzles(tmp_path):
    page = TestClient(create_app(_db(tmp_path))).get("/").text
    assert "0 days" in page and "to start one" in page
    assert "Import the puzzle library" in page
    assert "appears once your games are analysed" in page
    assert "Last Update" not in page


def test_warming_never_raises(tmp_path):
    today.warm(str(tmp_path / "missing" / "x.db"), "alice")
    today.warm(str(tmp_path / "x.db"), None)
