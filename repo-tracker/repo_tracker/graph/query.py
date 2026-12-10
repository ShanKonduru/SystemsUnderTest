"""Questions to the code graph, each answered as of a revision (at= a branch, tag or sha; default: the tip).

Imports and calls are stored as written and resolved here against the files live at that revision:
- an import resolves to repository files (Python modules and packages, relative JS/TS and C++ includes, Java
  classes and packages, C# namespaces); anything else is external;
- a call names only the callee, so a caller is matched to a symbol with a confidence: same_file, imports (the
  caller's file imports the symbol's file), same_namespace (Java/C#), unique_name (the only symbol with that name).
  Calls that fit none of these are counted as ambiguous, not listed.
"""

from __future__ import annotations

import json
import posixpath
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from repo_tracker.gitmirror import Mirror
from repo_tracker.graph.codeowners import owners_of
from repo_tracker.graph.db import GraphStore
from repo_tracker.graph.suspects import (
    DATA_EXTENSIONS,
    MAX_DATA_BYTES,
    RECENT_REVISIONS,
    data_file,
    mentioned_versions,
    rank,
    words,
)

LIVE = "from_rev <= ? AND (to_rev IS NULL OR to_rev > ?)"
JS_EXTENSIONS = (".ts", ".tsx", ".js", ".mjs", ".cjs", ".jsx", ".mts", ".cts")
MAX_TARGETS = 50
MAX_READ_LINES = 400
TEST_DEPTH = 3
REEXPORT_DEPTH = 3


class NotFound(LookupError):
    pass


@dataclass
class FileIndex:
    """The files live at one revision, indexed for import resolution."""
    langs: dict[str, str | None]
    by_name: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    namespaces: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    def suffix(self, suffix: str, near: str) -> list[str]:
        name = suffix.rsplit("/", 1)[-1]
        hits = [p for p in self.by_name.get(name, []) if p == suffix or p.endswith("/" + suffix)]
        if not hits:
            return []
        # the candidate closest to the importer: a monorepo has many "utils.py"
        return [max(hits, key=lambda p: (len(posixpath.commonpath([p, near])), p))]


def resolve(target: str, importer: str, lang: str | None, index: FileIndex) -> list[str]:
    base = posixpath.dirname(importer)
    if lang == "python":
        if target.startswith("."):
            level = len(target) - len(target.lstrip("."))
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            parts = [p for p in target[level:].split(".") if p]
            for n in (len(parts), len(parts) - 1):
                stem = posixpath.join(base, *parts[:n]) if n > 0 else base
                for cand in (stem + ".py", posixpath.join(stem, "__init__.py")):
                    if cand.lstrip("/") in index.langs:
                        return [cand.lstrip("/")]
            return []
        parts = target.split(".")
        for n in (len(parts), len(parts) - 1):
            if n == 0:
                break
            stem = "/".join(parts[:n])
            for cand in (stem + ".py", stem + "/__init__.py"):
                if hits := index.suffix(cand, importer):
                    return hits
        return []
    if lang in ("javascript", "typescript", "tsx"):
        if not target.startswith("."):
            return []
        stem = posixpath.normpath(posixpath.join(base, target))
        bare = posixpath.splitext(stem)[0] if stem.endswith((".js", ".mjs", ".cjs", ".jsx")) else stem
        for cand in (stem, *(bare + e for e in JS_EXTENSIONS), *(stem + "/index" + e for e in JS_EXTENSIONS)):
            if cand in index.langs:
                return [cand]
        return []
    if lang == "cpp":
        cand = posixpath.normpath(posixpath.join(base, target))
        return [cand] if cand in index.langs else index.suffix(target, importer)
    if lang == "java":
        if target.endswith(".*"):
            return index.namespaces.get(target[:-2], [])[:MAX_TARGETS]
        parts = target.split(".")
        for n in range(len(parts), 0, -1):
            if hits := index.suffix("/".join(parts[:n]) + ".java", importer):
                return hits
        return []
    if lang == "csharp":
        return index.namespaces.get(target, [])[:MAX_TARGETS]
    return []


