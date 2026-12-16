"""Backups the app makes on its own: before an Update and before a restore."""

import os
import threading
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from chess_mistake_coach import backup as bk
from chess_mistake_coach.db import open_db, save_game
from chess_mistake_coach.web import jobs as jobs_module
from chess_mistake_coach.web.app import create_app
from chess_mistake_coach.web.jobs import JobManager

REC = {
    "url": "https://example.com/g1", "username": "alice", "end_time": 1000,
    "date": "2024-01-01", "time_class": "blitz", "my_colour": "white",
    "my_rating": 1500, "opp_rating": 1400, "result": "win", "eco": "C00",
    "moves_played": 20, "opening_moves": 10, "middlegame_moves": 8, "endgame_moves": 2,
}
T0 = datetime(2026, 12, 16, 9, 0, 0)


def _db(tmp_path, users=("alice",)):
    path = str(tmp_path / "live.db")
    conn = open_db(path)
    for u in users:
        save_game(conn, {**REC, "url": f"https://example.com/{u}", "username": u}, [], depth=14)
    conn.close()
    return path


def _users(db_path):
    conn = open_db(db_path)
    try:
        return sorted(r[0] for r in conn.execute("SELECT DISTINCT username FROM games"))
    finally:
        conn.close()


def _folder(db_path):
    return bk.default_backup_dir(db_path)


def test_an_update_saves_a_compressed_backup_that_restores(tmp_path):
    db = _db(tmp_path)
    path = bk.backup_before_update(db, now=T0)
    assert path and path.endswith(".db.zst") and os.path.dirname(path) == _folder(db)
    with open(path, "rb") as f:
        assert f.read(4) == bk.ZSTD_MAGIC
    assert bk.read_manifest(path)["counts"]["games"] == 1

    conn = open_db(db)
    save_game(conn, {**REC, "url": "https://example.com/bob", "username": "bob"}, [], depth=14)
    conn.close()
    assert _users(db) == ["alice", "bob"]
    bk.restore_backup(db, path)
    assert _users(db) == ["alice"]


def test_at_most_one_backup_an_hour(tmp_path):
    db = _db(tmp_path)
    assert bk.backup_before_update(db, now=T0)
    assert bk.backup_before_update(db, now=T0 + timedelta(minutes=59)) is None
    assert bk.backup_before_update(db, now=T0 + timedelta(minutes=61))
    assert len(bk.list_auto_backups(_folder(db))) == 2


def test_only_the_newest_five_are_kept(tmp_path):
    db = _db(tmp_path)
    for i in range(7):
        assert bk.backup_before_update(db, now=T0 + timedelta(hours=i))
    kept = bk.list_auto_backups(_folder(db))
    assert len(kept) == bk.AUTO_KEEP
    assert [b["made"] for b in kept] == [T0 + timedelta(hours=i) for i in (6, 5, 4, 3, 2)]
    assert len(os.listdir(_folder(db))) == bk.AUTO_KEEP   # no leftovers


def test_nothing_to_back_up_yet_and_failures_never_stop_an_update(tmp_path, monkeypatch):
    assert bk.backup_before_update(str(tmp_path / "missing.db")) is None
    empty = str(tmp_path / "empty.db")
    open_db(empty).close()
    assert bk.backup_before_update(empty) is None

    db = _db(tmp_path)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(bk, "create_backup", broken)
    assert bk.backup_before_update(db, now=T0) is None
    assert not [n for n in os.listdir(_folder(db)) if not n.startswith(".")]


