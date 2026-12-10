"""Which code an issue is most likely about, without a model: ranked candidates for a person or an agent to read.

Score of a function, method or class (tests and test files are left out):
- words: the issue's words and identifiers against the symbol's name and qualified name (strong) and its path
  (weaker), each word weighted by how rare it is among all symbols (idf), so "billing" in a billing service
  counts for little and "reminder" for a lot;
- mentions: the issue names the symbol (`add_months`) or its file (`dates.py`);
- recency: the symbol changed in the window before the revision looked at (since the previous tag, or the last
  RECENT_REVISIONS revisions), when defects are usually introduced;
- neighbours: a share of the best score of the symbols it calls or that call it, so the code next to a match is
  not missed.
Configuration and data files (YAML, JSON, TOML, CSV, ...) compete too, as kind "file": by their path and, more
weakly, their content, pointing at their best-matching line. Tests are left out unless the issue is about a test.
The revision looked at: a version tag the issue mentions ("since 1.2.0"), else the default branch as it was when
the issue was opened. Every score comes with its reasons.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any

from repo_tracker.graph.languages import is_test_file

RECENT_REVISIONS = 20
STOP = set("""a about above after again against all also am an and any are as at be because been before being below
between both but by can cannot could did do does doing down during each else every few for from further get gets got
had has have having he her here hers him his how i if in into is it its itself just let like make makes may me might
more most much must my no nor not now of off on once only or other our out over own same shall she should since so
some such than that the their them then there these they this those through to too under until up upon us use used
using very via was we were what when where which while who whom why will with would yet you your
bug bugs issue issues error errors wrong expected actual instead works working broken fails failed fix fixed please
see seen shows show showing happen happens happened still today yesterday customer customers user users page
""".split())  # noqa: SIM905 - a word list reads better as text
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_VERSION = re.compile(r"\bv?(\d+\.\d+(?:\.\d+)?)\b")
_ACRONYM = re.compile(r"\b[A-Z]{2,5}\b")
DATA_EXTENSIONS = (".yaml", ".yml", ".json", ".toml", ".csv", ".tsv", ".ini", ".cfg", ".properties")
MAX_DATA_BYTES = 256 * 1024


def stem(word: str) -> str:
    word = word.lower()
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def words(text: str) -> list[str]:
    """Identifier parts, stemmed: "addMonths" and "add_months" -> ["add", "month"]."""
    out = []
    for token in re.split(r"[^A-Za-z0-9]+", text):
        for part in _CAMEL.findall(token):
            w = stem(part)
            if len(w) >= 3 and w not in STOP and not w.isdigit():
                out.append(w)
    return out


def _symbol_words(s: dict[str, Any]) -> tuple[set[str], set[str]]:
    name = set(words(s["qualname"]))
    path = set(words(s["path"].rsplit(".", 1)[0])) - name
    return name, path


def data_file(path: str, text: str, issue: dict[str, Any]) -> dict[str, Any]:
    """A configuration or data file as a candidate: its content words and the line that best matches the issue."""
    said = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
    asked, codes = set(words(said)), set(_ACRONYM.findall(said))
    lines = text.splitlines() or [""]
    best, best_score = 0, 0
    for i, line in enumerate(lines):
        score = len(set(words(line)) & asked) + 2 * len(set(_ACRONYM.findall(line)) & codes)
        if score > best_score:
            best, best_score = i, score
    name = path.rsplit("/", 1)[-1]
    return {"id": path, "kind": "file", "name": name, "qualname": name, "path": path,
            "line_start": best + 1 if best_score else 1, "line_end": best + 1 if best_score else len(lines),
            "content": set(words(text)), "line_score": best_score}


def rank(issue: dict[str, Any], symbols: list[dict[str, Any]], recent: dict[str, list[dict[str, Any]]],
         neighbours: dict[str, set[str]], limit: int = 20) -> list[dict[str, Any]]:
    """issue: title and body. symbols: live symbols (id, kind, name, qualname, path, lines) and data files from
    data_file(). recent: id -> commits that changed it in the window. neighbours: id -> ids it calls or is
    called by."""
    text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
    asked = Counter(words(text))
    identifiers = {t.lower() for t in _WORD.findall(text) if len(t) >= 4}
    names = {t.rsplit(".", 1)[-1] for t in identifiers} | identifiers
    about_tests = "test" in asked or "pytest" in text.lower()
    candidates = [s for s in symbols if about_tests or (s["kind"] != "test" and not is_test_file(s["path"]))]
    vocab = [_symbol_words(s) for s in candidates]
    df: Counter[str] = Counter()
    for name, path in vocab:
        df.update(name | path)
    n = max(len(candidates), 1)

    def idf(w: str) -> float:
        return math.log((n + 1) / (df[w] + 1))

    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = defaultdict(list)
    for s, (name, path) in zip(candidates, vocab, strict=True):
        score = 0.0
        hits = [w for w in name if w in asked]
        if hits:
            # rarer words, and a larger share of the symbol's own name, count more
            score += 2.0 * sum(idf(w) for w in hits) * (0.5 + 0.5 * len(hits) / len(name))
            reasons[s["id"]].append("name: " + ", ".join(sorted(hits)))
        path_hits = [w for w in path if w in asked]
        if path_hits:
            score += 0.8 * sum(idf(w) for w in path_hits)
            reasons[s["id"]].append("path: " + ", ".join(sorted(path_hits)))
        if s["name"].lower() in names and len(s["name"]) >= 4:
            score += 6.0
            reasons[s["id"]].append(f"named in the issue: {s['name']}")
        filename = s["path"].rsplit("/", 1)[-1].lower()
        if filename in names or s["path"].lower() in identifiers:
            score += 3.0
            reasons[s["id"]].append(f"file named in the issue: {filename}")
        if s["kind"] == "file":
            content_hits = [w for w in s["content"] if w in asked and w not in name and w not in path]
            if content_hits:
                # a data file mentions many words: only its three rarest matches count, and weakly
                score += 0.3 * sum(sorted((idf(w) for w in content_hits), reverse=True)[:3])
                reasons[s["id"]].append("content: " + ", ".join(sorted(content_hits)[:8]))
            if s["line_score"] and score > 0:
                score += 0.5 * s["line_score"]
                reasons[s["id"]].append(f"best line: {s['line_start']}")
        if s["id"] in recent and score > 0:
            score *= 1.5
            reasons[s["id"]].append(f"changed recently ({len(recent[s['id']])} commit(s))")
        if score > 0:
            scores[s["id"]] = score
    by_id = {s["id"]: s for s in candidates}
    spread: dict[str, float] = {}
    for sid, score in scores.items():
        for other in neighbours.get(sid, ()):
            if other in by_id:
                spread[other] = max(spread.get(other, 0.0), 0.3 * score)
    for sid, extra in spread.items():
        if extra > scores.get(sid, 0.0) * 0.5:
            reasons[sid].append("calls or is called by a match")
        scores[sid] = scores.get(sid, 0.0) + extra
    ranked = sorted(scores, key=lambda sid: (-scores[sid], sid))[:limit]
    hidden = ("content", "line_score")
    return [{**{k: v for k, v in by_id[sid].items() if k not in hidden}, "score": round(scores[sid], 2),
             "reasons": reasons[sid], "recent_commits": [c["sha"] for c in recent.get(sid, [])]} for sid in ranked]


def mentioned_versions(text: str) -> list[str]:
    return _VERSION.findall(text or "")
