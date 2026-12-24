"""Scout: a report on any Chess.com player, from their downloaded games.
Nothing here talks to Chess.com: downloads are faked."""

from fastapi.testclient import TestClient

from chess_mistake_coach import opponent_scout
from chess_mistake_coach.chesscom import ChessComError
from chess_mistake_coach.db import open_db, save_game, set_settings
from chess_mistake_coach.opponent_scout import download_recent, scout_report
from chess_mistake_coach.web.app import create_app

T0 = 1_780_000_000


def _pgn(first, reply, clocks=("0:02:50", "0:02:50")):
    return (f'[Event "Live Chess"]\n\n1. {first} {{[%clk {clocks[0]}]}} '
            f'1... {reply} {{[%clk {clocks[1]}]}} 1-0\n')


def _game(n, colour, result, opp_result, first="e4", reply="c5", tc="blitz", control="180",
          clocks=("0:02:50", "0:02:50"), opponent="someone", minutes_apart=600):
    me = {"username": "Target", "rating": 1500 + n, "result": result}
    them = {"username": opponent, "rating": 1500, "result": opp_result}
    return {"url": f"https://www.chess.com/game/live/{n}", "rules": "chess", "time_class": tc,
            "time_control": control, "end_time": T0 + n * minutes_apart * 60,
            "white": me if colour == "white" else them, "black": them if colour == "white" else me,
            "pgn": _pgn(first, reply, clocks)}


def test_the_report_counts_results_openings_and_how_games_end():
    games = [
        _game(1, "white", "win", "resigned", first="e4"),
        _game(2, "white", "checkmated", "win", first="e4"),
        _game(3, "white", "timeout", "win", first="d4"),
        _game(4, "black", "agreed", "agreed", first="e4", reply="c5"),
        _game(5, "black", "win", "timeout", first="e4", reply="e5"),
        _game(6, "black", "resigned", "win", first="d4", reply="d5", opponent="Me"),
        _game(7, "white", "win", "resigned") | {"white": {"username": "not them"}},  # not theirs
    ]
    rep = scout_report(games, "target", you="me", your_ratings={"blitz": 1400})
    assert rep["games"] == 6
    assert rep["results"] == {"wins": 2, "draws": 1, "losses": 3}
    assert rep["lostHow"] == {"time": 1, "mated": 1, "resigned": 1, "abandoned": 0}
    assert rep["asWhite"] == {"e4": [2, 1], "d4": [1, 0]}
    assert rep["asBlack"] == {"e4": {"c5": [1, 0], "e5": [1, 1]}, "d4": {"d5": [1, 0]}}
    assert rep["againstYou"] == {"games": 1, "yourWins": 1, "draws": 0, "yourLosses": 0}
    assert rep["favourite"] == {"tc": "blitz", "yours": 1400, "theirs": 1506}
    assert rep["timeClasses"][0]["tc"] == "blitz"


def test_time_trouble_is_read_from_their_own_clock():
    games = [_game(n, "white", "timeout" if n < 5 else "win", "win" if n < 5 else "resigned",
                   clocks=("0:00:04", "0:02:00") if n < 10 else ("0:02:00", "0:00:04"))
             for n in range(20)]
    # A daily game has no clock to run low and isn't counted.
    games.append(_game(30, "white", "win", "resigned", tc="daily", control="1/86400"))
    rep = scout_report(games, "target")
    assert rep["clock"] == {"games": 20, "low": 10, "lowLost": 5}
    assert rep["tips"][0]["title"] == "Keep it complicated when their clock runs low."


def test_tips_need_enough_games_and_come_strongest_first():
    few = [_game(n, "white", "checkmated", "win") for n in range(3)]
    assert scout_report(few, "target")["tips"] == []  # 3 losses prove nothing

    games = [_game(n, "white" if n % 2 else "black", "checkmated" if n % 2 else "win",
                   "win" if n % 2 else "resigned") for n in range(40)]
    titles = [t["title"] for t in scout_report(games, "target")["tips"]]
    assert titles[0] == "They're weaker with White."  # 0% against 100%
    assert "Go after the king." in titles


