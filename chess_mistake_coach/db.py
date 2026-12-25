"""SQLite schema and persistence."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .analysis import (INACCURACY, POSITIONAL_KINDS_VERSION, GameRecord, MistakeRecord,
                       reclassify_positional)

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    url           TEXT NOT NULL,
    username      TEXT NOT NULL,
    end_time      INTEGER,
    date          TEXT,
    time_class    TEXT,
    my_colour     TEXT,
    my_rating     INTEGER,
    opp_rating    INTEGER,
    result        TEXT,
    eco           TEXT,
    moves_played  INTEGER,
    -- How many of moves_played fell in each phase, so per-phase error rates
    -- can be normalised against the right denominator. opening_moves +
    -- middlegame_moves + endgame_moves always equals moves_played.
    opening_moves     INTEGER,
    middlegame_moves  INTEGER,
    endgame_moves     INTEGER,
    depth         INTEGER,
    analysed_at   TEXT,
    -- Two tracked players can appear in the same game. Each needs their own
    -- row, scored from their own side of the board.
    PRIMARY KEY (url, username)
);

CREATE TABLE IF NOT EXISTS mistakes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    game_url      TEXT NOT NULL,
    username      TEXT NOT NULL,
    date          TEXT,
    end_time      INTEGER,
    time_class    TEXT,
    my_rating     INTEGER,
    my_colour     TEXT,
    move_number   INTEGER,
    phase         TEXT,
    severity      TEXT,
    cp_loss       INTEGER,
    category      TEXT,
    played        TEXT,
    best          TEXT,
    clock_seconds REAL,
    fen           TEXT,
    FOREIGN KEY (game_url, username) REFERENCES games(url, username) ON DELETE CASCADE
);

-- Monthly PGN archives. Past months never change, so once stored we stop
-- asking Chess.com for them entirely.
CREATE TABLE IF NOT EXISTS archives (
    url           TEXT PRIMARY KEY,
    username      TEXT NOT NULL,
    month         TEXT,
    etag          TEXT,
    last_modified TEXT,
    body          TEXT,
    game_count    INTEGER,
    fetched_at    TEXT,
    complete      INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT,
    started_at    TEXT,
    finished_at   TEXT,
    requests_made INTEGER,
    games_new     INTEGER,
    depth         INTEGER
);

-- Web-app-only key/value settings: which tracked player is "you" (so
-- Practice/Achievements/Analyse have a default), plus the fetch parameters
-- (email, depth, threads, pause, min_loss) the home page pre-fills instead
-- of asking for on every run. The CLI's own ~/.chess-mistake-coach.json config is
-- untouched -- this table only exists for chess-mistake-coach serve.
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- Practice-mode attempt log. One row per real (legal) move attempt from
-- /practice. owner/category are copied from the mistakes row at attempt
-- time (not joined) so history survives save_game()'s delete-then-reinsert
-- on reanalysis, which changes mistakes.id. No FK to mistakes(id): with
-- PRAGMA foreign_keys=ON, a FK would block that delete outright. There is
-- no stored "solved" flag -- a hint-free correct attempt on a given
-- (practicing_user, mistake_id) counts as solved even if an earlier
-- hint-assisted attempt on the same position did not (see practice_stats()
-- in reports.py).
CREATE TABLE IF NOT EXISTS practice_attempts (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    practicing_user  TEXT NOT NULL,
    mistake_id       INTEGER NOT NULL,
    owner            TEXT NOT NULL,
    category         TEXT NOT NULL,
    verdict          TEXT NOT NULL,
    hint_used        INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL
);

-- Lichess puzzle database import. Unlike every other data table, this one
-- has no `username` column -- puzzles aren't tied to a tracked chess.com
-- player, they're a shared, global resource (the `settings` key/value table
-- is the only other un-scoped table, but that's scalar config, not a large
-- relational dataset). Imported/topped-up by scripts/import_puzzles.py.
CREATE TABLE IF NOT EXISTS puzzles (
    puzzle_id         TEXT PRIMARY KEY,
    fen               TEXT NOT NULL,
    -- Full original space-separated UCI move list. moves[0] is the
    -- opponent's forced setup move (auto-applied to reach the real puzzle
    -- position); the solver's own moves start at moves[1] and alternate
    -- with more auto-played opponent replies from there. See
    -- chess_mistake_coach/puzzles.py for the walk logic.
    moves             TEXT NOT NULL,
    rating            INTEGER,
    rating_deviation  INTEGER,
    popularity        INTEGER,
    nb_plays          INTEGER,
    -- Space-padded (leading and trailing space) so a plain
    -- `LIKE '% fork %'` filter can't false-positive on a theme name that's
    -- a substring of another -- same simplicity tradeoff as `category`
    -- being a plain TEXT column on `mistakes` rather than a join table.
    themes            TEXT,
    game_url          TEXT,
    opening_tags      TEXT,
    imported_at       TEXT
);
CREATE INDEX IF NOT EXISTS idx_puzzles_rating ON puzzles(rating);

-- Puzzle-mode attempt log, same shape as practice_attempts (no FK to
-- puzzles(puzzle_id) for the same reason practice_attempts has none: a
-- future re-import shouldn't be blocked by attempt history referencing it).
CREATE TABLE IF NOT EXISTS puzzle_attempts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    practicing_user     TEXT NOT NULL,
    puzzle_id           TEXT NOT NULL,
    verdict             TEXT NOT NULL,   -- "solved" | "failed"
    move_index_reached  INTEGER,
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_puzzle_attempts_user ON puzzle_attempts(practicing_user, puzzle_id);

-- How many puzzles exist in the *source* CSV for a given rating bucket or
-- theme, regardless of whether they were actually imported -- refreshed by
-- every import/top-up scan (see puzzles.import_puzzles()). Answers "how
-- many more are out there" without needing a live query against Lichess.
CREATE TABLE IF NOT EXISTS puzzle_source_stats (
    bucket_key   TEXT PRIMARY KEY,   -- e.g. "total", "rating:1400-1500", "theme:fork"
    total_count  INTEGER,
    updated_at   TEXT
);

-- How many of your clocked moves fell in each clock band (analysis.py's
-- CLOCK_BUCKET_LABELS: under 30s, 30-60s, over 60s left), one row per game,
-- user and phase. The denominator for the dashboard's time-pressure rates,
-- which before this could only divide by *all* moves. A game with no clock
-- data still gets zero rows-of-counts, which marks it as counted.
CREATE TABLE IF NOT EXISTS game_clock_moves (
    game_url  TEXT NOT NULL,
    username  TEXT NOT NULL,
    phase     TEXT NOT NULL,
    under_30  INTEGER NOT NULL DEFAULT 0,
    s30_to_60 INTEGER NOT NULL DEFAULT 0,
    over_60   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (game_url, username, phase)
) WITHOUT ROWID;

-- Engine verdicts on opening positions (chess_mistake_coach/position_cache.py), so
-- the same position isn't analysed again for every game that reaches it. Only
-- a speed-up: safe to delete, and left out of the default backup.
CREATE TABLE IF NOT EXISTS position_evals (
    engine    TEXT NOT NULL,
    epd       TEXT NOT NULL,
    depth     INTEGER NOT NULL,
    cp_white  INTEGER NOT NULL,
    best      TEXT NOT NULL,
    PRIMARY KEY (engine, epd, depth)
) WITHOUT ROWID;

-- Gamification (chess_mistake_coach/gamification.py). All keyed by username, none
-- with a FK to another table, same reasoning as practice_attempts.

-- One row per player. current_streak can be stale until the next activity;
-- gamification.get_streak() works out what to actually show.
CREATE TABLE IF NOT EXISTS user_streaks (
    username           TEXT PRIMARY KEY,
    current_streak     INTEGER NOT NULL DEFAULT 0,
    best_streak        INTEGER NOT NULL DEFAULT 0,
    last_active_date   TEXT,                       -- YYYY-MM-DD, UTC
    freeze_tokens      INTEGER NOT NULL DEFAULT 1, -- unused streak freezes
    freeze_refill_week TEXT,                       -- ISO week last refilled, e.g. 2026-W39
    updated_at         TEXT NOT NULL
);

-- Puzzle-derived half of the skill rating. theme '' is the overall rating.
-- Updated live after every puzzle attempt.
CREATE TABLE IF NOT EXISTS user_puzzle_ratings (
    username     TEXT NOT NULL,
    theme        TEXT NOT NULL DEFAULT '',
    rating       REAL NOT NULL DEFAULT 1200,
    puzzles_seen INTEGER NOT NULL DEFAULT 0,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (username, theme)
);

-- Game-derived half of the skill rating. theme '' is overall, otherwise
-- opening/middlegame/endgame. Real games are replayed from scratch in
-- chronological order (gamification.recompute_game_ratings) so backfills
-- and reanalysis can't corrupt it; the two halves are only blended when read.
CREATE TABLE IF NOT EXISTS user_game_ratings (
    username   TEXT NOT NULL,
    theme      TEXT NOT NULL DEFAULT '',
    rating     REAL NOT NULL DEFAULT 1200,
    games_seen INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (username, theme)
);

CREATE TABLE IF NOT EXISTS badges_earned (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    username   TEXT NOT NULL,
    badge_code TEXT NOT NULL,
    earned_at  TEXT NOT NULL,
    UNIQUE (username, badge_code)
);

-- The lichess CSV's DailyDate column is not imported (puzzles has no such
-- column), so "puzzle of the day" is simply the first random pick made for a
-- date, remembered so everyone sees the same one.
CREATE TABLE IF NOT EXISTS daily_puzzles (
    date        TEXT PRIMARY KEY,
    puzzle_id   TEXT NOT NULL,
    assigned_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS puzzle_rush_scores (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    username   TEXT NOT NULL,
    score      INTEGER NOT NULL,
    duration_s INTEGER NOT NULL,
    played_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_puzzle_rush_user ON puzzle_rush_scores(username);

CREATE INDEX IF NOT EXISTS idx_mistakes_user ON mistakes(username);
CREATE INDEX IF NOT EXISTS idx_mistakes_cat  ON mistakes(username, category);
CREATE INDEX IF NOT EXISTS idx_games_user    ON games(username, end_time);
-- Your recent games' mistakes (Home's focus, "lately", the dashboard's last
-- games) without reading all of a big history: 2.5 s to a few ms for 500,000
-- mistakes, for about 13 MB.
CREATE INDEX IF NOT EXISTS idx_mistakes_time ON mistakes(username, end_time);
CREATE INDEX IF NOT EXISTS idx_practice_attempts_user ON practice_attempts(practicing_user, mistake_id);

-- Mistakes from games against the bot, kept for Practice only. They live
-- apart from `mistakes` so no statistic counts them: every dashboard, report
-- and trend reads `mistakes`, and Practice reads practice_positions below.
CREATE TABLE IF NOT EXISTS bot_mistakes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL,
    date          TEXT,
    end_time      INTEGER,
    my_colour     TEXT,
    move_number   INTEGER,
    phase         TEXT,
    severity      TEXT,
    cp_loss       INTEGER,
    category      TEXT,
    played        TEXT,
    best          TEXT,
    fen           TEXT,
    opponent      TEXT    -- e.g. "Stockfish 1500" or "albynoss (their moves), then Stockfish 1800"
);
CREATE INDEX IF NOT EXISTS idx_bot_mistakes_user ON bot_mistakes(username);

-- Everything Practice can show: your games' mistakes, plus your bot games'
-- with a negative id (so the two never clash in practice_attempts) and
-- source 'bot'.
CREATE VIEW IF NOT EXISTS practice_positions AS
    SELECT id, game_url, username, date, end_time, time_class, my_rating, my_colour,
           move_number, phase, severity, cp_loss, category, played, best, clock_seconds,
           fen, 'game' AS source, NULL AS opponent
    FROM mistakes
    UNION ALL
    SELECT -id, NULL, username, date, end_time, NULL, NULL, my_colour,
           move_number, phase, severity, cp_loss, category, played, best, NULL,
           fen, 'bot', opponent
    FROM bot_mistakes;

-- A scouted player's own moves, position by position, from the games the
-- Scout report read: the bot replays them in "play like them" games.
-- book is JSON: {"<position (EPD)>": {"<uci move>": times played}}.
CREATE TABLE IF NOT EXISTS opponent_books (
    username      TEXT PRIMARY KEY,   -- lower case
    display_name  TEXT,
    games         INTEGER,
    built_at      TEXT,
    book          TEXT NOT NULL
);
"""

