"""Phone access on the home network: PIN, sign-in, lockout, what phones can reach."""

import socket

import pytest
from fastapi.testclient import TestClient

from chess_mistake_coach.db import get_settings, open_db, set_settings
from chess_mistake_coach.web import phone_access as pa
from chess_mistake_coach.web.app import create_app
from chess_mistake_coach.web.security import LOOPBACK_HOSTS, HostAllowlist

PHONE = ("192.168.1.50", 50000)
PIN = "2468"


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "t.db")
    conn = open_db(path)
    set_settings(conn, primary_user="alice", email="me@example.test")
    conn.close()
    return path


def _computer(db):
    return TestClient(create_app(db, None))


def _phone(app):
    return TestClient(app, client=PHONE, follow_redirects=False)


def _turn_on(computer, pin=PIN):
    return computer.post("/settings/phone", data={"action": "on", "pin": pin, "pin2": pin},
                         follow_redirects=False)


# ---- the pieces ----------------------------------------------------------------------

def test_pins_are_4_to_8_digits():
    assert pa.valid_pin("1234") and pa.valid_pin("12345678")
    for bad in ("123", "123456789", "12a4", "", " 1234", "１２３４"):
        assert not pa.valid_pin(bad)


def test_the_pin_is_stored_only_as_a_salted_hash():
    stored = pa.hash_pin(PIN)
    assert PIN not in stored and stored != pa.hash_pin(PIN)     # salted
    assert pa.check_pin(PIN, stored)
    assert not pa.check_pin("1357", stored)
    assert not pa.check_pin(PIN, "") and not pa.check_pin(PIN, "garbage")


def test_wrong_pins_lock_a_device_out_for_longer_each_time():
    now = [0.0]
    lock = pa.Lockout(clock=lambda: now[0])
    for _ in range(pa.FREE_FAILURES - 1):
        lock.failed("a")
    assert lock.wait_seconds("a") == 0
    lock.failed("a")
    assert lock.wait_seconds("a") == 30
    assert lock.wait_seconds("b") == 0                 # other devices unaffected
    now[0] += 30
    lock.failed("a")
    assert lock.wait_seconds("a") == 60
    for _ in range(20):
        lock.failed("a")
    assert lock.wait_seconds("a") == pa.MAX_LOCK
    lock.succeeded("a")
    assert lock.wait_seconds("a") == 0


def test_after_signing_in_only_app_pages_are_followed():
    assert pa.safe_next("/practice?users=alice") == "/practice?users=alice"
    for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "javascript:x"):
        assert pa.safe_next(bad) == "/"


def test_the_host_allowlist_can_grow():
    hosts = HostAllowlist(LOOPBACK_HOSTS)
    hosts.add("192.168.1.23")
    assert "192.168.1.23" in hosts and "localhost" in hosts
    hosts.discard("192.168.1.23")
    assert "192.168.1.23" not in hosts


def test_home_network_addresses_are_private_ones():
    for addr in pa.lan_addresses():
        assert addr.startswith(("10.", "172.", "192.168.")) or addr.startswith("100.")


# ---- the app -------------------------------------------------------------------------

def test_phones_are_refused_while_phone_access_is_off(db):
    app = create_app(db, None)
    assert _phone(app).get("/").status_code == 403
    assert TestClient(app).get("/").status_code == 200        # this computer: as before


def test_turning_it_on_needs_a_valid_matching_pin(db):
    computer = _computer(db)
    assert "phone=nopin" in computer.post("/settings/phone", data={"action": "on"},
                                          follow_redirects=False).headers["location"]
    assert "phone=badpin" in _turn_on(computer, "12").headers["location"]
    r = computer.post("/settings/phone", data={"action": "on", "pin": PIN, "pin2": "1111"},
                      follow_redirects=False)
    assert "phone=mismatch" in r.headers["location"]
    assert "phone=on" in _turn_on(computer).headers["location"]
    conn = open_db(db)
    settings = get_settings(conn)
    conn.close()
    assert settings["phone_access"] is True
    assert PIN not in settings["phone_pin_hash"] and pa.check_pin(PIN, settings["phone_pin_hash"])


def test_a_phone_signs_in_with_the_pin_then_uses_the_app(db):
    computer = _computer(db)
    _turn_on(computer)
    phone = _phone(computer.app)

    r = phone.get("/practice?users=alice")
    assert r.status_code == 303
    assert r.headers["location"] == "/pin?next=%2Fpractice%3Fusers%3Dalice"
    assert phone.get("/pin").status_code == 200

    r = phone.post("/pin", data={"pin": "0000", "next": "/practice?users=alice"})
    assert r.status_code == 401 and "Wrong PIN" in r.text

    r = phone.post("/pin", data={"pin": PIN, "next": "/practice?users=alice"})
    assert r.status_code == 303 and r.headers["location"] == "/practice?users=alice"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie

    home = phone.get("/")
    assert home.status_code == 200
    assert 'href="/settings"' not in home.text              # computer-only, so not offered
    assert 'href="/settings"' in computer.get("/").text


