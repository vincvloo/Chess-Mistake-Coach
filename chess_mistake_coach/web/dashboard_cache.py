"""
Remembers computed dashboards until their data changes.

Building the dashboard's numbers means counting every stored mistake for the
chosen players: instant for a few hundred games, about 6 seconds for 50,000.
Those numbers only change when an Update adds games (or a restore replaces
the data), so the result is kept and reused as long as the players' data
fingerprint (html_export.dashboard_fingerprint) is unchanged. The first
visit after an Update pays the cost; warm() lets the app pay it in the
background instead, right after an Update or at start-up.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict

from ..db import get_settings, open_db
from ..html_export import build_dashboard_data, dashboard_fingerprint

logger = logging.getLogger(__name__)

MAX_ENTRIES = 8  # player combinations kept; the least recently viewed goes first


class DashboardCache:
    def __init__(self, max_entries: int = MAX_ENTRIES):
        self._max = max_entries
        self._entries: OrderedDict[tuple, tuple[tuple, dict]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, conn, users: list[str]) -> dict:
        """build_dashboard_data(conn, users), reused while the data is unchanged.
        The returned dict is shared: callers must not modify it."""
        key = tuple(u.lower() for u in users)
        fingerprint = dashboard_fingerprint(conn, list(key))
        with self._lock:
            hit = self._entries.get(key)
            if hit is not None and hit[0] == fingerprint:
                self._entries.move_to_end(key)
                return hit[1]
        data = build_dashboard_data(conn, users)
        with self._lock:
            self._entries[key] = (fingerprint, data)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        return data

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def warm(self, db_path: str) -> None:
        """Compute the main player's dashboard now, so opening it is instant.
        Meant for a background thread; never raises."""
        try:
            conn = open_db(db_path)
            try:
                user = get_settings(conn)["primary_user"]
                if user:
                    self.get(conn, [user])
            finally:
                conn.close()
        except Exception:  # a warm-up must never take the app down
            logger.exception("couldn't prepare the dashboard in advance")

    def warm_in_background(self, db_path: str) -> None:
        threading.Thread(target=self.warm, args=(db_path,), name="dashboard-warm",
                         daemon=True).start()
