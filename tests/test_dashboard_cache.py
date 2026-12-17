"""The web app reuses computed dashboards until their data changes."""

import re
import time

from fastapi.testclient import TestClient

from chess_mistake_coach import html_export
from chess_mistake_coach.db import open_db, save_clock_moves, save_game, set_settings
from chess_mistake_coach.html_export import dashboard_fingerprint, render_dashboard_html
from chess_mistake_coach.web import dashboard_cache as dc
from chess_mistake_coach.web.app import create_app
from chess_mistake_coach.web.dashboard_cache import DashboardCache


def _game(url, user="alice", end_time=1_700_000_000):
    return {"url": url, "username": user, "end_time": end_time, "date": "2026-09-01",
            "time_class": "blitz", "my_colour": "white", "my_rating": 1500, "opp_rating": 1500,
            "result": "win", "eco": "C20", "moves_played": 30, "opening_moves": 10,
            "middlegame_moves": 15, "endgame_moves": 5}


def _mistake(url, user="alice", category="hung a pawn"):
    return {"game_url": url, "username": user, "date": "2026-09-01", "end_time": 1_700_000_000,
            "time_class": "blitz", "my_rating": 1500, "my_colour": "white", "move_number": 12,
            "phase": "middlegame", "severity": "blunder", "cp_loss": 400, "category": category,
            "played": "e4", "best": "d4", "clock_seconds": 30.0, "fen": "fen"}


def _seeded(path, users=("alice",)):
    conn = open_db(path)
    set_settings(conn, primary_user=users[0])
    for u in users:
        save_game(conn, _game(f"g1-{u}", u), [_mistake(f"g1-{u}", u)], depth=14)
    return conn


class CountingBuild:
    """Counts real build_dashboard_data() calls made through the cache."""

    def __init__(self, monkeypatch):
        self.calls = []
        real = html_export.build_dashboard_data

        def build(conn, users):
            self.calls.append(tuple(users))
            return real(conn, users)

        monkeypatch.setattr(dc, "build_dashboard_data", build)


def test_the_second_visit_reuses_the_first(tmp_path, monkeypatch):
    builds = CountingBuild(monkeypatch)
    conn = _seeded(str(tmp_path / "d.db"))
    cache = DashboardCache()
    first = cache.get(conn, ["alice"])
    assert cache.get(conn, ["Alice"]) is first   # names are case-insensitive
    assert builds.calls == [("alice",)]


def test_new_games_mistakes_or_clock_counts_mean_a_fresh_dashboard(tmp_path, monkeypatch):
    builds = CountingBuild(monkeypatch)
    conn = _seeded(str(tmp_path / "d.db"))
    cache = DashboardCache()
    before = cache.get(conn, ["alice"])

    save_game(conn, _game("g2-alice", end_time=1_700_100_000),
              [_mistake("g2-alice", category="missed forced mate")], depth=14)
    after = cache.get(conn, ["alice"])
    assert after is not before
    assert "missed forced mate" in after["lists"]["categories"]

    save_clock_moves(conn, "g2-alice", "alice",
                     {"opening": [1, 0, 0], "middlegame": [0, 0, 0], "endgame": [0, 0, 0]})
    assert cache.get(conn, ["alice"]) is not after
    assert len(builds.calls) == 3


def test_another_players_update_keeps_this_players_dashboard(tmp_path, monkeypatch):
    builds = CountingBuild(monkeypatch)
    conn = _seeded(str(tmp_path / "d.db"), users=("alice", "bob"))
    cache = DashboardCache()
    alice = cache.get(conn, ["alice"])
    save_game(conn, _game("g2-bob", "bob"), [_mistake("g2-bob", "bob")], depth=14)
    assert cache.get(conn, ["alice"]) is alice
    assert builds.calls == [("alice",)]


def test_only_the_most_recently_viewed_combinations_are_kept(tmp_path, monkeypatch):
    builds = CountingBuild(monkeypatch)
    conn = _seeded(str(tmp_path / "d.db"), users=("alice", "bob", "carol"))
    cache = DashboardCache(max_entries=2)
    cache.get(conn, ["alice"])
    cache.get(conn, ["bob"])
    cache.get(conn, ["alice"])          # alice is now the most recent
    cache.get(conn, ["carol"])          # pushes out bob, not alice
    cache.get(conn, ["alice"])
    cache.get(conn, ["bob"])
    assert builds.calls == [("alice",), ("bob",), ("carol",), ("bob",)]


def test_rendering_from_the_cache_matches_rendering_fresh_and_leaves_it_untouched(tmp_path):
    conn = _seeded(str(tmp_path / "d.db"))
    cached = DashboardCache().get(conn, ["alice"])
    html_cached, _ = render_dashboard_html(conn, ["alice"], cached)
    html_fresh, _ = render_dashboard_html(conn, ["alice"])

    def strip_time(html):
        return re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC", "", html)

    assert strip_time(html_cached) == strip_time(html_fresh)
    assert "settings" not in cached["meta"]


def test_fingerprint_is_per_player(tmp_path):
    conn = _seeded(str(tmp_path / "d.db"), users=("alice", "bob"))
    a = dashboard_fingerprint(conn, ["alice"])
    save_game(conn, _game("g2-bob", "bob"), [], depth=14)
    assert dashboard_fingerprint(conn, ["alice"]) == a
    assert dashboard_fingerprint(conn, ["ALICE", "bob"]) != a


# ---- inside the app --------------------------------------------------------------------

def test_the_dashboard_page_is_computed_once_and_a_restore_clears_it(tmp_path, monkeypatch):
    builds = CountingBuild(monkeypatch)
    db = str(tmp_path / "d.db")
    _seeded(db).close()
    app = create_app(db)
    client = TestClient(app)
    assert client.get("/dashboard?users=alice").status_code == 200
    assert client.get("/dashboard?users=alice").status_code == 200
    assert builds.calls == [("alice",)]

    app.state.dashboard_cache.clear()   # what a restore does (see pages/settings.py)
    client.get("/dashboard?users=alice")
    assert len(builds.calls) == 2


def test_a_finished_update_prepares_the_main_players_dashboard(tmp_path, monkeypatch):
    builds = CountingBuild(monkeypatch)
    db = str(tmp_path / "d.db")
    _seeded(db).close()
    monkeypatch.setattr("chess_mistake_coach.web.jobs.run_analysis", lambda *a, **k: None)
    app = create_app(db)
    app.state.jobs.start_job(["alice"], "me@example.com", "/fake/engine", 14, 2, 0.1)
    deadline = time.time() + 5
    while not builds.calls and time.time() < deadline:
        time.sleep(0.02)
    assert builds.calls == [("alice",)]


def test_warming_never_raises(tmp_path):
    DashboardCache().warm(str(tmp_path / "missing" / "nothing.db"))