def test_phones_cant_reach_settings_backups_updates_or_stop(db):
    computer = _computer(db)
    _turn_on(computer)
    phone = _phone(computer.app)
    phone.post("/pin", data={"pin": PIN})
    for method, path in [("get", "/settings"), ("post", "/settings/phone"),
                         ("get", "/backup/download"), ("post", "/backup/restore"),
                         ("post", "/api/shutdown"), ("post", "/api/update/apply"),
                         ("get", "/api/update/check")]:
        assert getattr(phone, method)(path).status_code == 403, path


def test_a_phone_without_the_pin_cant_change_anything(db):
    computer = _computer(db)
    _turn_on(computer)
    r = _phone(computer.app).post("/api/play/coach", json={})
    assert r.status_code == 401


def test_changing_the_pin_signs_every_phone_out(db):
    computer = _computer(db)
    _turn_on(computer)
    phone = _phone(computer.app)
    phone.post("/pin", data={"pin": PIN})
    assert phone.get("/").status_code == 200
    r = computer.post("/settings/phone", data={"action": "pin", "pin": "13579", "pin2": "13579"},
                      follow_redirects=False)
    assert "phone=pin" in r.headers["location"]
    assert phone.get("/").status_code == 303                 # back to the PIN page
    assert phone.post("/pin", data={"pin": "13579"}).status_code == 303


def test_turning_it_off_shuts_phones_out_again(db):
    computer = _computer(db)
    _turn_on(computer)
    phone = _phone(computer.app)
    phone.post("/pin", data={"pin": PIN})
    computer.post("/settings/phone", data={"action": "off"})
    assert phone.get("/").status_code == 403


def test_too_many_wrong_pins_lock_the_phone_out(db):
    computer = _computer(db)
    _turn_on(computer)
    phone = _phone(computer.app)
    for _ in range(pa.FREE_FAILURES):
        r = phone.post("/pin", data={"pin": "0000"})
    assert r.status_code == 429 and "Try again in" in r.text
    # Even the right PIN waits until the lockout ends.
    assert phone.post("/pin", data={"pin": PIN}).status_code == 429


def test_the_setting_survives_a_restart(db):
    _turn_on(_computer(db))
    app = create_app(db, None)               # a new start of the app
    phone = _phone(app)
    assert phone.get("/").status_code == 303
    assert phone.post("/pin", data={"pin": PIN}).status_code == 303


def test_this_computer_never_needs_the_pin(db):
    computer = _computer(db)
    _turn_on(computer)
    assert computer.get("/practice?users=alice").status_code == 200
    assert computer.get("/pin", follow_redirects=False).status_code == 303


def test_settings_shows_the_address_to_open(db):
    computer = _computer(db)
    page = computer.get("/settings").text
    assert "Turn on phone access" in page
    _turn_on(computer)
    page = computer.get("/settings?phone=on").text
    assert "Phone access is on." in page and "Turn off" in page
    # No real server under the test client, so nothing listens yet.
    assert "starts when the app is started from its shortcut" in page


# ---- a real network listener ------------------------------------------------------------

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_listener_starts_and_stops_and_updates_the_host_list(db):
    """Uses 127.0.0.2 (a loopback address that isn't 127.0.0.1) to stand in
    for the home-network address, so nothing is opened to the network."""
    import sys
    import urllib.request
    if sys.platform == "darwin":
        pytest.skip("macOS has no 127.0.0.2 by default")
    hosts = list(LOOPBACK_HOSTS)
    app = create_app(db, None, allowed_hosts=hosts)
    phone = app.state.phone
    port = _free_port()
    phone.start(app, port, addresses=["127.0.0.2"])
    try:
        assert phone.error == "" and phone.addresses == ["127.0.0.2"]
        assert "127.0.0.2" in phone.allowed_hosts
        with urllib.request.urlopen(f"http://127.0.0.2:{port}/api/health", timeout=5) as r:
            assert r.status == 200
    finally:
        phone.stop()
    assert phone.addresses == [] and "127.0.0.2" not in phone.allowed_hosts


def test_restoring_a_backup_brings_back_its_phone_settings(db, tmp_path):
    from chess_mistake_coach.backup import create_backup
    computer = _computer(db)
    _turn_on(computer)                                   # PIN 2468 in the backup
    saved = str(tmp_path / "saved.db")
    create_backup(db, saved)
    computer.post("/settings/phone", data={"action": "pin", "pin": "97531", "pin2": "97531"})
    with open(saved, "rb") as f:
        r = computer.post("/backup/restore", files={"backup": ("saved.db", f)},
                          follow_redirects=False)
    assert "restored=1" in r.headers["location"]
    phone = _phone(computer.app)
    assert phone.post("/pin", data={"pin": "97531"}).status_code == 401
    assert phone.post("/pin", data={"pin": PIN}).status_code == 303
