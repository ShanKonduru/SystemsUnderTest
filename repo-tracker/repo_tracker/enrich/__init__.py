"""The enricher (phase 3): an LLM reads what the tracker logged and writes analyses into the code graph.

- commits on the default branch and pull requests: a summary, the kind of change, its risk, the areas touched;
- defects (issues with a defect label): a classification, a summary, the suspect code and commits, each with a
  reason, chosen from the ranked suspects (graph/suspects.py) the model is shown with their source. A suspect the
  model names but was not shown is dropped, never stored.

Off unless TRACKER_ENRICH=1; the model is TRACKER_LLM_PROVIDER (else DEFAULT_LLM_PROVIDER) through harbor_llm, so
SCRIPTED with LLM_SCRIPT=repo_tracker.enrich.policy:factory runs it offline.
"""

from repo_tracker.enrich.enricher import Enricher
from repo_tracker.enrich.schemas import ChangeSummary, IssueAnalysis

__all__ = ["ChangeSummary", "Enricher", "IssueAnalysis"]
