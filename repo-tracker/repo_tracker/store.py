"""The tracker's record: the append-only event log, and the state it diffs against (tables in db/schema.py).

State changes and the events they produce are written in one transaction, so a crash between the two cannot
lose an event; re-running a sync recomputes the same event ids and the duplicates are dropped.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from repo_tracker.db import Database, Rec
from repo_tracker.db import schema as t

APPEND_CHUNK = 500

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
    def __init__(self, db: Database) -> None:
        self.db = db

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.db.transaction():
            yield

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[Rec]:
        return self.db.all(sql, args)

    def _run(self, sql: str, args: Iterable[Any] = ()) -> int:
        return self.db.run(sql, args)

    # ------------------------------------------------------------------ events
    def append(self, events: Iterable[Event]) -> int:
        """Append events in order; returns how many were new (already-logged ids are skipped, and use up no seq)."""
        observed, added = now(), 0
        pending = list(events)
        with self.db.transaction():
            for start in range(0, len(pending), APPEND_CHUNK):
                chunk, rows = pending[start:start + APPEND_CHUNK], []
                ids = [e.id for e in chunk]
                marks = ", ".join("?" * len(ids))
                seen = {r["id"] for r in self._all(f"SELECT id FROM events WHERE id IN ({marks})", ids)}
                for e in chunk:
                    if e.id in seen:
                        continue
                    seen.add(e.id)
                    rows.append({"id": e.id, "repo": e.repo, "kind": e.kind, "subject": e.subject,
                                 "occurred_at": e.occurred_at, "observed_at": observed,
                                 "payload": json.dumps(e.payload, sort_keys=True)})
                for row in rows:     # one at a time, in order: seq follows the order the events were given
                    self.db.execute(t.events.insert(), row)
                added += len(rows)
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
        return self.db.insert_ignore(t.repos, [{"key": key, "provider": provider, "name": name,
                                                 "location": location, "added_at": now()}]) == 1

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
        with self.db.transaction():
            self._run("DELETE FROM refs WHERE repo = ?", (repo,))
            self.db.many("INSERT INTO refs (repo, ref, sha) VALUES (?, ?, ?)",
                         [(repo, ref, sha) for ref, sha in refs.items()])

    # ------------------------------------------------------------------ host items (PRs, issues, releases)
    def items(self, repo: str, kind: str) -> dict[str, dict[str, Any]]:
        rows = self._all("SELECT key, snapshot FROM items WHERE repo = ? AND kind = ?", (repo, kind))
        return {r["key"]: json.loads(r["snapshot"]) for r in rows}

    def put_item(self, repo: str, kind: str, key: str, snapshot: dict[str, Any]) -> None:
        self.db.upsert(t.items, [{"repo": repo, "kind": kind, "key": key,
                                  "snapshot": json.dumps(snapshot, sort_keys=True)}])

    def delete_item(self, repo: str, kind: str, key: str) -> None:
        self._run("DELETE FROM items WHERE repo = ? AND kind = ? AND key = ?", (repo, kind, key))

    # ------------------------------------------------------------------ cursors and the HTTP cache
    def cursor(self, repo: str, name: str) -> str | None:
        rows = self._all("SELECT value FROM cursors WHERE repo = ? AND name = ?", (repo, name))
        return rows[0]["value"] if rows else None

    def set_cursor(self, repo: str, name: str, value: str) -> None:
        self.db.upsert(t.cursors, [{"repo": repo, "name": name, "value": value}])

    def cached(self, url: str) -> tuple[str, Any] | None:
        rows = self._all("SELECT etag, body FROM http_cache WHERE url = ?", (url,))
        return (rows[0]["etag"], json.loads(rows[0]["body"])) if rows else None

    def cache(self, url: str, etag: str, body: Any) -> None:
        self.db.upsert(t.http_cache, [{"url": url, "etag": etag, "body": json.dumps(body)}])
