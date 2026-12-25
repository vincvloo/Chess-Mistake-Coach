"""A bot that plays like a scouted opponent, today's practice, and keeping bot
games' mistakes for Practice (but out of every statistic). No real engine or
Chess.com: both are faked where needed."""

import contextlib
import random
from datetime import datetime, timedelta, timezone

import chess
from fastapi.testclient import TestClient

from chess_mistake_coach import opponent_scout
from chess_mistake_coach.db import open_db, save_game, set_settings
from chess_mistake_coach.html_export import build_dashboard_data
from chess_mistake_coach.opponent_book import book_info, book_move, build_book, save_book
from chess_mistake_coach.practice_schedule import DAILY_POSITIONS, daily_positions, practice_session
from chess_mistake_coach.web.api.play import save_bot_mistakes
from chess_mistake_coach.web.app import create_app

T0 = 1_780_000_000
START = chess.STARTING_FEN


def _played(n, rival_colour, moves):
    """A Chess.com game record in which "Rival" plays `rival_colour`."""
    rival = {"username": "Rival", "rating": 1700, "result": "win"}
    other = {"username": "someone", "rating": 1600, "result": "resigned"}
    text = " ".join((f"{i // 2 + 1}. " if i % 2 == 0 else "") + m + " {[%clk 0:02:50]}"
                    for i, m in enumerate(moves))
    return {"url": f"https://www.chess.com/game/live/{n}", "rules": "chess", "time_class": "blitz",
            "time_control": "180", "end_time": T0 + n,
            "white": rival if rival_colour == "white" else other,
            "black": other if rival_colour == "white" else rival,
            "pgn": f'[Event "Live Chess"]\n\n{text} 1-0\n'}


GAMES = ([_played(n, "black", ["e4", "c5", "Nf3", "d6"]) for n in range(3)]
         + [_played(3, "black", ["e4", "e5"])]
         + [_played(4, "white", ["d4", "d5", "c4"])])


# ---- the opponent's own moves -------------------------------------------------------

def test_their_book_counts_only_their_own_moves():
    book, read = build_book(GAMES, "rival")
    assert read == 5
    after_e4 = chess.Board()
    after_e4.push_san("e4")
    assert book[after_e4.epd()] == {"c7c5": 3, "e7e5": 1}       # their answers to 1.e4
    assert book[chess.Board().epd()] == {"d2d4": 1}             # their first move as White
    after_e4.push_san("c5")
    assert after_e4.epd() not in book                            # the other side's moves aren't theirs


def test_the_bot_picks_their_moves_as_often_as_they_played_them(tmp_path):
    conn = open_db(str(tmp_path / "b.db"))
    save_book(conn, "Rival", *build_book(GAMES, "rival"))
    assert book_info(conn, "RIVAL") == {"name": "Rival", "games": 5}
    board = chess.Board()
    board.push_san("e4")
    rng = random.Random(1)
    picks = [book_move(conn, "rival", board, rng)["move"].uci() for _ in range(400)]
    assert set(picks) == {"c7c5", "e7e5"} and 0.6 < picks.count("c7c5") / 400 < 0.9
    first = book_move(conn, "rival", board, rng)
    assert first["total"] == 4
    board.push_san("a5")                                         # somewhere they never went
    assert book_move(conn, "rival", board) is None
    assert book_move(conn, "nobody", chess.Board()) is None and book_info(conn, None) is None


def test_scouting_saves_their_moves_for_the_bot(tmp_path, monkeypatch):
    path = str(tmp_path / "s.db")
    conn = open_db(path)
    set_settings(conn, primary_user="me", email="me@example.test")
    conn.close()
    monkeypatch.setattr(opponent_scout, "download_recent", lambda client, username: GAMES)
    client = TestClient(create_app(path))
    assert client.post("/api/scout", json={"username": "Rival"}).json()["bookGames"] == 5
    page = client.get("/play", params={"vs": "rival", "elo": "1700"}).text
    assert 'id="bookCheckbox"' in page and "their own moves from 5 games" in page
    assert 'value="1700"' in page                                # their rating, as the difficulty
    assert 'id="bookCheckbox"' not in client.get("/play").text


