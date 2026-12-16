"""Losses are shown in pawns, not engine units."""

import pytest
from fastapi.testclient import TestClient

from chess_mistake_coach.coaching import pawns_text
from chess_mistake_coach.db import open_db, save_game, set_settings
from chess_mistake_coach.web.app import create_app

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


@pytest.mark.parametrize("cp, words", [
    (0, "almost nothing"), (24, "almost nothing"),
    (25, "about half a pawn"), (74, "about half a pawn"),
    (75, "about 1 pawn"), (100, "about 1 pawn"),
    (125, "about 1.5 pawns"),   # halves round up, like the browser's Math.round
    (150, "about 1.5 pawns"), (747, "about 7.5 pawns"), (999, "about 10 pawns"),
    (1000, "a winning advantage"), (4999, "a winning advantage"),
])
def test_pawns_text(cp, words):
    assert pawns_text(cp) == words


def _db(tmp_path, cp_loss):
    path = str(tmp_path / "w.db")
    conn = open_db(path)
    set_settings(conn, primary_user="alice")
    url = "https://x/g1"
    save_game(conn, {"url": url, "username": "alice", "end_time": 1000, "date": "2024-01-01",
                     "time_class": "blitz", "my_colour": "white", "my_rating": 1500,
                     "opp_rating": 1400, "result": "win", "eco": "C00", "moves_played": 20,
                     "opening_moves": 10, "middlegame_moves": 8, "endgame_moves": 2},
              [{"game_url": url, "username": "alice", "date": "2024-01-01", "end_time": 1000,
                "time_class": "blitz", "my_rating": 1500, "my_colour": "white", "move_number": 1,
                "phase": "opening", "severity": "blunder", "cp_loss": cp_loss,
                "category": "hung a pawn", "played": "f3", "best": "e4", "clock_seconds": 20.0,
                "fen": START}], depth=14)
    conn.close()
    return path


@pytest.mark.parametrize("cp_loss, shown", [(747, "lost about 7.5 pawns"),
                                            (3000, "lost a winning advantage")])
def test_the_practice_header_says_how_much_was_lost_in_pawns(tmp_path, cp_loss, shown):
    r = TestClient(create_app(_db(tmp_path, cp_loss))).get(
        "/practice", params={"users": "alice", "category": "hung a pawn"})
    assert r.status_code == 200
    assert shown in r.text
    assert f"-{cp_loss}cp" not in r.text
    assert f'title="{cp_loss} centipawns (100 = one pawn)"' in r.text   # exact figure on hover


def test_settings_explains_the_unit(tmp_path):
    r = TestClient(create_app(_db(tmp_path, 300))).get("/settings")
    assert "Min loss (cp)" not in r.text
    assert "100 = 1 pawn" in r.text