def test_they_struggle_right_after_a_loss():
    games = []
    for n in range(30):  # loss, then a game half an hour later that they also lose
        games.append(_game(2 * n, "white", "resigned", "win", minutes_apart=30))
        games.append(_game(2 * n + 1, "white", "resigned", "win", minutes_apart=30))
    for n in range(60, 100):  # plenty of wins, each a day apart
        games.append(_game(n, "white", "win", "resigned", minutes_apart=1440))
    rep = scout_report(games, "target")
    assert rep["afterLoss"][1] == 0
    assert "Catch them right after a loss." in [t["title"] for t in rep["tips"]]


def test_a_player_with_no_standard_games_gets_an_empty_report():
    assert scout_report([], "target") == {"username": "target", "games": 0}


class _FakeClient:
    def __init__(self, months):
        self.months = months  # {archive url: games}, oldest first
        self.asked = []

    def archives(self, username):
        return list(self.months)

    def month(self, url, username, current):
        self.asked.append(url)
        return self.months[url]


def test_download_takes_three_months_or_more_until_there_are_enough_games():
    busy = _FakeClient({f"m{i}": [_game(i * 100 + n, "white", "win", "resigned") for n in range(30)]
                        for i in range(6)})
    assert len(download_recent(busy, "target")) == 90
    assert busy.asked == ["m5", "m4", "m3"]  # newest first, and only three

    quiet = _FakeClient({f"m{i}": [_game(i, "white", "win", "resigned")] for i in range(20)})
    assert len(download_recent(quiet, "target")) == 12  # never further back than a year


# ---- the page and its address -------------------------------------------------------

def _client(tmp_path, monkeypatch, games=None, email="me@example.test", error=None):
    path = str(tmp_path / f"scout{len(list(tmp_path.iterdir()))}.db")
    conn = open_db(path)
    set_settings(conn, primary_user="me", email=email)
    save_game(conn, {"url": "u1", "username": "me", "end_time": T0, "date": "2026-06-01",
                     "time_class": "blitz", "my_colour": "white", "my_rating": 1450,
                     "opp_rating": 1400, "result": "win", "eco": "C50", "moves_played": 30,
                     "opening_moves": 10, "middlegame_moves": 15, "endgame_moves": 5}, [], depth=14)
    conn.close()

    def fake_download(client, username):
        if error:
            raise error
        return games or []
    monkeypatch.setattr(opponent_scout, "download_recent", fake_download)
    return TestClient(create_app(path))


def test_the_scout_page_and_its_report(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, games=[_game(1, "white", "win", "resigned")])
    page = client.get("/scout?u=Target")
    assert page.status_code == 200 and 'value="Target"' in page.text and 'href="/scout"' in page.text
    r = client.post("/api/scout", json={"username": "@Target"})
    assert r.status_code == 200
    body = r.json()
    assert body["games"] == 1 and body["you"] == "me"
    assert body["favourite"] == {"tc": "blitz", "yours": 1450, "theirs": 1501}