def test_each_restore_keeps_its_own_compressed_safety_copy_up_to_five(tmp_path):
    (tmp_path / "other").mkdir()
    backup_file = str(tmp_path / "other" / "b.db")
    bk.create_backup(_db(tmp_path / "other"), backup_file)
    db = _db(tmp_path, users=("bob",))

    first = bk.restore_backup(db, backup_file)["safety"]
    assert os.path.basename(first).startswith("auto-before-restore-") and first.endswith(".db.zst")
    second = bk.restore_backup(db, backup_file)["safety"]   # very likely the same second
    assert second != first and os.path.isfile(first) and os.path.isfile(second)
    # The first safety copy still holds bob, from before any restore.
    assert bk.read_manifest(first)["counts"]["games"] == 1
    for _ in range(bk.AUTO_KEEP):
        bk.restore_backup(db, backup_file)
    kept = bk.list_auto_backups(_folder(db))
    assert len(kept) == bk.AUTO_KEEP and first not in [b["path"] for b in kept]


def test_a_damaged_compressed_file_is_refused_clearly(tmp_path):
    bad = tmp_path / "bad.db.zst"
    bad.write_bytes(bk.ZSTD_MAGIC + b"garbage")
    try:
        bk.read_manifest(str(bad))
    except bk.BackupError as exc:
        assert "damaged" in str(exc)
    else:
        raise AssertionError("expected BackupError")


def test_the_update_job_backs_up_before_analysing(tmp_path, monkeypatch):
    db = _db(tmp_path)
    seen = {}

    def fake_analysis(conn, users, *a, **k):
        seen["backups_when_analysis_started"] = len(bk.list_auto_backups(_folder(db)))
    monkeypatch.setattr(jobs_module, "run_analysis", fake_analysis)
    monkeypatch.setattr(jobs_module.gamification, "recompute_game_ratings", MagicMock())
    jobs = JobManager(db)
    done = threading.Event()
    real_run = jobs._run

    def run_and_signal(*a, **k):
        real_run(*a, **k)
        done.set()
    monkeypatch.setattr(jobs, "_run", run_and_signal)
    status = jobs.start_job(["alice"], "me@example.com", "sf", 14, 1, 0)
    assert done.wait(10)
    assert seen["backups_when_analysis_started"] == 1
    result = jobs.get_status(status.id)
    assert result["state"] == "done" and result["backup"].endswith(".db.zst")


def test_settings_lists_saved_backups_and_restores_one(tmp_path):
    db = _db(tmp_path)
    saved = bk.backup_before_update(db, now=T0)
    conn = open_db(db)
    save_game(conn, {**REC, "url": "https://example.com/bob", "username": "bob"}, [], depth=14)
    conn.close()

    client = TestClient(create_app(db))
    page = client.get("/settings").text
    assert "Automatic backups" in page and "2026-12-16 09:00" in page
    assert "before an Update" in page and os.path.basename(saved) in page

    r = client.post("/backup/restore-saved", data={"name": os.path.basename(saved)},
                    follow_redirects=False)
    assert r.status_code == 303 and "restored=1" in r.headers["location"]
    assert _users(db) == ["alice"]
    # The safety copy made by that restore now shows too.
    assert "before a restore" in client.get("/settings").text


def test_restoring_a_saved_backup_only_accepts_names_from_the_list(tmp_path):
    db = _db(tmp_path)
    client = TestClient(create_app(db))
    for name in ("../live.db", db, "auto-before-update-20260101-000000.db.zst"):
        r = client.post("/backup/restore-saved", data={"name": name}, follow_redirects=False)
        assert "restore_error" in r.headers["location"]
    assert _users(db) == ["alice"]


def test_uploading_a_compressed_backup_restores_it(tmp_path):
    db = _db(tmp_path)
    saved = bk.backup_before_update(db, now=T0)
    conn = open_db(db)
    save_game(conn, {**REC, "url": "https://example.com/bob", "username": "bob"}, [], depth=14)
    conn.close()
    with open(saved, "rb") as f:
        r = TestClient(create_app(db)).post("/backup/restore", files={"backup": ("b.db.zst", f)},
                                            follow_redirects=False)
    assert "restored=1" in r.headers["location"]
    assert _users(db) == ["alice"]
