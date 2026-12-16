"""The "getting things ready" page while one-time upgrade work runs at start-up."""

import pytest
from fastapi.testclient import TestClient

from chess_mistake_coach import analysis
from chess_mistake_coach.db import get_settings, open_db
from chess_mistake_coach.web import serve_cli
from chess_mistake_coach.web.app import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "t.db"), None)


def test_pages_wait_while_the_app_gets_ready(app):
    client = TestClient(app)
    app.state.preparing = "Sorting your mistakes into more specific kinds..."
    page = client.get("/")
    assert page.status_code == 503
    assert "Getting things ready" in page.text and "Sorting your mistakes" in page.text
    assert 'http-equiv="refresh"' in page.text            # continues by itself
    api = client.post("/api/play/coach", json={})
    assert api.status_code == 503 and api.json()["error"] == "getting ready"
    # A second launch must still see this copy running (and open a window onto it).
    assert client.get("/api/health").json() == {"app": "chess-mistake-coach"}

    app.state.preparing = None
    assert client.get("/").status_code == 200


def test_the_one_time_work_runs_behind_the_page_then_preparation_follows(app, monkeypatch):
    seen, prepared = [], []
    import chess_mistake_coach.db as db     # serve_cli imports it at call time
    original = db.sort_positional_once

    def watching_sort(conn):
        seen.append(app.state.preparing)
        return original(conn)

    monkeypatch.setattr(db, "sort_positional_once", watching_sort)
    monkeypatch.setattr(serve_cli, "_prepare_in_background",
                        lambda path, cache: prepared.append(app.state.preparing))
    app.state.preparing = "Starting..."
    serve_cli._upgrade_then_prepare(app, app.state.db_path)

    assert seen == ["Sorting your mistakes into more specific kinds..."]
    assert prepared == [None]                     # the page is gone before the rest
    assert app.state.preparing is None
    conn = open_db(app.state.db_path)
    try:
        assert int(get_settings(conn)["positional_kinds_version"]) == \
            analysis.POSITIONAL_KINDS_VERSION
    finally:
        conn.close()


def test_the_page_goes_away_even_if_the_one_time_work_fails(app, monkeypatch):
    def broken(app, path):
        raise RuntimeError("disk full")
    monkeypatch.setattr(serve_cli, "_one_time_upgrades", broken)
    monkeypatch.setattr(serve_cli, "_prepare_in_background", lambda path, cache: None)
    app.state.preparing = "Starting..."
    with pytest.raises(RuntimeError):
        serve_cli._upgrade_then_prepare(app, app.state.db_path)
    assert app.state.preparing is None