def test_the_bot_plays_their_move_then_the_engine(tmp_path, monkeypatch):
    path = str(tmp_path / "p.db")
    conn = open_db(path)
    save_book(conn, "Rival", *build_book([_played(0, "black", ["e4", "c5"])], "rival"))
    conn.close()
    client = TestClient(create_app(path))
    r = client.post("/api/play/move", json={"fen": START, "from": "e2", "to": "e4", "vs": "Rival"}).json()
    assert r["botMove"] == "c7c5" and r["botSan"] == "c5" and r["book"] == {"count": 1, "total": 1}

    engine_moves = []

    def fake_engine_reply(request, board, *args):
        engine_moves.append(board.fen())
        return chess.Move.from_uci("g8f6"), None
    monkeypatch.setattr("chess_mistake_coach.web.api.play._bot_reply", fake_engine_reply)
    r = client.post("/api/play/move", json={"fen": r["fen"], "from": "g1", "to": "f3", "vs": "Rival"}).json()
    assert r["botMove"] == "g8f6" and r["book"] is None and len(engine_moves) == 1


# ---- bot games' mistakes, for Practice only ------------------------------------------------

FEN_AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def _bot_mistake(move_number=1, severity="blunder", category="hung a pawn"):
    return {"move_number": move_number, "phase": "opening", "severity": severity, "cp_loss": 400,
            "category": category, "played": "f6", "best": "e5", "fen": FEN_AFTER_E4}


def _with_a_real_game(path):
    conn = open_db(path)
    set_settings(conn, primary_user="me")
    save_game(conn, {"url": "u1", "username": "me", "end_time": T0, "date": "2026-06-01",
                     "time_class": "blitz", "my_colour": "black", "my_rating": 1500,
                     "opp_rating": 1500, "result": "win", "eco": "C20", "moves_played": 40,
                     "opening_moves": 10, "middlegame_moves": 20, "endgame_moves": 10},
              [{"game_url": "u1", "username": "me", "date": "2026-06-01", "end_time": T0,
                "time_class": "blitz", "my_rating": 1500, "my_colour": "black", "move_number": 1,
                "phase": "opening", "severity": "mistake", "cp_loss": 200, "category": "slow development",
                "played": "a6", "best": "e5", "clock_seconds": 100.0, "fen": FEN_AFTER_E4}], depth=14)
    return conn


def test_bot_mistakes_reach_practice_but_no_statistic(tmp_path):
    path = str(tmp_path / "m.db")
    conn = _with_a_real_game(path)
    before = build_dashboard_data(conn, ["me"])
    conn.close()

    added = save_bot_mistakes(path, "me", [_bot_mistake(), _bot_mistake(severity="inaccuracy")],
                              "black", "Stockfish at 1500")
    assert added == 1                                            # serious ones only
    assert save_bot_mistakes(path, "me", [_bot_mistake()], "black", "Stockfish at 1500") == 0  # not twice

    conn = open_db(path)
    after = build_dashboard_data(conn, ["me"])
    for d in (before, after):
        d["meta"].pop("generated", None)
    assert before == after                                       # the dashboard doesn't see it
    queue = practice_session(conn, "me")
    bot = [r for r in queue if r["source"] == "bot"]
    assert len(queue) == 2 and len(bot) == 1 and bot[0]["id"] < 0
    conn.close()

    client = TestClient(create_app(path))
    page = client.get(f"/practice/{bot[0]['id']}", params={"users": "me"}).text
    assert "from your game against Stockfish at 1500" in page and "View game" not in page
    hint = client.get(f"/api/practice/{bot[0]['id']}/hint").json()
    assert hint == {"square": "e7", "piece": "pawn"}


def test_a_finished_bot_game_is_kept_for_practice(tmp_path, monkeypatch):
    path = str(tmp_path / "a.db")
    _with_a_real_game(path).close()
    engine = tmp_path / "fake-stockfish"
    engine.touch()
    monkeypatch.setattr("chess.engine.SimpleEngine.popen_uci",
                        lambda *a, **k: contextlib.nullcontext(object()))
    monkeypatch.setattr("chess_mistake_coach.web.api.play.analyse_bot_game",
                        lambda moves, me, eng, depth, min_loss: [
                            _bot_mistake(move_number=1, category="opening move played for you"),
                            {**_bot_mistake(move_number=2), "fen": "x", "played": "Qh4"}])
    client = TestClient(create_app(path, engine_path=str(engine)))
    body = client.post("/api/play/analyze", json={
        "moves": ["e2e4", "e7e5", "g1f3", "d8h4"], "colour": "black", "user": "me",
        "fromPly": 2, "vs": "Rival", "takebacks": 1}).json()
    # Your first move was played for you (the opponent's opening): not judged.
    assert [m["move_number"] for m in body["mistakes"]] == [2]
    assert body["savedForPractice"] == 1
    conn = open_db(path)
    row = conn.execute("SELECT opponent, played FROM bot_mistakes").fetchone()
    assert tuple(row) == ("a bot playing like Rival", "Qh4")