class GraphQuery:
    def __init__(self, graph: GraphStore, mirror: Mirror) -> None:
        self.g, self.mirror = graph, mirror
        self._indexes: dict[tuple[str, int], FileIndex] = {}
        self._imports: dict[tuple[str, int, str], set[str]] = {}

    # ------------------------------------------------------------------ revisions
    def rev(self, repo: str, at: str | None = None) -> dict[str, Any]:
        """The revision a branch, tag or sha names: the newest default-branch revision it contains."""
        if at is None:
            tip = self.g.tip(repo)
            if tip is None:
                raise NotFound(f"{repo} has no code graph yet")
            return dict(tip)
        sha = self.mirror.rev_parse(at)
        if sha is None:
            raise NotFound(f"{at!r} is not a branch, tag or commit of {repo}")
        revs = {r["sha"]: r for r in self.g.revisions(repo)}
        if sha in revs:
            return dict(revs[sha])
        for ancestor in reversed(self.mirror.first_parents(sha)):
            if ancestor in revs:
                return dict(revs[ancestor])
        raise NotFound(f"{at!r} shares no history with {repo}'s graph")

    def _live(self, table: str, repo: str, rev: int, where: str = "", args: tuple[Any, ...] = (),
              columns: str = "*") -> list[dict[str, Any]]:
        sql = f"SELECT {columns} FROM {table} WHERE repo = ? AND {LIVE}" + (f" AND {where}" if where else "")
        return [dict(r) for r in self.g.all(sql, (repo, rev, rev, *args))]

    def index(self, repo: str, rev: int) -> FileIndex:
        key = (repo, rev)
        if key not in self._indexes:
            if len(self._indexes) > 8:
                self._indexes.clear()
                self._imports.clear()
            rows = self._live("files", repo, rev, columns="path, lang, namespace")
            index = FileIndex({r["path"]: r["lang"] for r in rows})
            for r in rows:
                index.by_name[r["path"].rsplit("/", 1)[-1]].append(r["path"])
                if r["namespace"]:
                    index.namespaces[r["namespace"]].append(r["path"])
            self._indexes[key] = index
        return self._indexes[key]

    def _direct_imports(self, repo: str, rev: int, path: str) -> set[str]:
        index = self.index(repo, rev)
        targets = self._live("code_refs", repo, rev, "path = ? AND kind = 'import'", (path,), "target")
        return {hit for t in targets for hit in resolve(t["target"], path, index.langs.get(path), index)}

    def imports_of(self, repo: str, rev: int, path: str) -> set[str]:
        """Files a file imports, following re-exports: importing a package's __init__.py or a folder's index.js
        also reaches what that file imports (a few levels deep)."""
        key = (repo, rev, path)
        if key not in self._imports:
            found = self._direct_imports(repo, rev, path)
            frontier = {f for f in found if _reexports(f)}
            for _ in range(REEXPORT_DEPTH):
                nxt = set()
                for f in frontier:
                    more = self._direct_imports(repo, rev, f) - found
                    found |= more
                    nxt |= {m for m in more if _reexports(m)}
                frontier = nxt
            found.discard(path)
            self._imports[key] = found
        return self._imports[key]

    # ------------------------------------------------------------------ structure
    def stats(self, repo: str, at: str | None = None) -> dict[str, Any]:
        r = self.rev(repo, at)
        rev = r["rev"]
        langs = self._live("files", repo, rev, columns="lang, COUNT(*) AS n", where="1 = 1 GROUP BY lang")
        kinds = self._live("symbols", repo, rev, columns="kind, COUNT(*) AS n", where="1 = 1 GROUP BY kind")
        refs = self._live("code_refs", repo, rev, columns="kind, COUNT(*) AS n", where="1 = 1 GROUP BY kind")
        return {"repo": repo, "rev": rev, "sha": r["sha"], "committed_at": r["committed_at"],
                "revisions": len(self.g.revisions(repo)),
                "files": {(x["lang"] or "other"): x["n"] for x in langs},
                "symbols": {x["kind"]: x["n"] for x in kinds}, "refs": {x["kind"]: x["n"] for x in refs}}

    def find(self, repo: str, q: str, at: str | None = None, kind: str | None = None,
             limit: int = 50) -> list[dict[str, Any]]:
        """Symbols whose name, qualified name or id match q (exactly, or with * as a wildcard)."""
        rev = self.rev(repo, at)["rev"]
        if "*" in q:
            like = q.replace("%", r"\%").replace("_", r"\_").replace("*", "%")
            where, args = r"(name LIKE ? ESCAPE '\' OR qualname LIKE ? ESCAPE '\' OR id LIKE ? ESCAPE '\')", (like,) * 3
        else:
            where, args = "(name = ? OR qualname = ? OR id = ?)", (q, q, q)
        if kind:
            where += " AND kind = ?"
            args = (*args, kind)
        rows = self._live("symbols", repo, rev, where + " ORDER BY path, line_start LIMIT ?", (*args, limit))
        return [_symbol(r) for r in rows]

    def _symbol_row(self, repo: str, rev: int, sid: str) -> dict[str, Any]:
        rows = self._live("symbols", repo, rev, "id = ?", (sid,))
        if not rows:
            raise NotFound(f"no symbol {sid!r} at revision {rev}")
        return rows[0]

    def _caller_symbol(self, repo: str, rev: int, path: str, source: str) -> dict[str, Any]:
        if not source:
            return {"id": path, "kind": "file", "path": path}
        rows = self._live("symbols", repo, rev, "id = ?", (f"{path}::{source}",))
        return _symbol(rows[0]) if rows else {"id": f"{path}::{source}", "kind": "unknown", "path": path}

    def callers(self, repo: str, sid: str, at: str | None = None) -> dict[str, Any]:
        rev = self.rev(repo, at)["rev"]
        return self._callers(repo, rev, self._symbol_row(repo, rev, sid))

    def _callers(self, repo: str, rev: int, s: dict[str, Any]) -> dict[str, Any]:
        index = self.index(repo, rev)
        same_name = len(self._live("symbols", repo, rev, "name = ?", (s["name"],), "id"))
        namespace = self._live("files", repo, rev, "path = ?", (s["path"],), "namespace")
        own_ns = namespace[0]["namespace"] if namespace else None
        out, ambiguous = [], 0
        for ref in self._live("code_refs", repo, rev, "kind = 'call' AND target = ?", (s["name"],), "path, source"):
            if ref["path"] == s["path"] and f"{ref['path']}::{ref['source']}" == s["id"]:
                continue                                  # recursion
            caller_file = self._live("files", repo, rev, "path = ?", (ref["path"],), "namespace")
            if ref["path"] == s["path"]:
                how = "same_file"
            elif s["path"] in self.imports_of(repo, rev, ref["path"]):
                how = "imports"
            elif own_ns and caller_file and caller_file[0]["namespace"] == own_ns and \
                    index.langs.get(ref["path"]) in ("java", "csharp"):
                how = "same_namespace"
            elif same_name == 1:
                how = "unique_name"
            else:
                ambiguous += 1
                continue
            out.append({**self._caller_symbol(repo, rev, ref["path"], ref["source"]), "confidence": how})
        out.sort(key=lambda c: c["id"])
        return {"symbol": s["id"], "rev": rev, "callers": out, "ambiguous": ambiguous}

    def callees(self, repo: str, sid: str, at: str | None = None) -> dict[str, Any]:
        rev = self.rev(repo, at)["rev"]
        s = self._symbol_row(repo, rev, sid)
        imported = self.imports_of(repo, rev, s["path"])
        out = []
        for ref in self._live("code_refs", repo, rev, "kind = 'call' AND path = ? AND source = ?",
                              (s["path"], s["qualname"]), "target"):
            matches = self._live("symbols", repo, rev, "name = ? AND kind != 'test'", (ref["target"],),
                                 "id, path")
            local = [m["id"] for m in matches if m["path"] == s["path"]]
            via_import = [m["id"] for m in matches if m["path"] in imported]
            if local:
                hit, how = local, "same_file"
            elif via_import:
                hit, how = via_import, "imports"
            elif len(matches) == 1:
                hit, how = [matches[0]["id"]], "unique_name"
            else:
                hit, how = [], "external" if not matches else "ambiguous"
            out.append({"name": ref["target"], "symbols": hit, "confidence": how})
        out.sort(key=lambda c: c["name"])
        return {"symbol": sid, "rev": rev, "callees": out}

    def tests_for(self, repo: str, sid: str, at: str | None = None) -> dict[str, Any]:
        """Tests that call the symbol, directly or through up to TEST_DEPTH callers."""
        rev = self.rev(repo, at)["rev"]
        start = self._symbol_row(repo, rev, sid)
        tests: dict[str, dict[str, Any]] = {}
        frontier, seen = [start], {sid}
        for depth in range(1, TEST_DEPTH + 1):
            nxt = []
            for s in frontier:
                for c in self._callers(repo, rev, s)["callers"]:
                    if c["id"] in seen or c["kind"] in ("file", "unknown"):
                        continue
                    seen.add(c["id"])
                    if c["kind"] == "test":
                        tests[c["id"]] = {**c, "depth": depth}
                    else:
                        nxt.append(self._symbol_row(repo, rev, c["id"]))
            frontier = nxt
        return {"symbol": sid, "rev": rev, "tests": sorted(tests.values(), key=lambda t: (t["depth"], t["id"]))}

    def owners(self, repo: str, rev: int, path: str) -> list[str]:
        rules = self._live("owners", repo, rev, "1 = 1 ORDER BY ord", columns="pattern, owners")
        return owners_of(path, [(r["pattern"], r["owners"].split()) for r in rules])

    def symbol(self, repo: str, sid: str, at: str | None = None) -> dict[str, Any]:
        r = self.rev(repo, at)
        s = self._symbol_row(repo, r["rev"], sid)
        first = self.g.all("SELECT MIN(from_rev) AS rev FROM symbols WHERE repo = ? AND id = ?", (repo, sid))[0]["rev"]
        introduced = self.g.all("SELECT rev, sha, committed_at, subject FROM revisions WHERE repo = ? AND rev = ?",
                                (repo, first))
        at_ref = r["sha"]
        return {**_symbol(s), "rev": r["rev"], "owners": self.owners(repo, r["rev"], s["path"]),
                "introduced": dict(introduced[0]) if introduced else None,
                "callers": self.callers(repo, sid, at_ref)["callers"],
                "callees": self.callees(repo, sid, at_ref)["callees"],
                "tests": self.tests_for(repo, sid, at_ref)["tests"],
                "history": self.history(repo, symbol=sid)}

    def file(self, repo: str, path: str, at: str | None = None) -> dict[str, Any]:
        r = self.rev(repo, at)
        rev = r["rev"]
        rows = self._live("files", repo, rev, "path = ?", (path,))
        if not rows:
            raise NotFound(f"no file {path!r} at revision {rev}")
        index = self.index(repo, rev)
        targets = [t["target"] for t in self._live("code_refs", repo, rev, "path = ? AND kind = 'import' ORDER BY target",
                                                   (path,), "target")]
        imports = [{"target": t, "files": resolve(t, path, rows[0]["lang"], index)} for t in targets]
        stem = posixpath.splitext(path.rsplit("/", 1)[-1])[0]
        namespace = rows[0]["namespace"]
        candidates = self._live("code_refs", repo, rev,
                                "kind = 'import' AND (target LIKE ? OR target = ?)" if namespace else
                                "kind = 'import' AND target LIKE ?",
                                (f"%{stem}%", namespace) if namespace else (f"%{stem}%",), "DISTINCT path")
        importers = sorted(c["path"] for c in candidates if path in self.imports_of(repo, rev, c["path"]))
        symbols = self._live("symbols", repo, rev, "path = ? ORDER BY line_start", (path,))
        return {"path": path, "lang": rows[0]["lang"], "namespace": rows[0]["namespace"], "blob": rows[0]["blob"],
                "rev": rev, "owners": self.owners(repo, rev, path), "symbols": [_symbol(s) for s in symbols],
                "imports": imports, "importers": importers, "history": self.history(repo, path=path)}

    # ------------------------------------------------------------------ history
    def history(self, repo: str, path: str | None = None, symbol: str | None = None,
                limit: int = 50) -> list[dict[str, Any]]:
        """Commits that changed a file (any branch) or a symbol (default branch), newest first."""
        if symbol:
            rows = self.g.all("SELECT cs.sha, cs.change, r.committed_at, r.subject FROM commit_symbols cs "
                              "JOIN revisions r ON r.repo = cs.repo AND r.rev = cs.rev "
                              "WHERE cs.repo = ? AND cs.symbol = ? ORDER BY cs.rev DESC LIMIT ?", (repo, symbol, limit))
        else:
            rows = self.g.all("SELECT cf.sha, cf.status AS change, c.committed_at, c.subject, c.branch "
                              "FROM commit_files cf JOIN commits c ON c.repo = cf.repo AND c.sha = cf.sha "
                              "WHERE cf.repo = ? AND (cf.path = ? OR cf.old_path = ?) "
                              "ORDER BY c.committed_at DESC NULLS LAST LIMIT ?", (repo, path, path, limit))
        return [{**dict(r), "pulls": self._pulls_of(repo, r["sha"])} for r in rows]

    def _pulls_of(self, repo: str, sha: str) -> list[int]:
        rows = self.g.all("SELECT DISTINCT number FROM pull_commits WHERE repo = ? AND sha = ? UNION "
                          "SELECT p.number FROM pulls p JOIN commits c ON c.repo = p.repo AND c.branch = p.head_ref "
                          "WHERE p.repo = ? AND c.sha = ? ORDER BY 1", (repo, sha, repo, sha))
        return [r[0] for r in rows]

    def _commit_brief(self, repo: str, sha: str) -> dict[str, Any]:
        rows = self.g.all("SELECT sha, subject, author, committed_at, branch, merge FROM commits "
                          "WHERE repo = ? AND sha = ?", (repo, sha))
        return {**dict(rows[0]), "merge": bool(rows[0]["merge"])} if rows else {"sha": sha}

    def _released_in(self, repo: str, sha: str) -> dict[str, Any] | None:
        releases = self.g.all("SELECT tag, published_at FROM releases WHERE repo = ? ORDER BY published_at NULLS FIRST, id",
                              (repo,))
        for rel in releases:
            tagged = self.mirror.rev_parse(f"refs/tags/{rel['tag']}")
            if tagged and self.mirror.is_ancestor(sha, tagged):
                return dict(rel)
        return None

    def commit(self, repo: str, sha: str) -> dict[str, Any]:
        full = self.mirror.rev_parse(sha) or sha
        rows = self.g.all("SELECT * FROM commits WHERE repo = ? AND sha = ?", (repo, full))
        if not rows:
            raise NotFound(f"no commit {sha!r} in {repo}'s log")
        c = dict(rows[0])
        files = self.g.all("SELECT path, status, old_path FROM commit_files WHERE repo = ? AND sha = ? ORDER BY path",
                           (repo, full))
        symbols = self.g.all("SELECT symbol, change FROM commit_symbols WHERE repo = ? AND sha = ? ORDER BY symbol",
                             (repo, full))
        fixes = self.g.all("SELECT issue FROM fixes WHERE repo = ? AND kind = 'commit' AND source = ? ORDER BY issue",
                           (repo, full))
        return {**c, "merge": bool(c["merge"]), "parents": c["parents"].split(),
                "analysis": self.g.analysis(repo, "commit", full),
                "files": [dict(f) for f in files], "symbols": [dict(s) for s in symbols],
                "pulls": self._pulls_of(repo, full), "fixes": [f["issue"] for f in fixes],
                "released_in": self._released_in(repo, full)}

    def pull(self, repo: str, number: int) -> dict[str, Any]:
        rows = self.g.all("SELECT snapshot FROM pulls WHERE repo = ? AND number = ?", (repo, number))
        if not rows:
            raise NotFound(f"no pull request #{number} in {repo}")
        p = json.loads(rows[0]["snapshot"])
        shas = [r[0] for r in self.g.all(
            "SELECT sha FROM pull_commits WHERE repo = ? AND number = ? UNION "
            "SELECT sha FROM commits WHERE repo = ? AND branch = ? ORDER BY 1",
            (repo, number, repo, p.get("head_ref")))]
        commits = sorted((self._commit_brief(repo, s) for s in shas), key=lambda c: c.get("committed_at") or "")
        files = self.g.all(f"SELECT DISTINCT path FROM commit_files WHERE repo = ? AND sha IN "
                           f"({','.join('?' * len(shas))}) ORDER BY path", (repo, *shas)) if shas else []
        fixes = self.g.all("SELECT issue FROM fixes WHERE repo = ? AND kind = 'pull' AND source = ?",
                           (repo, str(number)))
        return {**p, "commits": commits, "files": [f["path"] for f in files], "fixes": [f["issue"] for f in fixes],
                "analysis": self.g.analysis(repo, "pull", str(number))}

    def issue(self, repo: str, number: int) -> dict[str, Any]:
        rows = self.g.all("SELECT snapshot FROM issues WHERE repo = ? AND number = ?", (repo, number))
        if not rows:
            raise NotFound(f"no issue #{number} in {repo}")
        fixes = self.g.all("SELECT kind, source FROM fixes WHERE repo = ? AND issue = ? ORDER BY kind, source",
                           (repo, number))
        shas = [f["source"] for f in fixes if f["kind"] == "commit"]
        for f in fixes:
            if f["kind"] == "pull":
                shas += [c["sha"] for c in self.pull(repo, int(f["source"]))["commits"]]
        symbols = self.g.all(f"SELECT DISTINCT symbol FROM commit_symbols WHERE repo = ? AND sha IN "
                             f"({','.join('?' * len(shas))}) ORDER BY symbol", (repo, *shas)) if shas else []
        return {**json.loads(rows[0]["snapshot"]), "analysis": self.g.analysis(repo, "issue", str(number)),
                "fixed_by": {"commits": sorted({f["source"] for f in fixes if f["kind"] == "commit"}),
                             "pulls": sorted(int(f["source"]) for f in fixes if f["kind"] == "pull")},
                "symbols_changed": [s["symbol"] for s in symbols]}

    def issues(self, repo: str, state: str | None = None, defect: bool | None = None,
               limit: int = 100) -> list[dict[str, Any]]:
        sql, args = "SELECT snapshot FROM issues WHERE repo = ?", [repo]
        if state:
            sql += " AND state = ?"
            args.append(state)
        if defect is not None:
            sql += " AND defect = ?"
            args.append(int(defect))
        rows = self.g.all(sql + " ORDER BY number DESC LIMIT ?", (*args, limit))
        keys = ("number", "title", "state", "labels", "defect", "created_at", "updated_at", "url")
        return [{k: snap.get(k) for k in keys} for snap in (json.loads(r["snapshot"]) for r in rows)]

    # ------------------------------------------------------------------ source text
    def _text(self, repo: str, rev: int, path: str) -> list[str]:
        rows = self._live("files", repo, rev, "path = ?", (path,), "blob")
        if not rows:
            raise NotFound(f"no file {path!r} at revision {rev}")
        data = self.mirror.blobs([rows[0]["blob"]]).get(rows[0]["blob"], b"")
        return data.decode("utf-8", "replace").splitlines()

    def source(self, repo: str, sid: str, at: str | None = None) -> dict[str, Any]:
        """A symbol's source text."""
        rev = self.rev(repo, at)["rev"]
        s = self._symbol_row(repo, rev, sid)
        lines = self._text(repo, rev, s["path"])[s["line_start"] - 1:s["line_end"]]
        return {**_symbol(s), "rev": rev, "text": "\n".join(lines)}

    def read_file(self, repo: str, path: str, at: str | None = None, start: int = 1,
                  end: int | None = None) -> dict[str, Any]:
        """Lines start..end of a file (at most MAX_READ_LINES of them)."""
        rev = self.rev(repo, at)["rev"]
        lines = self._text(repo, rev, path)
        start = max(start, 1)
        end = min(end or len(lines), len(lines), start + MAX_READ_LINES - 1)
        return {"path": path, "rev": rev, "start": start, "end": end, "lines": len(lines),
                "text": "\n".join(lines[start - 1:end])}

    # ------------------------------------------------------------------ suspects
    def _tags(self) -> list[str]:
        return [ref[len("refs/tags/"):] for ref in self.mirror.refs() if ref.startswith("refs/tags/")]

    def _pick_revision(self, repo: str, issue: dict[str, Any]) -> tuple[dict[str, Any], str | None, str]:
        """The revision an issue is about, the tag it names (if any), and why."""
        text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
        tags = self._tags()
        issue_words = set(words(text))
        for version in mentioned_versions(text):
            matching = [t for t in tags if t == version or t.endswith(("v" + version, "-" + version, "/" + version))]
            # in a monorepo several components share a version: prefer the tag whose prefix the issue names
            for tag in sorted(matching, key=lambda t: (-len(set(words(t)) & issue_words), t)):
                try:
                    return self.rev(repo, tag), tag, f"tag {tag} named in the issue"
                except NotFound:
                    continue
        opened = issue.get("created_at")
        revs = self.g.revisions(repo)
        if opened and revs:
            from repo_tracker.sync import utc

            before = [r for r in revs if (utc(r["committed_at"]) or "") <= opened]
            if before:
                return dict(before[-1]), None, "the default branch when the issue was opened"
        return self.rev(repo), None, "the tip"

    def _window(self, repo: str, rev: int, tag: str | None) -> int:
        """Where the recent-change window starts: the previous tag of the same component, else RECENT_REVISIONS
        revisions back."""
        if tag is not None:
            prefix = tag.rstrip("0123456789.").removesuffix("v")
            starts = []
            for other in self._tags():
                if other.startswith(prefix) and other != tag:
                    try:
                        r = self.rev(repo, other)["rev"]
                    except NotFound:
                        continue
                    if r < rev:
                        starts.append(r)
            if starts:
                return max(starts)
        return max(rev - RECENT_REVISIONS, 0)

    def suspects(self, repo: str, number: int, at: str | None = None, limit: int = 20) -> dict[str, Any]:
        """The code an issue is most likely about, ranked, with reasons (see suspects.py)."""
        rows = self.g.all("SELECT snapshot FROM issues WHERE repo = ? AND number = ?", (repo, number))
        if not rows:
            raise NotFound(f"no issue #{number} in {repo}")
        issue = json.loads(rows[0]["snapshot"])
        if at:
            r, tag, why = self.rev(repo, at), None, f"asked for {at}"
        else:
            r, tag, why = self._pick_revision(repo, issue)
        rev = r["rev"]
        start = self._window(repo, rev, tag)
        recent: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for c in self.g.all("SELECT cs.symbol, cs.sha, cs.change, r.subject FROM commit_symbols cs JOIN revisions r "
                            "ON r.repo = cs.repo AND r.rev = cs.rev WHERE cs.repo = ? AND cs.rev > ? AND cs.rev <= ? "
                            "ORDER BY cs.rev DESC", (repo, start, rev)):
            recent[c["symbol"]].append(dict(c))
        symbols = self._live("symbols", repo, rev)
        data = {f["path"]: f["blob"] for f in self._live("files", repo, rev, columns="path, blob")
                if f["path"].lower().endswith(DATA_EXTENSIONS)}
        blobs = self.mirror.blobs(sorted(set(data.values())))
        symbols += [data_file(path, blobs[blob][:MAX_DATA_BYTES].decode("utf-8", "replace"), issue)
                    for path, blob in sorted(data.items()) if blob in blobs]
        for c in self.g.all("SELECT cf.path, cf.sha, r.subject FROM commit_files cf JOIN revisions r "
                            "ON r.repo = cf.repo AND r.sha = cf.sha WHERE cf.repo = ? AND r.rev > ? AND r.rev <= ? "
                            "ORDER BY r.rev DESC", (repo, start, rev)):
            if c["path"] in data:
                recent[c["path"]].append({"sha": c["sha"], "subject": c["subject"]})
        neighbours: dict[str, set[str]] = defaultdict(set)
        for s in rank(issue, symbols, recent, {}, limit=10):
            if s["kind"] == "file":
                continue
            row = self._symbol_row(repo, rev, s["id"])
            neighbours[s["id"]].update(c["id"] for c in self._callers(repo, rev, row)["callers"])
            for c in self.callees(repo, s["id"], r["sha"])["callees"]:
                neighbours[s["id"]].update(c["symbols"])
        ranked = rank(issue, symbols, recent, neighbours, limit=limit)
        commits: dict[str, dict[str, Any]] = {}
        for s in ranked:
            for c in recent.get(s["id"], []):
                entry = commits.setdefault(c["sha"], {"sha": c["sha"], "subject": c["subject"], "symbols": []})
                entry["symbols"].append(s["id"])
        window = self.g.all("SELECT sha FROM revisions WHERE repo = ? AND rev = ?", (repo, start))
        return {"issue": number, "title": issue.get("title"), "rev": rev, "sha": r["sha"], "why_this_revision": why,
                "window_from": window[0]["sha"] if window else None, "suspects": ranked,
                "commits": sorted(commits.values(), key=lambda c: (-len(c["symbols"]), c["sha"]))}

    def release(self, repo: str, tag: str) -> dict[str, Any]:
        rows = self.g.all("SELECT snapshot, published_at, id FROM releases WHERE repo = ? AND tag = ?", (repo, tag))
        if not rows:
            raise NotFound(f"no release {tag!r} in {repo}")
        tagged = self.mirror.rev_parse(f"refs/tags/{tag}")
        earlier = self.g.all("SELECT tag FROM releases WHERE repo = ? AND (published_at < ? OR "
                             "(published_at = ? AND id < ?)) ORDER BY published_at DESC, id DESC LIMIT 1",
                             (repo, rows[0]["published_at"], rows[0]["published_at"], rows[0]["id"]))
        previous = self.mirror.rev_parse(f"refs/tags/{earlier[0]['tag']}") if earlier else None
        shas = self.mirror.rev_list([tagged], [previous] if previous else []) if tagged else []
        commits = [self._commit_brief(repo, s) for s in shas]
        pulls = sorted({n for s in shas for n in self._pulls_of(repo, s)})
        fixes = sorted({f["issue"] for s in shas for f in self.g.all(
            "SELECT issue FROM fixes WHERE repo = ? AND kind = 'commit' AND source = ?", (repo, s))})
        return {**json.loads(rows[0]["snapshot"]), "previous": earlier[0]["tag"] if earlier else None,
                "commits": commits, "pulls": pulls, "fixes": fixes}

    def changes(self, repo: str, start: str, end: str | None = None) -> dict[str, Any]:
        """What changed on the default branch between two revisions: symbols, files, commits, pull requests."""
        a, b = self.rev(repo, start), self.rev(repo, end)
        ra, rb = a["rev"], b["rev"]
        before = {r["id"]: r["digest"] for r in self._live("symbols", repo, ra, columns="id, digest")}
        after = {r["id"]: r["digest"] for r in self._live("symbols", repo, rb, columns="id, digest")}
        files_a = {r["path"]: r["blob"] for r in self._live("files", repo, ra, columns="path, blob")}
        files_b = {r["path"]: r["blob"] for r in self._live("files", repo, rb, columns="path, blob")}
        lo, hi = min(ra, rb), max(ra, rb)
        revs = self.g.all("SELECT rev, sha, committed_at, subject FROM revisions WHERE repo = ? AND rev > ? "
                          "AND rev <= ? ORDER BY rev", (repo, lo, hi))
        return {
            "from": {"rev": ra, "sha": a["sha"]}, "to": {"rev": rb, "sha": b["sha"]},
            "symbols": {"added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after)),
                        "modified": sorted(k for k in set(before) & set(after) if before[k] != after[k])},
            "files": {"added": sorted(set(files_b) - set(files_a)), "removed": sorted(set(files_a) - set(files_b)),
                      "modified": sorted(k for k in set(files_a) & set(files_b) if files_a[k] != files_b[k])},
            "commits": [dict(r) for r in revs],
            "pulls": sorted({n for r in revs for n in self._pulls_of(repo, r["sha"])}),
        }


def _reexports(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name == "__init__.py" or posixpath.splitext(name)[0] == "index"


def _symbol(row: Any) -> dict[str, Any]:
    keys = ("id", "kind", "name", "qualname", "path", "line_start", "line_end")
    return {k: row[k] for k in keys}