SETTINGS_DEFAULTS = {
    "primary_user": None, "email": "", "depth": 14, "threads": 2,
    "pause": 0.6, "min_loss": INACCURACY,
    # When the last backup was made (ISO time, UTC), shown on the Settings page.
    "last_backup_at": "",
    # Phase 5 (play mode): which engine/difficulty the /play form pre-fills,
    # and whether adaptive steering starts checked. Not enforced server-side
    # beyond the default -- the /play form can always override per game.
    "bot_engine": "stockfish", "bot_elo": 1500, "bot_adaptive": False,
    # Phone access on the home network (web/phone_access.py): off until turned
    # on in Settings. The PIN is stored only as a salted hash; changing the
    # secret signs every phone out.
    "phone_access": False, "phone_pin_hash": "", "phone_secret": "",
}


def get_settings(conn: sqlite3.Connection) -> dict:
    """All web-app settings, stored values merged over SETTINGS_DEFAULTS.
    Values come back cast to the same type as their default (settings are
    stored as TEXT -- sqlite has no other choice for a generic key/value
    table). bool is special-cased: bool("False") is True in plain Python,
    which would make a stored "False" read back as enabled."""
    stored = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    merged = dict(SETTINGS_DEFAULTS)
    for key, value in stored.items():
        default = SETTINGS_DEFAULTS.get(key)
        if default is None:
            merged[key] = value
        elif isinstance(default, bool):
            merged[key] = value in ("1", "true", "True")
        else:
            merged[key] = type(default)(value)
    return merged


