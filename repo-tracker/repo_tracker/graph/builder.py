"""Keeps graph.db current: reads the event log (history) and walks the default branch in the mirror (structure).

One build of a repository:
1. history: every event after the graph's cursor -> commits, files they changed, pull requests and their commits,
   issues, releases, and "fixes #N" links from commit messages and pull request titles;
2. structure: the default branch's first-parent commits after the graph's tip, oldest first. Each one becomes a
   revision; only the files it changed are re-read and re-parsed, and only rows that really changed are closed and
   reopened. A rewritten default branch rewinds the graph to the newest revision the new line still has.

With TRACKER_GRAPH_HISTORY=tip a repository's first build parses only the current tip (one revision, faster on
long histories); later builds still add one revision per commit.
"""

from __future__ import annotations

import fnmatch
import re
from typing import Any

from repo_tracker.config import Settings
from repo_tracker.gitmirror import Mirror
from repo_tracker.graph.codeowners import LOCATIONS, parse_rules
from repo_tracker.graph.db import GraphStore
from repo_tracker.graph.languages import language_of, parse
from repo_tracker.repos import RepoSpec
from repo_tracker.store import Store

FIXES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b\s*:?\s*#(\d+)", re.IGNORECASE)
BATCH = 50   # revisions whose blobs are read in one go


def fixed_issues(text: str | None) -> set[int]:
    return {int(n) for n in FIXES.findall(text or "")}


