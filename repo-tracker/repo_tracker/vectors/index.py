"""The vector index (table `embeddings`): what the code graph knows, embedded for similarity search.

After every graph build a repository's documents are recomputed from the graph and only those whose text changed
are embedded again (each row keeps its text's digest):
  symbol   every symbol live at the default branch's tip: kind, qualified name, path and its source (first lines)
  commit   every logged commit: subject, message, files it changed
  pull     pull request title, state, branch, labels
  issue    issue title, state, labels, whether it is a defect
  release  tag and name
Symbols that are gone from the tip, and items gone from the graph, are deleted. Vectors are not versioned: they
describe the tip (history kinds describe everything logged).

On PostgreSQL the search runs in the database (pgvector cosine distance, `<=>`); on any other database the rows of
the model are scored in Python. For a large index on PostgreSQL add an HNSW index for your model's dimension with
an Alembic migration, e.g.
  CREATE INDEX ON embeddings USING hnsw ((embedding::vector(1536)) vector_cosine_ops) WHERE model = '<name>'
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from repo_tracker.db import Database
from repo_tracker.gitmirror import Mirror
from repo_tracker.store import now
from repo_tracker.vectors.embedders import Embedder

KINDS = ("symbol", "commit", "pull", "issue", "release")
SOURCE_LINES = 60
MAX_TEXT = 4000


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _literal(vec: list[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in vec) + "]"


class VectorIndex:
    def __init__(self, db: Database, embedder: Embedder, batch: int = 64) -> None:
        self.db, self.embedder, self.batch = db, embedder, max(1, batch)

    @property
    def model(self) -> str:
        return self.embedder.name

    # ------------------------------------------------------------------ documents
    def documents(self, repo: str, mirror: Mirror) -> dict[tuple[str, str], dict[str, str]]:
        """Every document the repository has now: (kind, key) -> title, ref, text."""
        docs: dict[tuple[str, str], dict[str, str]] = {}
        db = self.db
        symbols = db.all("SELECT s.id, s.kind, s.qualname, s.path, s.line_start, s.line_end, f.blob "
                         "FROM symbols s JOIN files f ON f.repo = s.repo AND f.path = s.path AND f.to_rev IS NULL "
                         "WHERE s.repo = ? AND s.to_rev IS NULL ORDER BY s.id", (repo,))
        blobs = mirror.blobs(sorted({s["blob"] for s in symbols})) if symbols else {}
        lines: dict[str, list[str]] = {}
        for s in symbols:
            if s["blob"] not in lines:
                lines[s["blob"]] = blobs.get(s["blob"], b"").decode("utf-8", "replace").splitlines()
            body = lines[s["blob"]][s["line_start"] - 1:min(s["line_end"], s["line_start"] - 1 + SOURCE_LINES)]
            text = f"{s['kind']} {s['qualname']}\n{s['path']}\n" + "\n".join(body)
            docs[("symbol", s["id"])] = {"title": s["qualname"], "ref": f"{s['path']}:{s['line_start']}",
                                         "text": text}
        changed: dict[str, list[str]] = {}
        for r in db.all("SELECT sha, path FROM commit_files WHERE repo = ? ORDER BY sha, path", (repo,)):
            changed.setdefault(r["sha"], []).append(r["path"])
        for c in db.all("SELECT sha, subject, message FROM commits WHERE repo = ?", (repo,)):
            text = f"{c['message'] or c['subject'] or ''}\nfiles: {' '.join(changed.get(c['sha'], []))}"
            docs[("commit", c["sha"])] = {"title": c["subject"] or c["sha"], "ref": c["sha"], "text": text}
        for kind, table, key in (("pull", "pulls", "number"), ("issue", "issues", "number")):
            for row in db.all(f"SELECT {key}, snapshot FROM {table} WHERE repo = ?", (repo,)):
                snap = json.loads(row["snapshot"])
                text = " ".join(str(x) for x in (snap.get("title"), snap.get("state"), snap.get("head_ref"),
                                                 " ".join(snap.get("labels") or []),
                                                 "defect" if snap.get("defect") else None) if x)
                docs[(kind, str(row[key]))] = {"title": snap.get("title") or f"#{row[key]}",
                                               "ref": snap.get("url") or f"#{row[key]}", "text": text}
        for row in db.all("SELECT id, tag, snapshot FROM releases WHERE repo = ?", (repo,)):
            snap = json.loads(row["snapshot"])
            docs[("release", str(row["id"]))] = {"title": row["tag"], "ref": row["tag"],
                                                 "text": f"release {row['tag']} {snap.get('name') or ''}".strip()}
        for doc in docs.values():
            doc["text"] = doc["text"][:MAX_TEXT]
        return docs

    # ------------------------------------------------------------------ refresh
    def refresh(self, repo: str, mirror: Mirror) -> dict[str, int]:
        docs = self.documents(repo, mirror)
        have = {(r["kind"], r["key"]): r["digest"] for r in self.db.all(
            "SELECT kind, key, digest FROM embeddings WHERE repo = ? AND model = ?", (repo, self.model))}
        stale = [k for k, d in docs.items() if have.get(k) != _digest(d["text"])]
        gone = [k for k in have if k not in docs]
        for start in range(0, len(stale), self.batch):
            chunk = stale[start:start + self.batch]
            vectors = self.embedder.embed([docs[k]["text"] for k in chunk])
            with self.db.transaction():
                for (kind, key), vec in zip(chunk, vectors, strict=True):
                    self._put(repo, kind, key, docs[(kind, key)], vec)
        if gone:
            with self.db.transaction():
                self.db.many("DELETE FROM embeddings WHERE repo = ? AND kind = ? AND key = ? AND model = ?",
                             [(repo, kind, key, self.model) for kind, key in gone])
        return {"documents": len(docs), "embedded": len(stale), "deleted": len(gone)}

    def _put(self, repo: str, kind: str, key: str, doc: dict[str, str], vec: list[float]) -> None:
        self.db.run("DELETE FROM embeddings WHERE repo = ? AND kind = ? AND key = ? AND model = ?",
                    (repo, kind, key, self.model))
        value = "CAST(? AS vector)" if self.db.dialect == "postgresql" else "?"
        self.db.run("INSERT INTO embeddings (repo, kind, key, model, dim, digest, title, ref, text, embedding, "
                    f"updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, {value}, ?)",
                    (repo, kind, key, self.model, len(vec), _digest(doc["text"]), doc["title"], doc["ref"],
                     doc["text"], _literal(vec) if value != "?" else json.dumps(vec), now()))

    # ------------------------------------------------------------------ search
    def search(self, q: str, repo: str | None = None, kinds: list[str] | None = None,
               limit: int = 10) -> list[dict[str, Any]]:
        """The documents most similar to q, best first; score is the cosine similarity (1 = same direction)."""
        query = self.embedder.embed([q])[0]
        where, args = ["model = ?", "dim = ?"], [self.model, len(query)]
        if repo:
            where.append("repo = ?")
            args.append(repo)
        if kinds:
            where.append(f"kind IN ({', '.join('?' * len(kinds))})")
            args += kinds
        cols = "repo, kind, key, title, ref"
        if self.db.dialect == "postgresql":
            rows = self.db.all(f"SELECT {cols}, embedding <=> CAST(? AS vector) AS distance FROM embeddings "
                               f"WHERE {' AND '.join(where)} ORDER BY distance, repo, kind, key LIMIT ?",
                               (_literal(query), *args, limit))
            return [{**_hit(r), "score": round(1 - float(r["distance"]), 6)} for r in rows]
        rows = self.db.all(f"SELECT {cols}, embedding FROM embeddings WHERE {' AND '.join(where)}", args)
        scored = [{**_hit(r), "score": round(_cosine(query, json.loads(r["embedding"])), 6)} for r in rows]
        scored.sort(key=lambda h: (-h["score"], h["repo"], h["kind"], h["key"]))
        return scored[:limit]

    def stats(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.all("SELECT repo, model, kind, COUNT(*) AS n FROM embeddings "
                                             "GROUP BY repo, model, kind ORDER BY repo, model, kind")]

    def clear(self, repo: str | None = None, model: str | None = None) -> int:
        where, args = ["1 = 1"], []
        if repo:
            where.append("repo = ?")
            args.append(repo)
        if model:
            where.append("model = ?")
            args.append(model)
        return self.db.run(f"DELETE FROM embeddings WHERE {' AND '.join(where)}", args)


def _hit(row: Any) -> dict[str, Any]:
    return {k: row[k] for k in ("repo", "kind", "key", "title", "ref")}


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
