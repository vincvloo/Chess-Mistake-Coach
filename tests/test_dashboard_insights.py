"""The facts behind the dashboard's story: recent games in order, example
positions with their arrows, how games ended, and the scouting report."""

import json

from chess_mistake_coach.archive_store import pack_games
from chess_mistake_coach.dashboard_insights import (
    RECENT_GAMES,
    example_positions,
    first_moves,
    piece_images,
    scouting,
)
from chess_mistake_coach.db import open_db, save_game, set_settings
from chess_mistake_coach.html_export import build_dashboard_data, render_dashboard_html, with_live_facts

AFTER_E4_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"

PGN = """[Event "Live Chess"]
[White "alice"]
[Black "bob"]

1. e4 {[%clk 0:02:59.9]} 1... c6 {[%clk 0:02:58]} 2. d4 {[%clk 0:02:57]} 2... d5 1-0
"""


def _game(url, user, n, result="win", colour="white", tc="blitz", moves=30):
    return {"url": url, "username": user, "end_time": 1_700_000_000 + n * 1000,
            "date": "2026-11-%02d" % (1 + n % 28), "time_class": tc, "my_colour": colour,
            "my_rating": 1000 + n, "opp_rating": 1000, "result": result, "eco": "B10",
            "moves_played": moves, "opening_moves": 10, "middlegame_moves": 15, "endgame_moves": 5}


def _mistake(url, user, n, category, fen=AFTER_E4_E5, played="Nf3", best="Qh5",
             severity="mistake", move=12):
    return {"game_url": url, "username": user, "date": "2026-11-%02d" % (1 + n % 28),
            "end_time": 1_700_000_000 + n * 1000, "time_class": "blitz", "my_rating": 1000,
            "my_colour": "white", "move_number": move, "phase": "middlegame",
            "severity": severity, "cp_loss": 200, "category": category, "played": played,
            "best": best, "clock_seconds": None, "fen": fen}


def _store_archive(conn, user, games):
    conn.execute("INSERT INTO archives (url, username, month, body, game_count, complete) "
                 "VALUES (?, ?, '2026-11', ?, ?, 1)",
                 (f"https://api/{user}/2026/11", user, pack_games(games), len(games)))
    conn.commit()


def test_first_moves_skip_headers_clock_comments_and_move_numbers():
    assert first_moves(PGN) == ["e4", "c6"]
    assert first_moves(PGN, 4) == ["e4", "c6", "d4", "d5"]
    assert first_moves("[Event \"x\"]\n\n1-0") == []


def test_example_positions_give_the_squares_of_both_moves():
    conn = open_db(":memory:")
    save_game(conn, _game("u1", "alice", 1), [_mistake("u1", "alice", 1, "hung a pawn")], depth=10)
    save_game(conn, _game("u2", "alice", 2), [
        _mistake("u2", "alice", 2, "hung a pawn", fen=AFTER_E4, played="e5", best="c5"),
        _mistake("u2", "alice", 2, "missed a fork", fen="not a fen"),
        _mistake("u2", "alice", 2, "left a piece undefended", severity="inaccuracy")], depth=10)
    ex = example_positions(conn, ["alice"])["alice"]
    # The most recent one of each kind; a broken position and small slips are left out.
    assert set(ex) == {"hung a pawn"}
    pos = ex["hung a pawn"]
    assert pos["playedSquares"] == ["e7", "e5"] and pos["bestSquares"] == ["c7", "c5"]
    assert pos["colour"] == "black"


def test_recent_games_are_in_order_capped_and_carry_their_mistakes():
    conn = open_db(":memory:")
    for n in range(RECENT_GAMES + 5):
        save_game(conn, _game(f"g{n}", "alice", n, moves=20 + n),
                  [_mistake(f"g{n}", "alice", n, "hung a pawn")] if n % 2 else [], depth=10)
    data = build_dashboard_data(conn, ["alice"])
    rows = data["recentGames"]["data"]
    assert len(rows) == RECENT_GAMES
    assert [r[2] for r in rows] == [20 + n for n in range(5, RECENT_GAMES + 5)]  # oldest first
    assert len(data["recentErrors"]) == sum(1 for n in range(5, RECENT_GAMES + 5) if n % 2)
    assert all(rows[e[0]][2] % 2 == 1 for e in data["recentErrors"])  # odd games had the mistakes