class GraphBuilder:
    def __init__(self, settings: Settings, store: Store, graph: GraphStore) -> None:
        self.settings, self.store, self.graph = settings, store, graph

    def build(self, spec: RepoSpec, mirror: Mirror) -> dict[str, int]:
        return {"events": self.consume(spec.key), "revisions": self.advance(spec.key, mirror)}

    # ------------------------------------------------------------------ history, from the event log
    def consume(self, repo: str) -> int:
        after, total = int(self.graph.cursor(repo, "events") or 0), 0
        while batch := self.store.events(after=after, repo=repo, limit=500):
            with self.graph.transaction():
                for event in batch:
                    self._history(repo, event["kind"], event["payload"])
                after = batch[-1]["seq"]
                self.graph.set_cursor(repo, "events", str(after))
            total += len(batch)
        return total

    def _history(self, repo: str, kind: str, p: dict[str, Any]) -> None:
        g = self.graph
        if kind == "commit.added":
            g.run("INSERT OR REPLACE INTO commits (repo, sha, subject, message, author, email, committed_at, branch,"
                  " ref, merge, parents) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (repo, p["sha"], p["subject"], p["message"], p["author"]["name"], p["author"]["email"],
                   p["committed_at"], p.get("branch"), p.get("ref"), int(p.get("merge", False)),
                   " ".join(p["parents"])))
            g.many("INSERT OR REPLACE INTO commit_files (repo, sha, path, status, old_path) VALUES (?, ?, ?, ?, ?)",
                   [(repo, p["sha"], f["path"], f["status"], f.get("from")) for f in p["files"]])
            for issue in fixed_issues(p["message"]):
                g.run("INSERT OR IGNORE INTO fixes (repo, issue, kind, source) VALUES (?, ?, 'commit', ?)",
                      (repo, issue, p["sha"]))
        elif kind.startswith("pr."):
            g.put_json("pulls", {"repo": repo, "number": p["number"]},
                       {"state": p["state"], "head_ref": p.get("head_ref"), "head_sha": p.get("head_sha"),
                        "merge_commit_sha": p.get("merge_commit_sha")},
                       {k: v for k, v in p.items() if k not in ("changes", "before")})
            links = [("head", p.get("head_sha")), ("merge", p.get("merge_commit_sha"))]
            g.many("INSERT OR IGNORE INTO pull_commits (repo, number, sha, role) VALUES (?, ?, ?, ?)",
                   [(repo, p["number"], sha, role) for role, sha in links if sha])
            for issue in fixed_issues(f"{p.get('title')} {p.get('body') or ''}"):
                g.run("INSERT OR IGNORE INTO fixes (repo, issue, kind, source) VALUES (?, ?, 'pull', ?)",
                      (repo, issue, str(p["number"])))
        elif kind.startswith("issue."):
            g.put_json("issues", {"repo": repo, "number": p["number"]},
                       {"state": p["state"], "defect": int(bool(p.get("defect")))},
                       {k: v for k, v in p.items() if k != "changes"})
        elif kind == "release.deleted":
            g.run("DELETE FROM releases WHERE repo = ? AND id = ?", (repo, p["id"]))
        elif kind.startswith("release."):
            g.put_json("releases", {"repo": repo, "id": p["id"]},
                       {"tag": p["tag"], "published_at": p.get("published_at")},
                       {k: v for k, v in p.items() if k != "changes"})

    # ------------------------------------------------------------------ structure, from the mirror
    def advance(self, repo: str, mirror: Mirror) -> int:
        row = self.store.repo(repo)
        default = row["default_branch"] if row else None
        target = self.store.refs(repo).get(f"refs/heads/{default}") if default else None
        if target is None:
            return 0
        tip = self.graph.tip(repo)
        if tip is not None and tip["sha"] == target:
            return 0
        if tip is not None and not (mirror.has_commit(tip["sha"]) and mirror.is_ancestor(tip["sha"], target)):
            line = set(mirror.first_parents(target))
            keep = max((r["rev"] for r in self.graph.revisions(repo) if r["sha"] in line), default=None)
            with self.graph.transaction():
                if keep is None:
                    self.graph.reset(repo)
                else:
                    self.graph.rewind(repo, keep)
            tip = self.graph.tip(repo)
        if tip is None and self.settings.graph_history == "tip":
            info = mirror.commits([target])[0]
            commits = [{"sha": target, "committed_at": info["committed_at"], "subject": info["subject"],
                        "changes": [("A", path, blob) for path, blob in mirror.tree(target)]}]
        else:
            commits = mirror.changes(target, tip["sha"] if tip is not None else None)
        rev = tip["rev"] if tip is not None else 0
        for start in range(0, len(commits), BATCH):
            chunk = commits[start:start + BATCH]
            wanted = {blob for c in chunk for status, path, blob in c["changes"]
                      if status != "D" and self._readable(path)}
            blobs = mirror.blobs(sorted(wanted))
            for commit in chunk:
                rev += 1
                with self.graph.transaction():
                    self._apply(repo, rev, commit, blobs)
        return len(commits)

    def _excluded(self, path: str) -> bool:
        parts = path.split("/")
        for pattern in self.settings.graph_exclude:
            if any(ch in pattern for ch in "*?[") or "/" in pattern.strip("/"):
                if fnmatch.fnmatch(path, pattern):
                    return True
            elif pattern.strip("/") in parts[:-1] or pattern == path:
                return True
        return False

    def _readable(self, path: str) -> bool:
        return not self._excluded(path) and (language_of(path) is not None or path in LOCATIONS)

    def _apply(self, repo: str, rev: int, commit: dict[str, Any], blobs: dict[str, bytes]) -> None:
        g = self.graph
        sha = commit["sha"]
        g.run("INSERT INTO revisions (repo, rev, sha, committed_at, subject) VALUES (?, ?, ?, ?, ?)",
              (repo, rev, sha, commit["committed_at"], commit["subject"]))
        limit = self.settings.graph_max_file_kb * 1024
        for status, path, blob in commit["changes"]:
            if self._excluded(path):
                continue
            live = g.all("SELECT blob FROM files WHERE repo = ? AND path = ? AND to_rev IS NULL", (repo, path))
            if status != "D" and live and live[0]["blob"] == blob:
                continue
            data = blobs.get(blob) if status != "D" else None
            facts = parse(path, data) if data is not None and len(data) <= limit else None
            g.run("UPDATE files SET to_rev = ? WHERE repo = ? AND path = ? AND to_rev IS NULL", (rev, repo, path))
            if status != "D":
                g.run("INSERT INTO files (repo, path, lang, namespace, blob, from_rev) VALUES (?, ?, ?, ?, ?, ?)",
                      (repo, path, language_of(path), facts.namespace if facts else None, blob, rev))
            self._symbols(repo, rev, sha, path, facts)
            self._refs(repo, rev, path, facts)
            if path in LOCATIONS:
                g.run("UPDATE owners SET to_rev = ? WHERE repo = ? AND to_rev IS NULL", (rev, repo))
                text = (data or b"").decode("utf-8", "replace")
                g.many("INSERT INTO owners (repo, ord, pattern, owners, from_rev) VALUES (?, ?, ?, ?, ?)",
                       [(repo, i, pattern, " ".join(owners), rev)
                        for i, (pattern, owners) in enumerate(parse_rules(text))])

    def _symbols(self, repo: str, rev: int, sha: str, path: str, facts: Any) -> None:
        g = self.graph
        old = {r["id"]: r for r in g.all("SELECT id, kind, line_start, line_end, digest FROM symbols "
                                         "WHERE repo = ? AND path = ? AND to_rev IS NULL", (repo, path))}
        new = {f"{path}::{s.qualname}": s for s in (facts.symbols if facts else [])}
        # a row is kept while nothing about it changed; moved lines reopen it without counting as a change
        stale = {sid for sid, row in old.items() if sid not in new or (
            row["kind"], row["line_start"], row["line_end"], row["digest"]) != (
            new[sid].kind, new[sid].line_start, new[sid].line_end, new[sid].digest)}
        changes = [(sid, "removed") for sid in stale if sid not in new]
        changes += [(sid, "modified") for sid in stale if sid in new and old[sid]["digest"] != new[sid].digest]
        changes += [(sid, "added") for sid in new if sid not in old]
        g.many("UPDATE symbols SET to_rev = ? WHERE repo = ? AND id = ? AND to_rev IS NULL",
               [(rev, repo, sid) for sid in stale])
        g.many("INSERT INTO symbols (repo, id, path, kind, name, qualname, line_start, line_end, digest, from_rev) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               [(repo, sid, path, s.kind, s.name, s.qualname, s.line_start, s.line_end, s.digest, rev)
                for sid, s in new.items() if sid not in old or sid in stale])
        g.many("INSERT OR REPLACE INTO commit_symbols (repo, sha, rev, symbol, path, change) VALUES (?, ?, ?, ?, ?, ?)",
               [(repo, sha, rev, sid, path, change) for sid, change in changes])

    def _refs(self, repo: str, rev: int, path: str, facts: Any) -> None:
        g = self.graph
        old = {(r["kind"], r["source"], r["target"]) for r in g.all(
            "SELECT kind, source, target FROM refs WHERE repo = ? AND path = ? AND to_rev IS NULL", (repo, path))}
        new: set[tuple[str, str, str]] = set()
        if facts:
            new = {("import", "", t) for t in facts.imports} | {("call", src, t) for src, t in facts.calls}
        for kind, source, target in old - new:
            g.run("UPDATE refs SET to_rev = ? WHERE repo = ? AND path = ? AND kind = ? AND source = ? AND target = ? "
                  "AND to_rev IS NULL", (rev, repo, path, kind, source, target))
        g.many("INSERT INTO refs (repo, path, kind, source, target, from_rev) VALUES (?, ?, ?, ?, ?, ?)",
               [(repo, path, kind, source, target, rev) for kind, source, target in sorted(new - old)])
