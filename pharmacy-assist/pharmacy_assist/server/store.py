"""The system of record: SQLite (``data/server/pharmacy.db``).

Users, medicines and recipients come from the seed and are read-only. What changes is stored here: the on-hand count
of every stocked bin, the dispenses, sessions and one-time sign-in tickets, failed password counts, the station's
events, and the activity log. A test reads it (through the API or the file, read-only) to check what really happened.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pharmacy_assist import seed

SCHEMA = """
CREATE TABLE IF NOT EXISTS stock (bin TEXT PRIMARY KEY, medicine_id TEXT, on_hand INTEGER);
CREATE TABLE IF NOT EXISTS dispenses (id TEXT PRIMARY KEY, created TEXT, username TEXT, medicine_id TEXT, bin TEXT,
    quantity INTEGER, recipient_id TEXT, witness TEXT, status TEXT, steps TEXT, count_entered INTEGER,
    expected_count INTEGER, discrepancy INTEGER, completed TEXT);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, username TEXT, method TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS tickets (ticket TEXT PRIMARY KEY, username TEXT, method TEXT, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS failures (username TEXT PRIMARY KEY, count INTEGER);
CREATE TABLE IF NOT EXISTS station_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS activity (seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, username TEXT, kind TEXT,
    detail TEXT);
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value INTEGER);
"""


class Store:
    def __init__(self, path: Path, today: date) -> None:
        self.path, self.today = path, today
        self._lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(SCHEMA)
            empty = db.execute("SELECT COUNT(*) FROM stock").fetchone()[0] == 0
        if empty:
            self.reset()

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path)
            conn.row_factory = sqlite3.Row
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def now(self) -> str:
        """The fixed "today" with the real time of day, so records sort but dates are reproducible."""
        return f"{self.today.isoformat()} {datetime.now().strftime('%H:%M:%S')}"

    def reset(self) -> None:
        with self.db() as db:
            for table in ("stock", "dispenses", "sessions", "tickets", "failures", "station_events", "activity", "meta"):
                db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM sqlite_sequence")
            db.executemany("INSERT INTO stock VALUES (?, ?, ?)",
                           [(b, m.id, n) for m in seed.MEDICINES for b, n in m.stock])
            db.executemany("INSERT INTO meta VALUES (?, ?)", [("twin_cursor", -1), ("next_dispense", 1)])
        self.log("system", "reset", "seed data restored")

    # ── small accessors ─────────────────────────────────────────────────────
    def meta(self, name: str) -> int:
        with self.db() as db:
            return int(db.execute("SELECT value FROM meta WHERE name = ?", (name,)).fetchone()[0])

    def set_meta(self, name: str, value: int) -> None:
        with self.db() as db:
            db.execute("UPDATE meta SET value = ? WHERE name = ?", (value, name))

    def log(self, username: str, kind: str, detail: str) -> None:
        with self.db() as db:
            db.execute("INSERT INTO activity (at, username, kind, detail) VALUES (?, ?, ?, ?)",
                       (self.now(), username, kind, detail))

    def activity(self, after: int = 0) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM activity WHERE seq > ? ORDER BY seq", (after,)).fetchall()
        return [dict(r) for r in rows]

    def on_hand(self, bin_id: str) -> int:
        with self.db() as db:
            row = db.execute("SELECT on_hand FROM stock WHERE bin = ?", (bin_id,)).fetchone()
        return int(row[0]) if row else 0

    def stock(self) -> dict[str, int]:
        with self.db() as db:
            return {r["bin"]: r["on_hand"] for r in db.execute("SELECT * FROM stock ORDER BY bin")}

    def add_station_event(self, body: dict[str, Any]) -> int:
        with self.db() as db:
            cur = db.execute("INSERT INTO station_events (at, body) VALUES (?, ?)", (self.now(), json.dumps(body)))
            return int(cur.lastrowid or 0)

    def station_events(self, since: int) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT seq, at, body FROM station_events WHERE seq > ? ORDER BY seq", (since,)).fetchall()
        return [{"seq": r["seq"], "at": r["at"], **json.loads(r["body"])} for r in rows]

    def last_station_event(self) -> int:
        with self.db() as db:
            return int(db.execute("SELECT COALESCE(MAX(seq), 0) FROM station_events").fetchone()[0])
