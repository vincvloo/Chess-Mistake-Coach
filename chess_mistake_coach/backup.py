"""Backing up and restoring your data.

A backup is a normal SQLite file (any SQLite tool opens it) holding *your*
data: analysed games and mistakes, practice and puzzle history, streaks,
ratings, badges and settings. That is small enough to email, or to carry to
another device.

Two things in the database are deliberately left out of the default backup
because they can simply be downloaded again, and together they are most of
its size: the raw Chess.com game downloads (`archives`) and the Lichess
puzzle library (`puzzles`). `full=True` includes them.

Restoring replaces the data tables in the live database with the backup's
contents. It never touches the download/puzzle caches unless the backup
contains them, and it saves a safety backup of what was there first.

The app also backs up on its own before an Update (at most once an hour),
compressed with zstandard (a 216 MB backup becomes about 40 MB), keeping the
last few. Those and the safety copies made before a restore live in the
`backups` folder next to the database, and restoring accepts them as they are.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

import zstandard

from .db import open_db

logger = logging.getLogger(__name__)

# Order matters: parents before children (mistakes reference games).
USER_TABLES = (
    "games", "mistakes", "runs", "settings", "practice_attempts", "puzzle_attempts",
    "user_streaks", "user_puzzle_ratings", "user_game_ratings", "badges_earned",
    "puzzle_rush_scores", "daily_puzzles", "game_clock_moves", "bot_mistakes",
    "opponent_books",
)
# position_evals (engine verdicts on opening positions) only exists once the
# position cache is in; tables missing from a database are simply skipped.
CACHE_TABLES = ("archives", "puzzles", "puzzle_source_stats", "position_evals")
META_TABLE = "backup_meta"

ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
# Backups the app makes on its own: name prefix -> how they're described.
AUTO_KINDS = {"auto-before-update-": "before an Update",
              "auto-before-restore-": "before a restore"}
AUTO_KEEP = 5
AUTO_MIN_GAP = timedelta(hours=1)


class BackupError(Exception):
    """A backup couldn't be made, or a file isn't a usable backup."""


def app_version() -> str:
    try:
        from importlib.metadata import version
        return version("chess-mistake-coach")
    except Exception:
        return "unknown"


def default_backup_dir(db_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")


def backup_filename(full: bool = False, when: datetime | None = None) -> str:
    when = when or datetime.now()
    return f"chess-mistake-coach-backup-{when:%Y%m%d-%H%M%S}{'-full' if full else ''}.db"


def _columns(conn: sqlite3.Connection, schema: str, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA {schema}.table_info({table})")]


def _has_table(conn: sqlite3.Connection, schema: str, table: str) -> bool:
    return conn.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?",
                        (table,)).fetchone() is not None


def _copy_table(conn: sqlite3.Connection, src_schema: str, dst_schema: str, table: str) -> int:
    """Copy rows between two attached databases using only the columns both
    have, so a backup from an older or newer version still restores."""
    src_cols = _columns(conn, src_schema, table)
    dst_cols = _columns(conn, dst_schema, table)
    cols = [c for c in dst_cols if c in src_cols]
    if not cols:
        return 0
    names = ", ".join(f'"{c}"' for c in cols)
    conn.execute(f"INSERT INTO {dst_schema}.{table} ({names}) SELECT {names} FROM {src_schema}.{table}")
    return conn.execute(f"SELECT COUNT(*) FROM {dst_schema}.{table}").fetchone()[0]


def _finish_file(path: str) -> None:
    """Leave `path` as a single self-contained file (no -wal/-shm beside it)."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.close()
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(path + suffix)
        except FileNotFoundError:
            pass


def create_backup(db_path: str, dest_path: str, full: bool = False) -> dict:
    """Write a backup of `db_path` to `dest_path` and return its manifest.
    Safe to run while the app is using the database."""
    if not os.path.isfile(db_path):
        raise BackupError(f"No database at {db_path}")
    if os.path.exists(dest_path):
        raise BackupError(f"{dest_path} already exists")
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    partial = dest_path + ".partial"
    if os.path.exists(partial):
        os.remove(partial)

    tables = USER_TABLES + (CACHE_TABLES if full else ())
    counts: dict[str, int] = {}
    conn = open_db(partial)        # creates the same schema the app uses
    try:
        conn.execute("ATTACH DATABASE ? AS src", (db_path,))
        conn.execute("BEGIN IMMEDIATE")
        for table in tables:
            if _has_table(conn, "src", table):
                counts[table] = _copy_table(conn, "src", "main", table)
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.execute(f"CREATE TABLE {META_TABLE} (key TEXT PRIMARY KEY, value TEXT)")
        conn.executemany(f"INSERT INTO {META_TABLE} VALUES (?, ?)", [
            ("created_at", created), ("app_version", app_version()),
            ("kind", "full" if full else "data")])
        conn.commit()
        conn.execute("DETACH DATABASE src")
    except Exception:
        conn.close()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(partial + suffix)
            except FileNotFoundError:
                pass
        raise
    conn.close()
    _finish_file(partial)
    os.replace(partial, dest_path)
    return {"path": dest_path, "created_at": created, "kind": "full" if full else "data",
            "app_version": app_version(), "counts": counts,
            "bytes": os.path.getsize(dest_path)}


