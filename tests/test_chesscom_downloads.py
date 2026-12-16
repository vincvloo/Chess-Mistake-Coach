"""The Chess.com download code: retries, caching, conditional requests, filtering.

No network: requests.get is replaced by a small fake server, and sleeps are
recorded instead of waited.
"""

import pytest
import requests

from chess_mistake_coach import chesscom
from chess_mistake_coach.chesscom import API, ChessComClient, ChessComError, collect_games
from chess_mistake_coach.db import open_db

USER = "alice"
ARCHIVES_URL = f"{API}/player/{USER}/games/archives"


def month_url(ym: str) -> str:
    return f"{API}/player/{USER}/games/{ym.replace('-', '/')}"


class Response:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.headers = headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


class FakeChessCom:
    """Answers each URL from a queue of responses (or exceptions); records calls."""

    def __init__(self, routes=None):
        self.routes = {url: list(answers) for url, answers in (routes or {}).items()}
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, dict(headers or {})))
        answers = self.routes.get(url)
        if not answers:
            raise AssertionError(f"unexpected request to {url}")
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def urls(self):
        return [u for u, _ in self.calls]


@pytest.fixture
def sleeps(monkeypatch):
    waited = []
    monkeypatch.setattr(chesscom.time, "sleep", waited.append)
    return waited


@pytest.fixture
def conn(tmp_path):
    c = open_db(str(tmp_path / "c.db"))
    yield c
    c.close()


def _serve(monkeypatch, routes):
    fake = FakeChessCom(routes)
    monkeypatch.setattr(chesscom.requests, "get", fake.get)
    return fake


def _game(n, time_class="blitz", rules="chess"):
    return {"url": f"https://www.chess.com/game/live/{n}", "end_time": 1_700_000_000 + n,
            "time_class": time_class, "rules": rules}


def _archive_row(conn, url):
    return conn.execute("SELECT * FROM archives WHERE url = ?", (url,)).fetchone()


# ---- the HTTP layer --------------------------------------------------------------------------

def test_requests_identify_the_app_and_the_contact_email(monkeypatch, conn, sleeps):
    fake = _serve(monkeypatch, {ARCHIVES_URL: [Response(body={"archives": []})]})
    ChessComClient("me@example.com", conn, pause=0.6).archives(USER)
    assert fake.calls[0][1]["User-Agent"] == "chess-mistake-coach/2.0 (me@example.com)"
    assert sleeps == [0.6]          # one polite pause per request, nothing more


def test_connection_errors_are_retried_with_growing_waits(monkeypatch, conn, sleeps):
    fake = _serve(monkeypatch, {ARCHIVES_URL: [
        requests.exceptions.ConnectionError("down"), requests.exceptions.Timeout("slow"),
        Response(body={"archives": ["x"]})]})
    client = ChessComClient("e", conn, pause=0)
    assert client.archives(USER) == ["x"]
    assert len(fake.calls) == 3
    assert [s for s in sleeps if s] == [1, 2]       # waits 1 s, then 2 s
    assert client.requests_made == 1                # only answered requests count


def test_gives_up_after_five_connection_errors(monkeypatch, conn, sleeps):
    _serve(monkeypatch, {ARCHIVES_URL: [requests.exceptions.ConnectionError("down")]})
    with pytest.raises(RuntimeError, match="repeated connection errors"):
        ChessComClient("e", conn, pause=0).archives(USER)
    assert [s for s in sleeps if s] == [1, 2, 4, 8, 16]


def test_rate_limits_wait_as_told_then_succeed(monkeypatch, conn, sleeps):
    _serve(monkeypatch, {ARCHIVES_URL: [
        Response(429, headers={"Retry-After": "7"}), Response(429),
        Response(body={"archives": []})]})
    client = ChessComClient("e", conn, pause=0)
    assert client.archives(USER) == []
    assert [s for s in sleeps if s] == [7.0, 2]     # Retry-After, else 2 ** attempt


def test_gives_up_after_five_rate_limits(monkeypatch, conn, sleeps):
    _serve(monkeypatch, {ARCHIVES_URL: [Response(429)]})
    with pytest.raises(RuntimeError, match="repeated 429s"):
        ChessComClient("e", conn, pause=0).archives(USER)


def test_player_names_are_sent_lowercase(monkeypatch, conn, sleeps):
    fake = _serve(monkeypatch, {ARCHIVES_URL: [Response(body={"archives": []})]})
    ChessComClient("e", conn, pause=0).archives("ALICE")
    assert fake.urls() == [ARCHIVES_URL]


def test_other_errors_are_raised(monkeypatch, conn, sleeps):
    _serve(monkeypatch, {ARCHIVES_URL: [Response(500)]})
    with pytest.raises(requests.HTTPError):
        ChessComClient("e", conn, pause=0).archives(USER)


def test_unknown_player_and_rejected_email_get_clear_messages(monkeypatch, conn, sleeps):
    _serve(monkeypatch, {ARCHIVES_URL: [Response(404)]})
    with pytest.raises(ChessComError, match="No such Chess.com user: alice"):
        ChessComClient("e", conn, pause=0).archives(USER)
    _serve(monkeypatch, {ARCHIVES_URL: [Response(403)]})
    with pytest.raises(ChessComError, match="Pass a real --email"):
        ChessComClient("e", conn, pause=0).archives(USER)


