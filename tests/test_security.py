"""Other websites can't make the app do things (security.py)."""

import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from chess_mistake_coach.backup import create_backup
from chess_mistake_coach.db import get_settings, open_db, save_game, set_settings
from chess_mistake_coach.web.app import create_app
from chess_mistake_coach.web.security import LOOPBACK_HOSTS, _hostname, _origin_matches


def _db(tmp_path, name="s.db", user="alice"):
    path = str(tmp_path / name)
    conn = open_db(path)
    set_settings(conn, primary_user=user, email="me@example.com")
    save_game(conn, {"url": f"g-{user}", "username": user, "end_time": 1, "date": "2026-09-01",
                     "time_class": "blitz", "my_colour": "white", "my_rating": 1500,
                     "opp_rating": 1500, "result": "win", "eco": "C20", "moves_played": 30,
                     "opening_moves": 10, "middlegame_moves": 15, "endgame_moves": 5}, [], 14)
    conn.close()
    return path


def _email(db):
    conn = open_db(db)
    try:
        return get_settings(conn)["email"]
    finally:
        conn.close()


SETTINGS_FORM = {"email": "attacker@example.com", "depth": "14", "threads": "2",
                 "pause": "0.6", "min_loss": "50"}


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},             # another port on this computer
    {"Origin": "http://localhost:3000"},          # another local app
    {"Origin": "null"},                           # sandboxed frame or local file
    {"Sec-Fetch-Site": "same-origin", "Origin": "https://evil.example"},
])
def test_a_change_sent_from_another_website_is_refused(tmp_path, headers):
    db = _db(tmp_path)
    client = TestClient(create_app(db))
    r = client.post("/settings", data=SETTINGS_FORM, headers=headers, follow_redirects=False)
    assert r.status_code == 403
    assert "another website" in r.text
    assert _email(db) == "me@example.com"


@pytest.mark.parametrize("headers", [
    {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},  # the app's own page
    {"Sec-Fetch-Site": "none"},                                         # typed in the address bar
    {},                                                                  # not a browser at all
])
def test_the_apps_own_pages_and_non_browser_clients_still_work(tmp_path, headers):
    db = _db(tmp_path)
    client = TestClient(create_app(db))
    r = client.post("/settings", data=SETTINGS_FORM, headers=headers, follow_redirects=False)
    assert r.status_code == 303
    assert _email(db) == "attacker@example.com"


def test_reading_pages_from_a_link_on_another_site_still_works(tmp_path):
    # Following a link to the app is harmless (and the browser won't let the
    # other site read the answer anyway).
    client = TestClient(create_app(_db(tmp_path)))
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_another_website_cant_restore_a_backup_over_your_data(tmp_path):
    db = _db(tmp_path, user="alice")
    their_backup = str(tmp_path / "theirs.ccbackup")
    create_backup(_db(tmp_path, "other.db", user="mallory"), their_backup)
    client = TestClient(create_app(db))

    with open(their_backup, "rb") as f:
        r = client.post("/backup/restore", files={"backup": ("b.db", io.BytesIO(f.read()))},
                        headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
                        follow_redirects=False)
    assert r.status_code == 403
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT DISTINCT username FROM games").fetchall() == [("alice",)]
    finally:
        conn.close()


def test_another_website_cant_stop_the_app(tmp_path):
    app = create_app(_db(tmp_path))
    r = TestClient(app, client=("127.0.0.1", 50000)).post(
        "/api/shutdown", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "192.168.1.20:8000"])
def test_requests_addressed_to_another_name_are_refused(tmp_path, host):
    # DNS rebinding: a website points its own name at 127.0.0.1.
    client = TestClient(create_app(_db(tmp_path), allowed_hosts=LOOPBACK_HOSTS))
    r = client.get("/", headers={"Host": host})
    assert r.status_code == 400


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8001", "[::1]:8000", "LOCALHOST"])
def test_this_computers_own_names_are_accepted(tmp_path, host):
    client = TestClient(create_app(_db(tmp_path), allowed_hosts=LOOPBACK_HOSTS))
    assert client.get("/", headers={"Host": host}).status_code == 200


def test_hostname_and_origin_parsing():
    assert _hostname("[::1]:8000") == "[::1]"
    assert _hostname("Localhost:80") == "localhost"
    assert _origin_matches("http://127.0.0.1:8000", "127.0.0.1:8000")
    assert not _origin_matches("http://127.0.0.1:8001", "127.0.0.1:8000")
    assert not _origin_matches("null", "127.0.0.1:8000")