@contextlib.contextmanager
def _uncompressed(path: str):
    """`path` itself, or for a compressed backup a temporary plain copy of it."""
    if not os.path.isfile(path):
        raise BackupError(f"No such file: {path}")
    with open(path, "rb") as f:
        compressed = f.read(4) == ZSTD_MAGIC
    if not compressed:
        yield path
        return
    fd, plain = tempfile.mkstemp(suffix=".db")
    try:
        with os.fdopen(fd, "wb") as out, open(path, "rb") as src:
            try:
                zstandard.ZstdDecompressor().copy_stream(src, out)
            except zstandard.ZstdError as exc:
                raise BackupError(f"That compressed backup is damaged ({exc}).") from None
        yield plain
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            with contextlib.suppress(FileNotFoundError, PermissionError):
                os.remove(plain + suffix)


def read_manifest(path: str) -> dict:
    """Validate that `path` is a usable backup (plain or compressed) and describe it."""
    with _uncompressed(path) as plain:
        manifest = _read_plain_manifest(plain)
    return {**manifest, "path": path, "bytes": os.path.getsize(path)}


def _read_plain_manifest(path: str) -> dict:
    if not os.path.isfile(path):
        raise BackupError(f"No such file: {path}")
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise BackupError(f"Can't open {path}: {exc}") from exc
    try:
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise BackupError("That file is damaged (it failed SQLite's integrity check).")
        except sqlite3.DatabaseError:
            raise BackupError("That doesn't look like a Second Look backup.") from None
        if not (_has_table(conn, "main", "games") and _has_table(conn, "main", "mistakes")):
            raise BackupError("That doesn't look like a Second Look backup "
                              "(no games or mistakes tables).")
        meta = {}
        if _has_table(conn, "main", META_TABLE):
            meta = dict(conn.execute(f"SELECT key, value FROM {META_TABLE}").fetchall())
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in USER_TABLES + CACHE_TABLES if _has_table(conn, "main", t)}
    finally:
        conn.close()
    return {"path": path, "created_at": meta.get("created_at"),
            "kind": meta.get("kind", "unknown"), "app_version": meta.get("app_version"),
            "counts": counts, "bytes": os.path.getsize(path)}


def restore_backup(db_path: str, backup_path: str, safety_dir: str | None = None) -> dict:
    """Replace the data in `db_path` with the contents of `backup_path` (plain
    or compressed). Saves a compressed safety backup of the current data
    first (returned as `safety`)."""
    if os.path.abspath(backup_path) == os.path.abspath(db_path):
        raise BackupError("That is the live database itself, not a backup.")
    with _uncompressed(backup_path) as plain:
        manifest = {**_read_plain_manifest(plain), "path": backup_path}
        safety = None
        if os.path.isfile(db_path):
            safety = save_compressed_backup(db_path, safety_dir or default_backup_dir(db_path),
                                            "auto-before-restore-")
        replace = _replace_data(db_path, plain)
    return {"restored": manifest, "replaced": replace, "safety": safety}


def _replace_data(db_path: str, backup_path: str) -> list[str]:
    conn = open_db(db_path)
    try:
        conn.execute("ATTACH DATABASE ? AS bk", (backup_path,))
        # Caches are only replaced when the backup actually carries them.
        replace = [t for t in USER_TABLES if _has_table(conn, "bk", t)]
        replace += [t for t in CACHE_TABLES if _has_table(conn, "bk", t)
                    and conn.execute(f"SELECT 1 FROM bk.{t} LIMIT 1").fetchone()]
        conn.execute("BEGIN IMMEDIATE")
        for table in reversed(replace):
            conn.execute(f"DELETE FROM main.{table}")
        for table in replace:
            _copy_table(conn, "bk", "main", table)
        conn.commit()
        conn.execute("DETACH DATABASE bk")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return replace


# ---- backups the app makes on its own -------------------------------------------------------

def _free_name(folder: str, prefix: str, when: datetime) -> str:
    """<prefix><date>.db.zst, or <prefix><date>-2.db.zst etc. if that's taken."""
    stem = f"{prefix}{when:%Y%m%d-%H%M%S}"
    name, n = f"{stem}.db.zst", 1
    while os.path.exists(os.path.join(folder, name)):
        n += 1
        name = f"{stem}-{n}.db.zst"
    return name


