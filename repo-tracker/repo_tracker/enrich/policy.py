"""A rule-based stand-in for the model: deterministic answers from the context alone.

Used with DEFAULT_LLM_PROVIDER=SCRIPTED (or TRACKER_LLM_PROVIDER=SCRIPTED) and
LLM_SCRIPT=repo_tracker.enrich.policy:factory: offline runs, CI, and a baseline to compare a real model against.
- a change: its kind from the words of its subject, its risk from how much it touched;
- an issue: a code bug when it has suspects, else needs_info; the top three suspects and their recent commits.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any, TypeVar

from pydantic import BaseModel

from repo_tracker.enrich.schemas import ChangeSummary, IssueAnalysis

T = TypeVar("T", bound=BaseModel)
KINDS = (("revert", r"\brevert"), ("security", r"\b(security|cve|vulnerab)"), ("fix", r"\b(fix|bug|correct)"),
         ("test", r"\btests?\b"), ("docs", r"\b(docs?|readme|documentation)\b"),
         ("refactor", r"\b(refactor|rename|move|clean)"), ("build", r"\b(ci|build|deps?|bump)\b"))


def _context(user: str) -> dict[str, Any]:
    parsed: dict[str, Any] = json.loads(user.split("Context:\n", 1)[1])
    return parsed


class RulesLLM:
    provider = "SCRIPTED"
    model = "repo-tracker-rules"

    async def create(self, **kwargs: Any) -> Any:
        raise NotImplementedError("the enricher only asks structured questions")

    async def structured(self, *, system: str, user: str, schema: type[T], effort: str = "medium") -> T:
        ctx = _context(user)
        if schema is ChangeSummary:
            return schema.model_validate(self._summary(ctx))
        if schema is IssueAnalysis:
            return schema.model_validate(self._issue(ctx))
        raise ValueError(f"no rule for {schema.__name__}")

    @staticmethod
    def _summary(ctx: dict[str, Any]) -> dict[str, Any]:
        item = ctx.get("commit") or ctx.get("pull_request") or {}
        title = item.get("subject") or item.get("title") or ""
        kind = next((k for k, pattern in KINDS if re.search(pattern, title, re.IGNORECASE)), "feature")
        files = [f["path"] if isinstance(f, dict) else f for f in ctx.get("files", [])]
        code = [f for f in files if not re.search(r"(^|/)(tests?|docs)/|\.md$", f)]
        risk = "low" if not code else "high" if len(code) > 10 else "medium"
        areas = sorted({f.split("/")[0] for f in files})[:5]
        return {"summary": title, "kind": kind, "risk": risk, "areas": areas}

    @staticmethod
    def _issue(ctx: dict[str, Any]) -> dict[str, Any]:
        issue, suspects = ctx["issue"], ctx.get("suspects", [])[:3]
        commits = []
        for s in suspects:
            commits += [c for c in s.get("recent_commits", []) if c not in commits]
        top = suspects[0]["id"].split("::")[0] if suspects else ""
        return {
            "classification": "code_bug" if suspects else "needs_info",
            "summary": issue.get("title") or "",
            "component": top.split("/")[0] if top else "unknown",
            "severity": "medium",
            "suspects": [{"symbol": s["id"], "reason": "; ".join(s.get("reasons", [])) or "ranked by the graph"}
                         for s in suspects],
            "suspect_commits": [{"sha": c, "reason": "changed a suspect recently"} for c in commits[:3]],
            "confidence": 0.3 if suspects else 0.0,
            "missing_information": "" if suspects else "steps to reproduce and the expected values",
        }


def factory(env: Mapping[str, str]) -> RulesLLM:
    return RulesLLM()
