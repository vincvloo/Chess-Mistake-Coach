"""The in-app Update closes the app, reinstalls it once it has closed, and
starts it again on the same port (updater.restart_command, relaunch.py and
the /api/update/apply route)."""

import socket
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from chess_mistake_coach.db import open_db, set_settings
from chess_mistake_coach.web import relaunch, updater
from chess_mistake_coach.web.app import create_app

LOCAL = ("127.0.0.1", 50000)


# ---- the command that starts the app again ---------------------------------------

def test_restart_command_keeps_the_options_and_pins_the_port():
    cmd = updater.restart_command(["serve", "--db", "x.db", "--port", "8010"], 8010)
    assert cmd[:3] == [sys.executable, "-m", "chess_mistake_coach"]
    assert cmd[3:] == ["serve", "--db", "x.db", "--no-browser", "--port", "8010"]


def test_restart_command_from_a_shortcut_start():
    # The shortcut starts the app with no command; it then picks a free port.
    assert updater.restart_command([], 8001)[3:] == ["serve", "--no-browser", "--port", "8001"]
    assert updater.restart_command(["--port=8000"], 8002)[3:] == [
        "serve", "--no-browser", "--port", "8002"]


def test_restart_command_doesnt_repeat_no_browser():
    cmd = updater.restart_command(["serve", "--no-browser"], 8000)
    assert cmd.count("--no-browser") == 1


# ---- relaunch.py ----------------------------------------------------------------

def _listening_socket():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    return s, s.getsockname()[1]


def test_waits_until_the_app_has_closed():
    s, port = _listening_socket()
    threading.Timer(0.4, s.close).start()
    start = time.monotonic()
    assert relaunch.wait_until_closed(port, timeout=5, poll=0.05)
    assert time.monotonic() - start >= 0.3


def test_gives_up_if_the_app_never_closes():
    s, port = _listening_socket()
    try:
        assert not relaunch.wait_until_closed(port, timeout=0.3, poll=0.05)
    finally:
        s.close()


def test_reinstalls_then_starts_the_app(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(relaunch, "wait_until_closed", lambda port: True)
    monkeypatch.setattr(relaunch, "reinstall", lambda repo, log: calls.append(("reinstall", repo)))
    monkeypatch.setattr(relaunch, "start_app",
                        lambda command, repo, log_file: calls.append(("start", command)))
    log = tmp_path / "update.log"
    code = relaunch.main(["--port", "8010", "--repo", "R", "--log", str(log), "--reinstall",
                          "--", "py", "-m", "app", "serve"])
    assert code == 0
    assert calls == [("reinstall", "R"), ("start", ["py", "-m", "app", "serve"])]
    assert "starting the app again" in log.read_text(encoding="utf-8")


def test_a_code_only_update_skips_the_reinstall(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(relaunch, "wait_until_closed", lambda port: True)
    monkeypatch.setattr(relaunch, "reinstall", lambda repo, log: calls.append("reinstall"))
    monkeypatch.setattr(relaunch, "start_app", lambda command, repo, log_file: calls.append("start"))
    relaunch.main(["--port", "8010", "--repo", "R", "--log", str(tmp_path / "u.log"), "--", "py"])
    assert calls == ["start"]


def test_doesnt_start_a_second_copy_if_the_app_never_closed(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(relaunch, "wait_until_closed", lambda port: False)
    monkeypatch.setattr(relaunch, "start_app", lambda *a: started.append(a))
    code = relaunch.main(["--port", "8010", "--repo", "R", "--log", str(tmp_path / "u.log"),
                          "--", "py"])
    assert code == 1 and started == []


def test_reinstall_tries_again_then_gives_up(monkeypatch):
    tries = []

    def failing_run(*a, **k):
        tries.append(1)
        return SimpleNamespace(returncode=1, stderr="file in use", stdout="")

    monkeypatch.setattr(relaunch.subprocess, "run", failing_run)
    messages = []
    assert relaunch.reinstall("R", messages.append, tries=3, pause=0) is False
    assert len(tries) == 3
    assert "file in use" in messages[-1]


# ---- the Update route --------------------------------------------------------------

def _app(tmp_path, job=None, server=True):
    db = str(tmp_path / "u.db")
    conn = open_db(db)
    set_settings(conn, primary_user="alice")
    conn.close()
    app = create_app(db)
    if server:
        app.state.server = SimpleNamespace(should_exit=False, config=SimpleNamespace(port=8010))
    app.state.jobs = MagicMock()
    app.state.jobs.get_active_job_id.return_value = job
    app.state.puzzle_import = MagicMock()
    app.state.puzzle_import.get_active_job_id.return_value = None
    return app


def _fake_update(monkeypatch, ok=True, reinstall=False):
    started = []
    monkeypatch.setattr(updater, "find_git", lambda: "git")
    monkeypatch.setattr(updater, "apply_update",
                        lambda git, repo: {"ok": True, "message": "Updated.", "reinstall": reinstall}
                        if ok else {"ok": False, "message": "nope"})
    monkeypatch.setattr(updater, "start_relauncher",
                        lambda repo, port, command, log, reinstall: started.append(
                            (port, command, log, reinstall)))
    return started


def _wait_for_exit(server, seconds=2.0):
    end = time.time() + seconds
    while time.time() < end and not server.should_exit:
        time.sleep(0.05)
    return server.should_exit


def test_update_restarts_the_app_on_the_same_port(tmp_path, monkeypatch):
    started = _fake_update(monkeypatch, reinstall=True)
    app = _app(tmp_path)
    r = TestClient(app, client=LOCAL).post("/api/update/apply", json={})
    assert r.json() == {"ok": True, "restarting": True}
    (port, command, log, reinstall), = started
    assert port == 8010 and command[-2:] == ["--port", "8010"]
    assert log.endswith("update.log") and reinstall is True
    assert _wait_for_exit(app.state.server)


def test_update_asks_first_while_games_are_being_analysed(tmp_path, monkeypatch):
    started = _fake_update(monkeypatch)
    app = _app(tmp_path, job="job-1")
    client = TestClient(app, client=LOCAL)
    assert client.post("/api/update/apply", json={}).json() == {"ok": False, "busy": "update"}
    assert started == [] and app.state.server.should_exit is False
    assert client.post("/api/update/apply", json={"force": True}).json()["restarting"] is True
    app.state.jobs.cancel.assert_called_once_with("job-1")
    assert _wait_for_exit(app.state.server)


def test_a_failed_pull_leaves_the_app_running(tmp_path, monkeypatch):
    started = _fake_update(monkeypatch, ok=False)
    app = _app(tmp_path)
    r = TestClient(app, client=LOCAL).post("/api/update/apply", json={})
    assert r.json() == {"ok": False, "message": "nope"}
    time.sleep(0.4)
    assert started == [] and app.state.server.should_exit is False


def test_without_the_apps_own_server_it_asks_for_a_manual_restart(tmp_path, monkeypatch):
    started = _fake_update(monkeypatch)
    r = TestClient(_app(tmp_path, server=False), client=LOCAL).post("/api/update/apply", json={})
    assert r.json()["restarting"] is False
    assert "reopen" in r.json()["message"]
    assert started == []