def test_results_count_how_games_ended():
    conn = open_db(":memory:")
    for n, result in enumerate(["win", "timeout", "checkmated", "checkmated", "agreed", "resigned"]):
        save_game(conn, _game(f"r{n}", "alice", n, result=result), [], depth=10)
    data = build_dashboard_data(conn, ["alice"])
    (row,) = data["resultFacts"]["data"]
    assert row[2:] == [6, 1, 1, 1, 2]  # games, wins, draws, lost on time, mated


def test_scouting_reads_openings_from_the_stored_downloads():
    conn = open_db(":memory:")
    games = []
    for n in range(4):
        save_game(conn, _game(f"https://c/{n}", "bob", n, colour="white" if n < 3 else "black",
                              result="win" if n == 0 else "checkmated"), [], depth=10)
        games.append({"url": f"https://c/{n}", "pgn": PGN})
    stale = _game("https://c/s", "bob", 9, result="stalemate", colour="white")
    save_game(conn, stale, [], depth=10)
    # White (bob) has a queen against a bare, stalemated king.
    games.append({"url": "https://c/s", "pgn": '[Event "x"]\n[FEN "7k/5Q2/6K1/8/8/8/8/8 w - - 0 1"]\n'
                  '[SetUp "1"]\n\n1. Kh6 1/2-1/2\n'})
    _store_archive(conn, "bob", games)
    report = scouting(conn, ["bob"])["bob"]
    assert report["asWhite"] == {"e4": [3, 1]}
    assert report["asBlack"] == {"e4": {"c6": [1, 0]}}
    assert report["stalematesAhead"] == 1


def test_you_are_the_first_player_asked_for_and_only_a_comparison_is_scouted():
    conn = open_db(":memory:")
    for user in ("zoe", "adam"):
        save_game(conn, _game(f"{user}1", user, 1), [], depth=10)
    both = build_dashboard_data(conn, ["zoe", "adam"])
    assert both["lists"]["users"] == ["adam", "zoe"]  # the lists stay sorted
    assert both["meta"]["you"] == "zoe"
    assert set(both["scouting"]) == {"adam", "zoe"}
    assert build_dashboard_data(conn, ["zoe"])["scouting"] == {}


def test_you_are_the_main_player_from_settings_whatever_the_order():
    conn = open_db(":memory:")
    for user in ("adam", "zoe"):
        save_game(conn, _game(f"{user}1", user, 1), [], depth=10)
    data = build_dashboard_data(conn, ["adam", "zoe"])  # e.g. sorted, after an Update
    assert with_live_facts(conn, data)["meta"]["you"] == "adam"  # no main player yet
    set_settings(conn, primary_user="zoe")
    assert with_live_facts(conn, data)["meta"]["you"] == "zoe"
    assert data["meta"]["you"] == "adam"  # the cached copy is left alone
    set_settings(conn, primary_user="someone_else")  # not on the page
    assert with_live_facts(conn, data)["meta"]["you"] == "adam"


def test_practice_progress_is_added_without_touching_the_shared_data():
    conn = open_db(":memory:")
    save_game(conn, _game("p1", "alice", 1), [_mistake("p1", "alice", 1, "hung a pawn")], depth=10)
    data = build_dashboard_data(conn, ["alice"])
    full = with_live_facts(conn, data)
    assert full["practice"] == {"alice": {"hung a pawn": [0, 1]}}
    assert "practice" not in data


def test_the_export_draws_boards_with_no_network():
    conn = open_db(":memory:")
    save_game(conn, _game("x1", "alice", 1), [_mistake("x1", "alice", 1, "hung a pawn")], depth=10)
    html, _ = render_dashboard_html(conn, ["alice"])
    pieces = piece_images()
    assert len(pieces) == 12 and all(v.startswith("data:image/svg+xml;base64,") for v in pieces.values())
    blob = html[html.index("const DATA = ") + 13:]
    data = json.JSONDecoder().raw_decode(blob)[0]
    assert data["meta"]["pieces"] == pieces
    assert data["examples"]["alice"]["hung a pawn"]["playedSquares"] == ["g1", "f3"]
    assert data["practice"]["alice"]["hung a pawn"] == [0, 1]
