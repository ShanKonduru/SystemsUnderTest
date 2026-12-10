"""The code graph's record (tables in db/schema.py). Everything in it is derived: `python -m repo_tracker graph
reset` empties it, and the next build replays the event log and the mirrors.

Structure, versioned along each repository's default branch. Its first-parent commits are numbered revisions
(revisions); a row is live at revision R when from_rev <= R and (to_rev IS NULL or to_rev > R).
  files      path, language, namespace, blob
  symbols    id "<path>::<qualname>", kind (class|function|method|test), name, lines, digest of its text
  code_refs  kind import (target = the text written) or call (source = caller qualname or "" for file level,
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
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from repo_tracker.db import Database, Rec
from repo_tracker.db import schema as t

VERSIONED = ("files", "symbols", "code_refs", "owners")


class GraphStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.db.transaction():
            yield

    def all(self, sql: str, args: Iterable[Any] = ()) -> list[Rec]:
        return self.db.all(sql, args)

    def run(self, sql: str, args: Iterable[Any] = ()) -> int:
        return self.db.run(sql, args)

    def many(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        self.db.many(sql, rows)

    # ------------------------------------------------------------------ cursors and revisions
    def cursor(self, repo: str, name: str) -> str | None:
        rows = self.all("SELECT value FROM graph_cursors WHERE repo = ? AND name = ?", (repo, name))
        return rows[0]["value"] if rows else None

    def set_cursor(self, repo: str, name: str, value: str) -> None:
        self.db.upsert(t.graph_cursors, [{"repo": repo, "name": name, "value": value}])

    def revisions(self, repo: str) -> list[Rec]:
        return self.all("SELECT * FROM revisions WHERE repo = ? ORDER BY rev", (repo,))

    def tip(self, repo: str) -> Rec | None:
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
        """Forget the repository's structure (a rewritten default branch shares no revision with the graph)."""
        for table in (*VERSIONED, "revisions", "commit_symbols"):
            self.run(f"DELETE FROM {table} WHERE repo = ?", (repo,))

    def clear(self, repo: str | None = None) -> None:
        """Empty the whole graph, history and cursors included (of one repository, or all): the next build
        replays the event log from the start."""
        with self.transaction():
            for table in t.GRAPH_TABLES:
                if repo is None:
                    self.run(f"DELETE FROM {table.name}")
                else:
                    self.run(f"DELETE FROM {table.name} WHERE repo = ?", (repo,))

    # ------------------------------------------------------------------ analyses
    def put_analysis(self, repo: str, kind: str, subject: str, data: dict[str, Any], provider: str | None,
                     model: str | None, created_at: str) -> None:
        self.db.upsert(t.analyses, [{"repo": repo, "kind": kind, "subject": subject, "provider": provider,
                                     "model": model, "created_at": created_at,
                                     "data": json.dumps(data, sort_keys=True)}])

    def analysis(self, repo: str, kind: str, subject: str) -> dict[str, Any] | None:
        rows = self.all("SELECT * FROM analyses WHERE repo = ? AND kind = ? AND subject = ?", (repo, kind, subject))
        if not rows:
            return None
        row = dict(rows[0])
        return {**json.loads(row.pop("data")), "_by": {k: row[k] for k in ("provider", "model", "created_at")}}

    # ------------------------------------------------------------------ history
    def put_json(self, table: str, keys: dict[str, Any], columns: dict[str, Any], snapshot: dict[str, Any]) -> None:
        self.db.upsert(t.metadata.tables[table], [{**keys, **columns, "snapshot": json.dumps(snapshot,
                                                                                            sort_keys=True)}])
