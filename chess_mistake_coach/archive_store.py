"""
Chess.com's monthly game downloads, stored compressed.

The `archives` table keeps each month's download so past months never have
to be fetched again, and so counting work (clock bands, phase moves) can be
redone without the network. As plain JSON text those downloads were 40% of
a large database (207 MB of 500); compressed with zstandard they're about a
fifth of that, and reading every game back takes under a second.

New downloads are stored compressed (pack_games). Rows written by earlier
versions are plain text and still read fine (unpack_games handles both).
shrink_database_once() compresses those older rows and compacts the file,
once, when the app starts.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3

import zstandard

logger = logging.getLogger(__name__)

LEVEL = 6
# Only compact the file (VACUUM rewrites all of it) when compressing freed at
# least this much; smaller gains are simply reused as the database grows.
COMPACT_MIN_BYTES = 20 * 1024 * 1024


def pack_games(games: list[dict]) -> bytes:
    return zstandard.ZstdCompressor(level=LEVEL).compress(json.dumps(games).encode("utf-8"))


def unpack_games(body: bytes | str | None) -> list[dict]:
    if body is None:
        return []
    if isinstance(body, (bytes, bytearray, memoryview)):
        return json.loads(zstandard.ZstdDecompressor().decompress(bytes(body)))
    return json.loads(body)  # stored by a version before compression


def compress_stored_archives(conn: sqlite3.Connection) -> tuple[int, int]:
    """Compress months still stored as plain text. Returns (months, bytes saved)."""
    rows = conn.execute(
        "SELECT url, body FROM archives WHERE typeof(body) = 'text'").fetchall()
    saved = 0
    with conn:
        for url, body in rows:
            packed = pack_games(json.loads(body))
            saved += len(body.encode("utf-8")) - len(packed)
            conn.execute("UPDATE archives SET body = ? WHERE url = ?", (packed, url))
    return len(rows), saved


def shrink_database_once(db_path: str) -> dict | None:
    """Compress stored downloads left by an earlier version and, if that freed
    a lot, compact the file so it actually gets smaller on disk. Quick when
    there's nothing to do. Never raises: the app starts either way."""
    if not os.path.isfile(db_path):
        return None
    try:
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            before = os.path.getsize(db_path)
            months, saved = compress_stored_archives(conn)
            if not months:
                return None
            compacted = False
            if saved >= COMPACT_MIN_BYTES:
                logger.warning("Shrinking the database (one time, a few seconds)...")
                try:
                    conn.execute("VACUUM")
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    compacted = True
                except sqlite3.OperationalError:
                    # Something else has the file open (the command line, say):
                    # the space is still reused as the database grows.
                    pass
            return {"months": months, "saved": saved, "compacted": compacted,
                    "size_before": before, "size_after": os.path.getsize(db_path)}
        finally:
            conn.close()
    except Exception:
        logger.exception("couldn't compress the stored game downloads")
        return None
