"""FastAPI application factory for the local web app."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .dashboard_cache import DashboardCache
from .jobs import JobManager
from .play_engine import PlayEngineManager
from .puzzle_import import PuzzleImportManager
from .phone_access import PhoneAccess, PhoneGate
from .preparing import PreparingGate
from .security import HostAllowlist, SameOriginGuard


@asynccontextmanager
async def _lifespan(app: FastAPI):
    yield
    # Play mode (phase 5) is the only thing that keeps an engine process open
    # across requests (everything else opens/closes per call) -- without
    # this, stopping `chess-mistake-coach serve` mid-game would leak a
    # stockfish.exe/lc0.exe process.
    app.state.play_engine.close()


def create_app(db_path: str, engine_path: str | None = None,
               allowed_hosts: Iterable[str] | None = None) -> FastAPI:
    """
    Build the FastAPI app. `db_path` is the SQLite database every route and
    the background job thread will open its own connection against (never
    shared across threads). `engine_path`, if given, skips auto-detecting
    Stockfish on every job start. `allowed_hosts` are the names the app
    answers to (see security.py); None skips that check, as tests do.
    Requests that change something are always refused from other websites.
    """
    app = FastAPI(title="Chess Mistake Coach", lifespan=_lifespan)
    app.state.db_path = db_path
    app.state.engine_path = engine_path
    app.state.jobs = JobManager(db_path)
    # Dashboards are kept until their data changes; after an Update, the
    # main player's is prepared in the background (see dashboard_cache.py).
    app.state.dashboard_cache = DashboardCache()
    app.state.jobs.on_finish = lambda: app.state.dashboard_cache.warm_in_background(db_path)
    app.state.play_engine = PlayEngineManager()
    app.state.puzzle_import = PuzzleImportManager(db_path)
    # Populated lazily by the /api/update/check route -- a real git fetch,
    # so cached rather than re-run on every single home-page load.
    app.state.update_cache = {"checked_at": None, "result": None}
    app.state.started = uuid.uuid4().hex[:12]

    from . import routes_api, routes_pages
    app.include_router(routes_pages.router)
    app.include_router(routes_api.router)

    # Other devices on the home network (phone access, off by default).
    hosts = None if allowed_hosts is None else HostAllowlist(allowed_hosts)
    from ..db import get_settings, open_db
    conn = open_db(db_path)
    try:
        app.state.phone = PhoneAccess.from_settings(get_settings(conn), hosts)
    finally:
        conn.close()
    app.add_middleware(PhoneGate)
    app.add_middleware(SameOriginGuard, allowed_hosts=hosts)
    # A message while one-time upgrade work runs at start-up (serve_cli).
    app.state.preparing = None
    app.add_middleware(PreparingGate)

    return app
