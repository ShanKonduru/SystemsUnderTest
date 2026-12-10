"""The code graph's SQLite record (graph.db). Everything in it is derived: delete the file and the next build
replays the event log and the mirrors.

Structure, versioned along each repository's default branch. Its first-parent commits are numbered revisions
(revisions); a row is live at revision R when from_rev <= R and (to_rev IS NULL or to_rev > R).
  files      path, language, namespace, blob
  symbols    id "<path>::<qualname>", kind (class|function|method|test), name, lines, digest of its text
  refs       kind import (target = the text written) or call (source = caller qualname or "" for file level,
             target = callee name); resolved against the live files when queried
  owners     CODEOWNERS rules in order

History, from the event log (all branches):
  commits, commit_files       every logged commit and the files it changed
  commit_symbols              for default-branch revisions: symbols added, modified or removed
  pulls, pull_commits         pull requests and their head and merge commits
  issues                      issues, with the defect flag
  fixes                       issue <- commit or pull request ("fixes #12" and the like)
  releases                    published releases

Analyses, written by the enricher (an LLM; see enrich/): commit and pull request summaries, issue analyses.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
    repo TEXT NOT NULL, rev INTEGER NOT NULL, sha TEXT NOT NULL, committed_at TEXT, subject TEXT,
    PRIMARY KEY (repo, rev)
);
CREATE INDEX IF NOT EXISTS revisions_sha ON revisions (repo, sha);
CREATE TABLE IF NOT EXISTS files (
    repo TEXT NOT NULL, path TEXT NOT NULL, lang TEXT, namespace TEXT, blob TEXT NOT NULL,
    from_rev INTEGER NOT NULL, to_rev INTEGER
);
CREATE INDEX IF NOT EXISTS files_path ON files (repo, path, to_rev);
CREATE TABLE IF NOT EXISTS symbols (
    repo TEXT NOT NULL, id TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
    qualname TEXT NOT NULL, line_start INTEGER NOT NULL, line_end INTEGER NOT NULL, digest TEXT NOT NULL,
    from_rev INTEGER NOT NULL, to_rev INTEGER
);
CREATE INDEX IF NOT EXISTS symbols_name ON symbols (repo, name);
CREATE INDEX IF NOT EXISTS symbols_path ON symbols (repo, path, to_rev);
CREATE INDEX IF NOT EXISTS symbols_id ON symbols (repo, id);
CREATE TABLE IF NOT EXISTS refs (
    repo TEXT NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL,
    from_rev INTEGER NOT NULL, to_rev INTEGER
);
CREATE INDEX IF NOT EXISTS refs_target ON refs (repo, kind, target);
CREATE INDEX IF NOT EXISTS refs_path ON refs (repo, path, to_rev);
CREATE TABLE IF NOT EXISTS owners (
    repo TEXT NOT NULL, ord INTEGER NOT NULL, pattern TEXT NOT NULL, owners TEXT NOT NULL,
    from_rev INTEGER NOT NULL, to_rev INTEGER
);
CREATE TABLE IF NOT EXISTS commits (
    repo TEXT NOT NULL, sha TEXT NOT NULL, subject TEXT, message TEXT, author TEXT, email TEXT,
    committed_at TEXT, branch TEXT, ref TEXT, merge INTEGER NOT NULL, parents TEXT NOT NULL,
    PRIMARY KEY (repo, sha)
);
CREATE INDEX IF NOT EXISTS commits_branch ON commits (repo, branch);
CREATE TABLE IF NOT EXISTS commit_files (
    repo TEXT NOT NULL, sha TEXT NOT NULL, path TEXT NOT NULL, status TEXT NOT NULL, old_path TEXT,
    PRIMARY KEY (repo, sha, path)
);
CREATE INDEX IF NOT EXISTS commit_files_path ON commit_files (repo, path);
CREATE TABLE IF NOT EXISTS commit_symbols (
    repo TEXT NOT NULL, sha TEXT NOT NULL, rev INTEGER NOT NULL, symbol TEXT NOT NULL, path TEXT NOT NULL,
    change TEXT NOT NULL, PRIMARY KEY (repo, rev, symbol)
);
CREATE INDEX IF NOT EXISTS commit_symbols_symbol ON commit_symbols (repo, symbol);
CREATE TABLE IF NOT EXISTS pulls (
    repo TEXT NOT NULL, number INTEGER NOT NULL, state TEXT NOT NULL, head_ref TEXT, head_sha TEXT,
    merge_commit_sha TEXT, snapshot TEXT NOT NULL, PRIMARY KEY (repo, number)
);
CREATE TABLE IF NOT EXISTS pull_commits (
    repo TEXT NOT NULL, number INTEGER NOT NULL, sha TEXT NOT NULL, role TEXT NOT NULL,
    PRIMARY KEY (repo, number, sha, role)
);
CREATE INDEX IF NOT EXISTS pull_commits_sha ON pull_commits (repo, sha);
CREATE TABLE IF NOT EXISTS issues (
    repo TEXT NOT NULL, number INTEGER NOT NULL, state TEXT NOT NULL, defect INTEGER NOT NULL,
    snapshot TEXT NOT NULL, PRIMARY KEY (repo, number)
);
CREATE TABLE IF NOT EXISTS fixes (
    repo TEXT NOT NULL, issue INTEGER NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (repo, issue, kind, source)
);
CREATE TABLE IF NOT EXISTS releases (
    repo TEXT NOT NULL, id INTEGER NOT NULL, tag TEXT NOT NULL, published_at TEXT, snapshot TEXT NOT NULL,
    PRIMARY KEY (repo, id)
);
CREATE TABLE IF NOT EXISTS analyses (
    repo TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL, provider TEXT, model TEXT,
    created_at TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (repo, kind, subject)
);
CREATE TABLE IF NOT EXISTS cursors (
    repo TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (repo, name)
);
"""