# ---- today's practice ------------------------------------------------------------------

def _many(path, n=8):
    conn = open_db(path)
    set_settings(conn, primary_user="me")
    cats = ["alpha", "beta", "gamma"]
    for i in range(n):
        url = f"g{i}"
        save_game(conn, {"url": url, "username": "me", "end_time": T0 + i, "date": "2026-06-01",
                         "time_class": "blitz", "my_colour": "black", "my_rating": 1500,
                         "opp_rating": 1500, "result": "win", "eco": "C20", "moves_played": 40,
                         "opening_moves": 10, "middlegame_moves": 20, "endgame_moves": 10},
                  [{"game_url": url, "username": "me", "date": "2026-06-01", "end_time": T0 + i,
                    "time_class": "blitz", "my_rating": 1500, "my_colour": "black", "move_number": 1,
                    "phase": "opening", "severity": "blunder", "cp_loss": 300 + i,
                    "category": cats[i % 3], "played": "a6", "best": "e5", "clock_seconds": 100.0,
                    "fen": FEN_AFTER_E4}], depth=14)
    return conn


def _attempt(conn, mistake_id, verdict="best", when=None):
    conn.execute("INSERT INTO practice_attempts (practicing_user, mistake_id, owner, category, verdict, "
                 "hint_used, created_at) VALUES ('me', ?, 'me', 'x', ?, 0, ?)",
                 (mistake_id, verdict, (when or datetime.now(timezone.utc)).isoformat(timespec="seconds")))
    conn.commit()


def test_todays_five_put_due_reviews_then_your_priorities_first(tmp_path):
    conn = _many(str(tmp_path / "d.db"))
    ids = {r["category"]: r["id"] for r in conn.execute("SELECT id, category FROM mistakes ORDER BY cp_loss")}
    # A failure two days ago: due for review today.
    _attempt(conn, ids["gamma"], "wrong", datetime.now(timezone.utc) - timedelta(days=2))
    today = daily_positions(conn, "me", ["beta"])
    cats = [r["category"] for r in today["rows"]]
    assert today["done"] == 0 and len(cats) == DAILY_POSITIONS
    assert cats[0] == "gamma" and cats[1:3] == ["beta", "beta"]   # due, then your priority


def test_todays_five_stay_the_same_as_you_work_through_them(tmp_path):
    conn = _many(str(tmp_path / "s.db"))
    first = [r["id"] for r in daily_positions(conn, "me", ["alpha"])["rows"]]
    _attempt(conn, first[0], "wrong")
    _attempt(conn, first[1])
    later = daily_positions(conn, "me", ["alpha"])
    assert later["done"] == 2 and [r["id"] for r in later["rows"]] == first[2:]
    for mid in first[2:]:
        _attempt(conn, mid)
    done = daily_positions(conn, "me", ["alpha"])
    assert done == {"rows": [], "done": DAILY_POSITIONS, "total": DAILY_POSITIONS}


def test_home_and_practice_offer_todays_five(tmp_path):
    path = str(tmp_path / "h.db")
    conn = _many(path)
    conn.close()
    client = TestClient(create_app(path))
    home = client.get("/").text
    assert "Today&#39;s practice: 5 positions" in home or "Today's practice: 5 positions" in home
    page = client.get("/practice", params={"users": "me", "daily": "1"}).text
    assert "position 1 of 5" in page and "daily=1" in page

    conn = open_db(path)
    for mid in [r["id"] for r in daily_positions(conn, "me")["rows"]]:
        _attempt(conn, mid)
    conn.close()
    assert "Today's practice is done" in client.get("/practice", params={"users": "me", "daily": "1"}).text
    assert "Today's practice is done" in client.get("/").text
