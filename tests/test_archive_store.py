"""Chess.com downloads are stored compressed, and older plain-text rows still work."""

import json
import os
from unittest.mock import MagicMock, patch

import chess
import chess.pgn

from chess_mistake_coach import archive_store
from chess_mistake_coach.analysis import backfill_clock_moves
from chess_mistake_coach.archive_store import (
    compress_stored_archives, pack_games, shrink_database_once, unpack_games)
from chess_mistake_coach.chesscom import ChessComClient
from chess_mistake_coach.db import open_db, save_game

URL = "https://api.chess.com/pub/player/alice/games/2024/01"


def _chesscom_game(i, user="alice"):
    game = chess.pgn.Game()
    game.headers.update({"White": user, "Black": "bob"})
    node = game
    for uci, clk in (("e2e4", "0:02:59"), ("e7e5", "0:02:58"), ("g1f3", "0:00:20")):
        node = node.add_variation(chess.Move.from_uci(uci))
        node.comment = f"[%clk {clk}]"
    return {"url": f"https://www.chess.com/game/live/{i}", "pgn": str(game),
            "end_time": 1_704_100_000 + i, "time_class": "blitz",
            "white": {"username": user, "rating": 1500, "result": "win"},
            "black": {"username": "bob", "rating": 1500, "result": "resigned"}}


def _store_plain_text(conn, url, games, user="alice", month="2024-01"):
    """How versions before compression stored a month."""
    with conn:
        conn.execute("INSERT INTO archives (url, username, month, body, game_count, complete) "
                     "VALUES (?, ?, ?, ?, ?, 1)", (url, user, month, json.dumps(games), len(games)))


def test_pack_and_unpack_round_trip_and_old_rows_still_read():
    games = [_chesscom_game(i) for i in range(5)]
    packed = pack_games(games)
    assert isinstance(packed, bytes)
    assert len(packed) < len(json.dumps(games))
    assert unpack_games(packed) == games
    assert unpack_games(json.dumps(games)) == games   # stored by an earlier version
    assert unpack_games(None) == []


def test_a_fetched_month_is_stored_compressed_and_read_back_without_the_network(tmp_path):
    conn = open_db(str(tmp_path / "a.db"))
    client = ChessComClient("me@example.com", conn, pause=0)
    games = [_chesscom_game(i) for i in range(3)]
    response = MagicMock(status_code=200, headers={"ETag": "x"})
    response.json.return_value = {"games": games}
    with patch("chess_mistake_coach.chesscom.requests.get", return_value=response) as get:
        assert client.month(URL, "alice", current_month="2026-12") == games
    assert get.call_count == 1
    assert conn.execute("SELECT typeof(body) FROM archives").fetchone()[0] == "blob"

    with patch("chess_mistake_coach.chesscom.requests.get") as get:
        assert client.month(URL, "alice", current_month="2026-12") == games
    get.assert_not_called()


def test_a_plain_text_month_from_an_earlier_version_is_still_served(tmp_path):
    conn = open_db(str(tmp_path / "a.db"))
    games = [_chesscom_game(i) for i in range(2)]
    _store_plain_text(conn, URL, games)
    client = ChessComClient("me@example.com", conn, pause=0)
    with patch("chess_mistake_coach.chesscom.requests.get") as get:
        assert client.month(URL, "alice", current_month="2026-12") == games
    get.assert_not_called()


def test_compressing_old_rows_keeps_every_game_and_runs_once(tmp_path):
    conn = open_db(str(tmp_path / "a.db"))
    games = [_chesscom_game(i) for i in range(40)]
    _store_plain_text(conn, URL, games)
    _store_plain_text(conn, URL.replace("01", "02"), games[:3], month="2024-02")

    months, saved = compress_stored_archives(conn)
    assert months == 2 and saved > 0
    assert {r[0] for r in conn.execute("SELECT typeof(body) FROM archives")} == {"blob"}
    assert unpack_games(conn.execute("SELECT body FROM archives WHERE url = ?",
                                     (URL,)).fetchone()[0]) == games
    assert compress_stored_archives(conn) == (0, 0)


def test_counting_work_reads_compressed_and_plain_rows_alike(tmp_path):
    conn = open_db(str(tmp_path / "a.db"))
    plain, packed = _chesscom_game(1), _chesscom_game(2)
    _store_plain_text(conn, URL, [plain])
    with conn:
        conn.execute("INSERT INTO archives (url, username, month, body, game_count, complete) "
                     "VALUES (?, 'alice', '2024-02', ?, 1, 1)", (URL + "x", pack_games([packed])))
    for g in (plain, packed):
        save_game(conn, {"url": g["url"], "username": "alice", "end_time": g["end_time"],
                         "date": "2024-01-01", "time_class": "blitz", "my_colour": "white",
                         "my_rating": 1500, "opp_rating": 1500, "result": "win", "eco": "C20",
                         "moves_played": 2, "opening_moves": 2, "middlegame_moves": 0,
                         "endgame_moves": 0}, [], depth=14)
    assert backfill_clock_moves(conn, "alice") == 2


def test_the_first_start_compresses_and_compacts_the_file(tmp_path, monkeypatch):
    db = str(tmp_path / "a.db")
    conn = open_db(db)
    games = [_chesscom_game(i) for i in range(300)]
    for m in range(1, 7):
        _store_plain_text(conn, f"{URL[:-2]}{m:02d}", games, month=f"2024-{m:02d}")
    conn.close()
    monkeypatch.setattr(archive_store, "COMPACT_MIN_BYTES", 0)

    result = shrink_database_once(db)
    assert result["months"] == 6 and result["compacted"]
    assert result["size_after"] < result["size_before"] / 2
    assert os.path.getsize(db) == result["size_after"]
    assert shrink_database_once(db) is None   # nothing left to do

    conn = open_db(db)
    assert all(unpack_games(b) == games for (b,) in conn.execute("SELECT body FROM archives"))


def test_shrinking_never_stops_the_app_from_starting(tmp_path):
    assert shrink_database_once(str(tmp_path / "missing.db")) is None
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database")
    assert shrink_database_once(str(broken)) is None
