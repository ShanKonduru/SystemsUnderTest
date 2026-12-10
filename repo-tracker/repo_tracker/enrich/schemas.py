"""What the model answers: one schema per question (used with harbor_llm's structured output)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChangeSummary(BaseModel):
    """A commit or a pull request, summarized."""

    summary: str = Field(description="One or two sentences: what changed and why, for a reviewer")
    kind: Literal["feature", "fix", "refactor", "test", "docs", "build", "chore", "revert", "security"]
    risk: Literal["low", "medium", "high"] = Field(
        description="How likely the change is to break behaviour: high for money, dates, permissions or data")
    areas: list[str] = Field(description="Components or modules touched, short names")


class Suspect(BaseModel):
    symbol: str = Field(description="A suspect id exactly as given in the context (path::qualname, or a path)")
    reason: str = Field(description="Why this code could cause what the issue describes")


class SuspectCommit(BaseModel):
    sha: str = Field(description="A commit sha exactly as given in the context")
    reason: str


class IssueAnalysis(BaseModel):
    """A reported defect, analysed against the code graph."""

    classification: Literal["code_bug", "configuration", "data", "environment", "dependency", "test_issue",
                            "duplicate", "not_a_bug", "needs_info", "feature_request"]
    summary: str = Field(description="The problem in one or two sentences, in engineering terms")
    component: str = Field(description="The component or module most likely at fault")
    severity: Literal["low", "medium", "high", "critical"]
    suspects: list[Suspect] = Field(description="Most likely first; at most 5; empty if no suspect fits")
    suspect_commits: list[SuspectCommit] = Field(description="Commits that may have introduced it; may be empty")
    confidence: float = Field(ge=0, le=1, description="How sure the analysis is")
    missing_information: str = Field(description="What a developer would still need to know; empty if nothing")
