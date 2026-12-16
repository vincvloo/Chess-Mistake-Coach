"""Splitting "positional or planning error" into specific kinds."""

import chess
import pytest

from chess_mistake_coach import analysis
from chess_mistake_coach.analysis import POSITIONAL, classify, positional_kind
from chess_mistake_coach.db import (get_settings, open_db, positional_sort_pending, save_game,
                                    sort_positional_once)

ITALIAN = "r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
CASTLED = "r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQ1RK1 w - - 0 11"
OPENING = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
PAWN_ENDING = "8/5k2/8/3p4/3P4/7P/5K2/8 w - - 0 40"
PASSED = "8/5k2/8/P7/8/8/5K2/8 w - - 0 40"


@pytest.mark.parametrize("fen, played, best, kind", [
    (ITALIAN, "a2a3", "e1g1", "delayed castling"),
    (ITALIAN, "e1f1", "d2d3", "gave up the right to castle"),
    (CASTLED, "g2g4", "c2c3", "weakened your king's pawn cover"),
    (OPENING, "h2h3", "g1f3", "slow development in the opening"),
    (OPENING, "d1h5", "d2d4", "brought the queen out early"),
    (PAWN_ENDING, "h3h4", "f2e3", "didn't activate your king in the endgame"),
    (PASSED, "f2e2", "a5a6", "didn't push a passed pawn"),
    (CASTLED, "c4f7", "c2c3", "traded or captured when you shouldn't have"),
    (CASTLED, "f3h4", "c2c3", "missed a pawn break"),
    (CASTLED, "a2a3", "f3h4", "a pawn move that loosened your position"),
    (CASTLED, "c4b3", "f3h4", "retreated a piece too passively"),
    (CASTLED, "f3g5", "c1e3", POSITIONAL),           # nothing more specific fits
])
def test_each_kind(fen, played, best, kind):
    board = chess.Board(fen)
    assert positional_kind(board, chess.Move.from_uci(played), chess.Move.from_uci(best)) == kind


def test_black_is_handled_the_same_way():
    # Mirror of the pawn-cover case: Black's castled king, ...g5 weakens it.
    board = chess.Board(CASTLED).mirror()
    move = chess.Move.from_uci("g7g5")
    assert positional_kind(board, move, chess.Move.from_uci("c7c6")) == \
        "weakened your king's pawn cover"


def test_the_classifier_uses_them_only_when_no_tactic_explains_the_move():
    board = chess.Board(ITALIAN)
    a3, castle = chess.Move.from_uci("a2a3"), chess.Move.from_uci("e1g1")
    assert classify(board, a3, castle, chess.WHITE, None, 50, -50) == "delayed castling"
    assert classify(board, a3, castle, chess.WHITE, None, 50, -9500) == "allowed forced mate"


def _store(conn, rows):
    url = "https://x/g1"
    save_game(conn, {"url": url, "username": "alice", "end_time": 1, "date": "2024-01-01",
                     "time_class": "blitz", "my_colour": "white", "my_rating": 1500,
                     "opp_rating": 1500, "result": "win", "eco": "C50", "moves_played": 40,
                     "opening_moves": 10, "middlegame_moves": 20, "endgame_moves": 10},
              [{"game_url": url, "username": "alice", "date": "2024-01-01", "end_time": 1,
                "time_class": "blitz", "my_rating": 1500, "my_colour": "white",
                "move_number": 1, "phase": "middlegame", "severity": "mistake",
                "cp_loss": 150, "category": category, "played": played, "best": best,
                "clock_seconds": None, "fen": fen}
               for fen, played, best, category in rows], depth=14)


def _categories(conn):
    return [r[0] for r in conn.execute("SELECT category FROM mistakes ORDER BY id")]


def test_stored_mistakes_are_sorted_once(tmp_path):
    conn = open_db(str(tmp_path / "a.db"))
    _store(conn, [
        (ITALIAN, "a3", "O-O", POSITIONAL),                       # becomes specific
        (CASTLED, "Ng5", "Be3", POSITIONAL),                      # stays: nothing fits
        (CASTLED, "a3", "Nh4", "hung a pawn"),                    # not touched
        ("not a position", "a3", "O-O", POSITIONAL),              # unreadable: skipped
    ])
    assert positional_sort_pending(conn)
    assert sort_positional_once(conn) == 1
    assert _categories(conn) == ["delayed castling", POSITIONAL, "hung a pawn", POSITIONAL]
    assert get_settings(conn)["positional_kinds_version"] == str(analysis.POSITIONAL_KINDS_VERSION)
    assert not positional_sort_pending(conn)
    assert sort_positional_once(conn) is None


def test_a_new_version_sorts_again(tmp_path, monkeypatch):
    conn = open_db(str(tmp_path / "a.db"))
    sort_positional_once(conn)
    import chess_mistake_coach.db as db
    monkeypatch.setattr(db, "POSITIONAL_KINDS_VERSION", analysis.POSITIONAL_KINDS_VERSION + 1)
    assert db.positional_sort_pending(conn)