# ---- one month -------------------------------------------------------------------------------

def test_a_past_month_is_downloaded_once_and_then_read_locally(monkeypatch, conn, sleeps):
    url = month_url("2024-01")
    games = [_game(1), _game(2)]
    fake = _serve(monkeypatch, {url: [Response(body={"games": games}, headers={"ETag": "v1"})]})
    client = ChessComClient("e", conn, pause=0)

    assert client.month(url, "Alice", current_month="2026-12") == games
    row = _archive_row(conn, url)
    assert (row["username"], row["month"], row["game_count"], row["complete"], row["etag"]) == \
        ("alice", "2024-01", 2, 1, "v1")

    assert client.month(url, "alice", current_month="2026-12") == games
    assert len(fake.calls) == 1                     # second time: no request at all


def test_the_current_month_is_rechecked_and_unchanged_costs_nothing(monkeypatch, conn, sleeps):
    url = month_url("2026-12")
    games = [_game(1)]
    fake = _serve(monkeypatch, {url: [Response(body={"games": games}, headers={"ETag": "v1"}),
                                      Response(304)]})
    client = ChessComClient("e", conn, pause=0)
    client.month(url, USER, current_month="2026-12")
    assert _archive_row(conn, url)["complete"] == 0   # still in progress

    assert client.month(url, USER, current_month="2026-12") == games
    assert fake.calls[1][1]["If-None-Match"] == "v1"
    assert _archive_row(conn, url)["complete"] == 0


def test_new_games_in_the_current_month_replace_the_stored_ones(monkeypatch, conn, sleeps):
    url = month_url("2026-12")
    _serve(monkeypatch, {url: [Response(body={"games": [_game(1)]}, headers={"ETag": "v1"}),
                               Response(body={"games": [_game(1), _game(2)]},
                                        headers={"ETag": "v2"})]})
    client = ChessComClient("e", conn, pause=0)
    client.month(url, USER, current_month="2026-12")
    assert len(client.month(url, USER, current_month="2026-12")) == 2
    row = _archive_row(conn, url)
    assert (row["game_count"], row["etag"]) == (2, "v2")


def test_a_month_that_has_ended_is_marked_finished_on_its_next_check(monkeypatch, conn, sleeps):
    url = month_url("2026-11")
    fake = _serve(monkeypatch, {url: [Response(body={"games": [_game(1)]},
                                               headers={"Last-Modified": "Sun, 30 Nov 2026"}),
                                      Response(304)]})
    client = ChessComClient("e", conn, pause=0)
    client.month(url, USER, current_month="2026-11")        # downloaded during November
    assert _archive_row(conn, url)["complete"] == 0

    client.month(url, USER, current_month="2026-12")        # checked again in December
    assert fake.calls[1][1]["If-Modified-Since"] == "Sun, 30 Nov 2026"
    assert _archive_row(conn, url)["complete"] == 1
    client.month(url, USER, current_month="2026-12")
    assert len(fake.calls) == 2                             # and never asked about again


def test_a_failed_month_download_stores_nothing(monkeypatch, conn, sleeps):
    url = month_url("2024-01")
    _serve(monkeypatch, {url: [Response(502)]})
    with pytest.raises(requests.HTTPError):
        ChessComClient("e", conn, pause=0).month(url, USER, current_month="2026-12")
    assert _archive_row(conn, url) is None


# ---- a whole history -------------------------------------------------------------------------

def _history(monkeypatch):
    months = {
        "2024-01": [_game(1), _game(2, "bullet")],
        "2024-02": [_game(3), _game(4, rules="chess960")],
        "2026-12": [_game(5, "rapid"), _game(6)],
    }
    routes = {ARCHIVES_URL: [Response(body={"archives": [month_url(m) for m in months]})]}
    routes.update({month_url(m): [Response(body={"games": g})] for m, g in months.items()})
    return _serve(monkeypatch, routes)


def test_collecting_games_newest_first_and_only_standard_chess(monkeypatch, conn, sleeps):
    _history(monkeypatch)
    games = collect_games(ChessComClient("e", conn, pause=0), USER, None, None, None)
    assert [g["url"][-1] for g in games] == ["6", "5", "3", "2", "1"]   # no chess960 game 4


def test_collecting_filters_by_month_time_control_and_count(monkeypatch, conn, sleeps):
    fake = _history(monkeypatch)
    client = ChessComClient("e", conn, pause=0)
    games = collect_games(client, USER, since="2024-02", time_class="blitz", limit=None)
    assert [g["url"][-1] for g in games] == ["6", "3"]
    assert month_url("2024-01") not in fake.urls()          # earlier months not even fetched

    assert len(collect_games(client, USER, None, None, limit=2)) == 2


def test_a_second_collection_only_rechecks_the_current_month(monkeypatch, conn, sleeps, caplog):
    fake = _history(monkeypatch)
    client = ChessComClient("e", conn, pause=0)
    collect_games(client, USER, None, None, None)
    fake.calls.clear()
    caplog.set_level("INFO", logger="chess_mistake_coach.chesscom")
    collect_games(client, USER, None, None, None)
    assert sorted(fake.urls()) == sorted([ARCHIVES_URL, month_url("2026-12")])
    assert "2 from local store, 1 fetched" in caplog.text
