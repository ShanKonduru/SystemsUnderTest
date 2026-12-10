"""The tracker's SQLite record: the append-only event log, and the state it diffs against.

events      one row per thing that happened (seq is the consumers' cursor; id makes appends idempotent)
repos       each tracked repository and how its last sync went
refs        the branch and tag tips seen at the last sync
items       the last snapshot of each pull request, issue and release
cursors     where each host listing resumes (e.g. the newest updated_at seen)
http_cache  ETag and body of conditional GETs (a 304 costs no API quota)

State changes and the events they produce are written in one transaction, so a crash between the two cannot
lose an event; re-running a sync recomputes the same event ids and the duplicates are dropped.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    id          TEXT NOT NULL UNIQUE,
    repo        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    subject     TEXT NOT NULL,
    occurred_at TEXT,
    observed_at TEXT NOT NULL,
    payload     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_repo ON events (repo, seq);
CREATE INDEX IF NOT EXISTS events_kind ON events (kind, seq);
CREATE TABLE IF NOT EXISTS repos (
    key            TEXT PRIMARY KEY,
    provider       TEXT NOT NULL,
    name           TEXT NOT NULL,
    location       TEXT NOT NULL,
    default_branch TEXT,
    added_at       TEXT NOT NULL,
    last_sync_at   TEXT,
    last_ok_at     TEXT,
    last_error     TEXT
);
CREATE TABLE IF NOT EXISTS refs (
    repo TEXT NOT NULL,
    ref  TEXT NOT NULL,
    sha  TEXT NOT NULL,
    PRIMARY KEY (repo, ref)
);
CREATE TABLE IF NOT EXISTS items (
    repo     TEXT NOT NULL,
    kind     TEXT NOT NULL,
    key      TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    PRIMARY KEY (repo, kind, key)
);
CREATE TABLE IF NOT EXISTS cursors (
    repo  TEXT NOT NULL,
    name  TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (repo, name)
);
CREATE TABLE IF NOT EXISTS http_cache (
    url  TEXT PRIMARY KEY,
    etag TEXT NOT NULL,
    body TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class Event:
    repo: str
    kind: str
    subject: str                     # what it is about: a sha, refs/heads/x, pr#12, issue#7, release#123
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: str | None = None   # when it happened at the source, if the source says
    dedupe: str = ""                 # what makes two events with the same kind and subject different

    @property
    def id(self) -> str:
        raw = "\x1f".join((self.repo, self.kind, self.subject, self.dedupe))
        return hashlib.sha256(raw.encode()).hexdigest()[:32]


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, tuple(args)).fetchall()

    def _run(self, sql: str, args: Iterable[Any] = ()) -> int:
        with self._lock:
            return self._db.execute(sql, tuple(args)).rowcount

    # ------------------------------------------------------------------ events
    def append(self, events: Iterable[Event]) -> int:
        """Append events in order; returns how many were new (already-logged ids are skipped)."""
        added, observed = 0, now()
        for e in events:
            # checked first, not INSERT OR IGNORE: an ignored insert would still use up a seq number
            added += self._run(
                "INSERT INTO events (id, repo, kind, subject, occurred_at, observed_at, payload) "
                "SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM events WHERE id = ?)",
                (e.id, e.repo, e.kind, e.subject, e.occurred_at, observed, json.dumps(e.payload, sort_keys=True),
                 e.id))
        return added

    def events(self, after: int = 0, repo: str | None = None, kind: str | None = None,
               limit: int = 100) -> list[dict[str, Any]]:
        """Events with seq > after, oldest first. kind "pr.merged" matches exactly, "pr.*" matches a family."""
        sql, args = "SELECT * FROM events WHERE seq > ?", [after]
        if repo:
            sql += " AND repo = ?"
            args.append(repo)
        if kind:
            if kind.endswith(".*"):
                sql += " AND kind LIKE ?"
                args.append(kind[:-1] + "%")
            else:
                sql += " AND kind = ?"
                args.append(kind)
        sql += " ORDER BY seq LIMIT ?"
        args.append(limit)
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in self._all(sql, args)]

    def last_seq(self) -> int:
        return int(self._all("SELECT COALESCE(MAX(seq), 0) FROM events")[0][0])

    def count(self, repo: str | None = None) -> int:
        if repo:
            return int(self._all("SELECT COUNT(*) FROM events WHERE repo = ?", (repo,))[0][0])
        return int(self._all("SELECT COUNT(*) FROM events")[0][0])

    # ------------------------------------------------------------------ repositories
    def ensure_repo(self, key: str, provider: str, name: str, location: str) -> bool:
        """Register a repository; True when it is new."""
        return self._run("INSERT OR IGNORE INTO repos (key, provider, name, location, added_at) "
                         "VALUES (?, ?, ?, ?, ?)", (key, provider, name, location, now())) == 1

    def set_default_branch(self, key: str, branch: str | None) -> None:
        self._run("UPDATE repos SET default_branch = ? WHERE key = ?", (branch, key))

    def record_sync(self, key: str, error: str | None) -> None:
        stamp = now()
        if error:
            self._run("UPDATE repos SET last_sync_at = ?, last_error = ? WHERE key = ?", (stamp, error, key))
        else:
            self._run("UPDATE repos SET last_sync_at = ?, last_ok_at = ?, last_error = NULL WHERE key = ?",
                      (stamp, stamp, key))

    def repos(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._all("SELECT * FROM repos ORDER BY key")]

    def repo(self, key: str) -> dict[str, Any] | None:
        rows = self._all("SELECT * FROM repos WHERE key = ?", (key,))
        return dict(rows[0]) if rows else None

    # ------------------------------------------------------------------ refs
    def refs(self, repo: str) -> dict[str, str]:
        return {r["ref"]: r["sha"] for r in self._all("SELECT ref, sha FROM refs WHERE repo = ?", (repo,))}

    def replace_refs(self, repo: str, refs: dict[str, str]) -> None:
        self._run("DELETE FROM refs WHERE repo = ?", (repo,))
        for ref, sha in refs.items():
            self._run("INSERT INTO refs (repo, ref, sha) VALUES (?, ?, ?)", (repo, ref, sha))

    # ------------------------------------------------------------------ host items (PRs, issues, releases)
    def items(self, repo: str, kind: str) -> dict[str, dict[str, Any]]:
        rows = self._all("SELECT key, snapshot FROM items WHERE repo = ? AND kind = ?", (repo, kind))
        return {r["key"]: json.loads(r["snapshot"]) for r in rows}

    def put_item(self, repo: str, kind: str, key: str, snapshot: dict[str, Any]) -> None:
        self._run("INSERT OR REPLACE INTO items (repo, kind, key, snapshot) VALUES (?, ?, ?, ?)",
                  (repo, kind, key, json.dumps(snapshot, sort_keys=True)))

    def delete_item(self, repo: str, kind: str, key: str) -> None:
        self._run("DELETE FROM items WHERE repo = ? AND kind = ? AND key = ?", (repo, kind, key))

    # ------------------------------------------------------------------ cursors and the HTTP cache
    def cursor(self, repo: str, name: str) -> str | None:
        rows = self._all("SELECT value FROM cursors WHERE repo = ? AND name = ?", (repo, name))
        return rows[0]["value"] if rows else None

    def set_cursor(self, repo: str, name: str, value: str) -> None:
        self._run("INSERT OR REPLACE INTO cursors (repo, name, value) VALUES (?, ?, ?)", (repo, name, value))

    def cached(self, url: str) -> tuple[str, Any] | None:
        rows = self._all("SELECT etag, body FROM http_cache WHERE url = ?", (url,))
        return (rows[0]["etag"], json.loads(rows[0]["body"])) if rows else None

    def cache(self, url: str, etag: str, body: Any) -> None:
        self._run("INSERT OR REPLACE INTO http_cache (url, etag, body) VALUES (?, ?, ?)",
                  (url, etag, json.dumps(body)))