VERSIONED = ("files", "symbols", "refs", "owners")


class GraphStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def all(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, tuple(args)).fetchall()

    def run(self, sql: str, args: Iterable[Any] = ()) -> int:
        with self.lock:
            return self.db.execute(sql, tuple(args)).rowcount

    def many(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self.lock:
            self.db.executemany(sql, [tuple(r) for r in rows])

    # ------------------------------------------------------------------ cursors and revisions
    def cursor(self, repo: str, name: str) -> str | None:
        rows = self.all("SELECT value FROM cursors WHERE repo = ? AND name = ?", (repo, name))
        return rows[0]["value"] if rows else None

    def set_cursor(self, repo: str, name: str, value: str) -> None:
        self.run("INSERT OR REPLACE INTO cursors (repo, name, value) VALUES (?, ?, ?)", (repo, name, value))

    def revisions(self, repo: str) -> list[sqlite3.Row]:
        return self.all("SELECT * FROM revisions WHERE repo = ? ORDER BY rev", (repo,))

    def tip(self, repo: str) -> sqlite3.Row | None:
        rows = self.all("SELECT * FROM revisions WHERE repo = ? ORDER BY rev DESC LIMIT 1", (repo,))
        return rows[0] if rows else None

    def rev_of(self, repo: str, sha: str) -> int | None:
        rows = self.all("SELECT rev FROM revisions WHERE repo = ? AND sha = ?", (repo, sha))
        return int(rows[0]["rev"]) if rows else None

    def rewind(self, repo: str, rev: int) -> None:
        """Forget every revision after rev (the default branch was rewritten past it)."""
        for table in VERSIONED:
            self.run(f"DELETE FROM {table} WHERE repo = ? AND from_rev > ?", (repo, rev))
            self.run(f"UPDATE {table} SET to_rev = NULL WHERE repo = ? AND to_rev > ?", (repo, rev))
        self.run("DELETE FROM commit_symbols WHERE repo = ? AND rev > ?", (repo, rev))
        self.run("DELETE FROM revisions WHERE repo = ? AND rev > ?", (repo, rev))

    def reset(self, repo: str) -> None:
        for table in (*VERSIONED, "revisions", "commit_symbols"):
            self.run(f"DELETE FROM {table} WHERE repo = ?", (repo,))

    # ------------------------------------------------------------------ analyses
    def put_analysis(self, repo: str, kind: str, subject: str, data: dict[str, Any], provider: str | None,
                     model: str | None, created_at: str) -> None:
        self.run("INSERT OR REPLACE INTO analyses (repo, kind, subject, provider, model, created_at, data) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (repo, kind, subject, provider, model, created_at, json.dumps(data, sort_keys=True)))

    def analysis(self, repo: str, kind: str, subject: str) -> dict[str, Any] | None:
        rows = self.all("SELECT * FROM analyses WHERE repo = ? AND kind = ? AND subject = ?", (repo, kind, subject))
        if not rows:
            return None
        row = dict(rows[0])
        return {**json.loads(row.pop("data")), "_by": {k: row[k] for k in ("provider", "model", "created_at")}}

    # ------------------------------------------------------------------ history
    def put_json(self, table: str, keys: dict[str, Any], columns: dict[str, Any], snapshot: dict[str, Any]) -> None:
        values = {**keys, **columns, "snapshot": json.dumps(snapshot, sort_keys=True)}
        names = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        self.run(f"INSERT OR REPLACE INTO {table} ({names}) VALUES ({marks})", values.values())