def set_settings(conn: sqlite3.Connection, **kwargs) -> None:
    """Upsert one or more settings, e.g. set_settings(conn, depth=16)."""
    with conn:
        conn.executemany(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            [(k, str(v)) for k, v in kwargs.items()])


def positional_sort_pending(conn: sqlite3.Connection) -> bool:
    """Whether stored mistakes still need sorting into the current set of
    positional kinds (analysis.positional_kind)."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'positional_kinds_version'"
                       ).fetchone()
    return row is None or int(row[0]) < POSITIONAL_KINDS_VERSION


def sort_positional_once(conn: sqlite3.Connection) -> int | None:
    """Sort older "positional or planning error" mistakes into the specific
    kinds, once per version. Returns how many changed, or None if already
    done. Newly analysed games are sorted as they're analysed."""
    if not positional_sort_pending(conn):
        return None
    changed = reclassify_positional(conn)
    set_settings(conn, positional_kinds_version=POSITIONAL_KINDS_VERSION)
    return changed


def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL lets a reader (e.g. the web app's dashboard route) see a consistent
    # view without blocking on a concurrent writer (a running analysis job).
    # It does NOT make two concurrent writers safe -- busy_timeout covers
    # that: a writer that does collide with another (e.g. the CLI run
    # against the same file while the app has a job going) retries for up
    # to 5s instead of immediately raising "database is locked". Both are
    # no-ops for an in-memory database (as used throughout the test suite).
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.executescript(SCHEMA)
    return conn


def already_analysed(conn: sqlite3.Connection, url: str, username: str,
                     depth: int) -> bool:
    """Scoped to the user. A game shared by two tracked players is analysed
    once per player, from each player's own perspective."""
    row = conn.execute(
        "SELECT depth FROM games WHERE url = ? AND username = ?",
        (url, username.lower())).fetchone()
    return row is not None and row["depth"] >= depth


def save_clock_moves(conn: sqlite3.Connection, url: str, username: str,
                     counts: dict[str, list[int]]) -> None:
    """Store one game's moves-per-clock-band counts (no commit of its own)."""
    conn.executemany(
        "INSERT OR REPLACE INTO game_clock_moves "
        "(game_url, username, phase, under_30, s30_to_60, over_60) VALUES (?, ?, ?, ?, ?, ?)",
        [(url, username.lower(), phase, *vals) for phase, vals in counts.items()])


def save_game(conn: sqlite3.Connection, rec: GameRecord, mistakes: list[MistakeRecord],
              depth: int) -> None:
    """Write one analysed game. Replaces any earlier, shallower analysis."""
    with conn:
        if rec.get("clock_moves") is not None:
            save_clock_moves(conn, rec["url"], rec["username"], rec["clock_moves"])
        conn.execute("DELETE FROM mistakes WHERE game_url = ? AND username = ?",
                     (rec["url"], rec["username"]))
        conn.execute("""
            INSERT OR REPLACE INTO games
            (url, username, end_time, date, time_class, my_colour, my_rating,
             opp_rating, result, eco, moves_played, opening_moves,
             middlegame_moves, endgame_moves, depth, analysed_at)
            VALUES (:url, :username, :end_time, :date, :time_class, :my_colour,
                    :my_rating, :opp_rating, :result, :eco, :moves_played,
                    :opening_moves, :middlegame_moves, :endgame_moves,
                    :depth, :analysed_at)
        """, {**rec, "depth": depth,
              "analysed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        if mistakes:
            conn.executemany("""
                INSERT INTO mistakes
                (game_url, username, date, end_time, time_class, my_rating, my_colour,
                 move_number, phase, severity, cp_loss, category, played, best,
                 clock_seconds, fen)
                VALUES (:game_url, :username, :date, :end_time, :time_class, :my_rating,
                        :my_colour, :move_number, :phase, :severity, :cp_loss,
                        :category, :played, :best, :clock_seconds, :fen)
            """, mistakes)