def test_scout_refuses_what_isnt_a_username(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    for bad in ("", "a b", "../../etc", "x" * 40, "name?q=1"):
        assert client.post("/api/scout", json={"username": bad}).status_code == 400


def test_scout_explains_what_went_wrong(tmp_path, monkeypatch):
    assert _client(tmp_path, monkeypatch, email="").post(
        "/api/scout", json={"username": "target"}).status_code == 409
    missing = _client(tmp_path, monkeypatch, error=ChessComError("No such Chess.com user: x"))
    r = missing.post("/api/scout", json={"username": "nobody"})
    assert r.status_code == 404 and "no Chess.com player called nobody" in r.json()["error"]
    offline = _client(tmp_path, monkeypatch, error=RuntimeError("Gave up"))
    assert offline.post("/api/scout", json={"username": "target"}).status_code == 502


# ---- practising their opening, and your recent opponents ------------------------------

def test_the_report_offers_their_openings_to_practise():
    games = [_game(n, "black", "win", "resigned", first="e4", reply="d5" if n < 5 else "c5")
             for n in range(8)] + [_game(20, "white", "win", "resigned", first="d4")]
    lines = scout_report(games, "target", your_first="e4")["practice"]
    assert lines == [
        {"colour": "white", "moves": ["e2e4", "d7d5"], "san": "1. e4 d5"},  # their usual answer
        {"colour": "black", "moves": ["d2d4"], "san": "1. d4"},             # their usual first move
    ]
    # You never open 1.e4 in their games: only their own first move is offered.
    assert [p["colour"] for p in scout_report(games, "target", your_first="c4")["practice"]] == ["black"]


def test_opening_start_only_accepts_a_legal_line_that_ends_on_your_move():
    from chess_mistake_coach.web.pages.play import opening_start
    ok = opening_start("e2e4,d7d5", "white", "rival")
    assert ok["san"] == "1. e4 d5" and ok["fen"].split()[1] == "w" and ok["vs"] == "rival"
    assert opening_start("e2e4,d7d5", "black", "") is None   # it's White's move, not yours
    assert opening_start("e2e5", "black", "") is None        # not a legal move
    assert opening_start("zz", "white", "") is None          # not a move at all
    assert opening_start("", "white", "") is None
    assert opening_start("e2e4", "purple", "") is None


def test_the_play_page_starts_from_their_opening(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    page = client.get("/play", params={"start": "e2e4", "colour": "black", "vs": "rival"})
    assert "rival's usual opening" in page.text and "<b>1. e4</b>" in page.text
    assert 'id="openingCheckbox"' not in client.get("/play").text


def test_recent_opponents_come_from_your_own_downloads(tmp_path):
    from chess_mistake_coach.archive_store import pack_games
    conn = open_db(str(tmp_path / "recent.db"))

    def vs(n, name, my_result):
        return {"url": f"u{n}", "end_time": T0 + n, "time_class": "blitz",
                "white": {"username": "Me", "result": my_result},
                "black": {"username": name, "result": "win" if my_result != "win" else "resigned"}}
    games = [vs(1, "Older", "win"), vs(2, "Rival", "checkmated"), vs(3, "Bad Name!", "win"),
             vs(4, "rival", "win"), vs(5, "Friend", "agreed")]
    conn.execute("INSERT INTO archives (url, username, month, body, game_count, complete) "
                 "VALUES ('a', 'me', '2026-06', ?, 5, 1)", (pack_games(games),))
    assert opponent_scout.recent_opponents(conn, "Me") == [
        {"username": "Friend", "timeClass": "blitz", "result": "draw"},
        {"username": "rival", "timeClass": "blitz", "result": "win"},   # newest game, once
        {"username": "Older", "timeClass": "blitz", "result": "win"},
    ]
    assert opponent_scout.recent_opponents(conn, None) == []


def test_home_offers_to_scout_your_last_opponent(tmp_path, monkeypatch):
    from chess_mistake_coach.archive_store import pack_games
    client = _client(tmp_path, monkeypatch)
    assert 'href="/scout">Scout an opponent' in client.get("/").text   # nothing downloaded yet

    conn = open_db(client.app.state.db_path)
    game = {"url": "u9", "end_time": T0, "time_class": "rapid",
            "white": {"username": "Rival_1", "result": "win"}, "black": {"username": "me", "result": "resigned"}}
    conn.execute("INSERT INTO archives (url, username, month, body, game_count, complete) "
                 "VALUES ('a', 'me', '2026-06', ?, 1, 1)", (pack_games([game]),))
    conn.commit()
    conn.close()
    home = client.get("/").text
    assert "Before your next game" in home and "Rival_1" in home and "you lost" in home
    assert 'href="/scout?u=Rival_1">Scout them' in home