def save_compressed_backup(db_path: str, folder: str, prefix: str,
                           keep: int = AUTO_KEEP, when: datetime | None = None) -> str:
    """A data backup of `db_path`, compressed, saved in `folder` as
    <prefix><date>.db.zst. Only the newest `keep` with that prefix are kept."""
    when = when or datetime.now()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, _free_name(folder, prefix, when))
    plain = path[:-len(".db.zst")] + ".partial.db"
    for leftover in (plain, path + ".partial"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(leftover)
    try:
        create_backup(db_path, plain)
        with open(plain, "rb") as src, open(path + ".partial", "wb") as out:
            zstandard.ZstdCompressor(level=3, threads=-1).copy_stream(src, out)
        os.replace(path + ".partial", path)
    finally:
        for leftover in (plain, path + ".partial"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(leftover)
    for old in [b for b in list_auto_backups(folder) if b["name"].startswith(prefix)][keep:]:
        with contextlib.suppress(OSError):
            os.remove(old["path"])
    return path


def list_auto_backups(folder: str) -> list[dict]:
    """The app's own backups in `folder`, newest first."""
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        for prefix, reason in AUTO_KINDS.items():
            if name.startswith(prefix) and name.endswith(".db.zst"):
                stamp = name[len(prefix):len(prefix) + 15]
                try:
                    made = datetime.strptime(stamp, "%Y%m%d-%H%M%S")
                except ValueError:
                    continue
                path = os.path.join(folder, name)
                found.append({"name": name, "path": path, "made": made, "reason": reason,
                              "bytes": os.path.getsize(path)})
    # Newest first; same-second duplicates (-2, -3...) by their number.
    def order(b):
        rest = b["name"][:-len(".db.zst")].rsplit("-", 1)[-1]
        return b["made"], int(rest) if len(rest) < 6 and rest.isdigit() else 1
    return sorted(found, key=order, reverse=True)


def backup_before_update(db_path: str, folder: str | None = None,
                         now: datetime | None = None) -> str | None:
    """Called when an Update starts. Saves a compressed backup unless one was
    made in the last hour (or there's nothing to back up yet). Never raises:
    an Update goes ahead either way. Returns the new file's path, if any."""
    now = now or datetime.now()
    folder = folder or default_backup_dir(db_path)
    prefix = "auto-before-update-"
    try:
        if not os.path.isfile(db_path):
            return None
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            has_games = conn.execute("SELECT 1 FROM games LIMIT 1").fetchone() is not None
        except sqlite3.Error:
            has_games = False
        finally:
            conn.close()
        if not has_games:
            return None
        recent = [b for b in list_auto_backups(folder) if b["name"].startswith(prefix)]
        if recent and now - recent[0]["made"] < AUTO_MIN_GAP:
            return None
        return save_compressed_backup(db_path, folder, prefix, when=now)
    except Exception:
        logger.exception("automatic backup before the Update failed")
        return None


def _human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} bytes"


def describe(manifest: dict) -> str:
    c = manifest["counts"]
    return (f"{c.get('games', 0):,} games, {c.get('mistakes', 0):,} mistakes, "
            f"{c.get('practice_attempts', 0) + c.get('puzzle_attempts', 0):,} practice/puzzle attempts "
            f"({_human_size(manifest['bytes'])})")


def backup_main(argv: list[str]) -> None:
    """`chess-mistake-coach backup ...`"""
    from .cli import DEFAULT_DB
    p = argparse.ArgumentParser(prog="chess-mistake-coach backup",
                                description="Save a portable copy of your data.")
    p.add_argument("--db", default=DEFAULT_DB, help="Database to back up.")
    p.add_argument("--to", help="Where to write it (default: a backups/ folder next to the database).")
    p.add_argument("--full", action="store_true",
                   help="Also include the downloaded Chess.com games and the puzzle library (much larger).")
    args = p.parse_args(argv)
    dest = args.to or os.path.join(default_backup_dir(args.db), backup_filename(args.full))
    try:
        info = create_backup(args.db, dest, full=args.full)
    except BackupError as exc:
        sys.exit(str(exc))
    print(f"Backup saved to {info['path']}\n  {describe(info)}")


def restore_main(argv: list[str]) -> None:
    """`chess-mistake-coach restore FILE ...`"""
    from .cli import DEFAULT_DB
    p = argparse.ArgumentParser(prog="chess-mistake-coach restore",
                                description="Replace your data with a backup.")
    p.add_argument("file", help="The backup file.")
    p.add_argument("--db", default=DEFAULT_DB, help="Database to restore into.")
    p.add_argument("--yes", action="store_true", help="Don't ask for confirmation.")
    args = p.parse_args(argv)
    try:
        manifest = read_manifest(args.file)
    except BackupError as exc:
        sys.exit(str(exc))
    print(f"Backup: {describe(manifest)}, made {manifest['created_at'] or 'at an unknown time'}")
    print(f"This replaces the data in {args.db}. A safety copy of what's there now is saved first.")
    print("Close the web app before restoring.")
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        sys.exit("Cancelled.")
    try:
        result = restore_backup(args.db, args.file)
    except BackupError as exc:
        sys.exit(str(exc))
    if result["safety"]:
        print(f"Safety copy of the previous data: {result['safety']}")
    print("Restored.")
