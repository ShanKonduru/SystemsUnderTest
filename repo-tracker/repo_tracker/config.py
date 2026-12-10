"""Settings, from the environment (and the repository root's .env when run locally)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from repo_tracker.repos import RepoSpec, parse_repos

PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:  # local runs read the repo's .env; containers get the environment from compose
    from dotenv import load_dotenv

    for _folder in (PROJECT_ROOT, *PROJECT_ROOT.parents):
        if (_folder / ".env").exists():
            load_dotenv(_folder / ".env", override=False)
            break
except ImportError:  # pragma: no cover
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _labels(value: str) -> frozenset[str]:
    return frozenset(x.strip().lower() for x in value.split(",") if x.strip())


@dataclass
class Settings:
    # the repositories to track (see repos.py for the syntax)
    repos: list[RepoSpec] = field(default_factory=lambda: parse_repos(_env("TRACKER_REPOS")))
    # where the event log (tracker.db) and the git mirrors (mirrors/) live
    data_dir: Path = field(default_factory=lambda: Path(_env("TRACKER_DATA") or PROJECT_ROOT / "data"))
    # seconds between polls of every repository; 0 = only when asked (POST /sync, python -m repo_tracker sync)
    poll_seconds: float = field(default_factory=lambda: float(_env("TRACKER_POLL_SECONDS", "300")))
    # POST /sync needs it; with none configured the service refuses every write request
    token: str = field(default_factory=lambda: _env("TRACKER_TOKEN"))
    # GitHub: a token raises the API limit from 60 to 5000 requests an hour and reaches private repositories
    github_token: str = field(default_factory=lambda: _env("TRACKER_GITHUB_TOKEN") or _env("GITHUB_TOKEN"))
    github_api: str = field(default_factory=lambda: _env("TRACKER_GITHUB_API", "https://api.github.com"))
    github_git: str = field(default_factory=lambda: _env("TRACKER_GITHUB_GIT", "https://github.com"))
    # issues carrying any of these labels are defects (issue events say "defect": true)
    defect_labels: frozenset[str] = field(
        default_factory=lambda: _labels(_env("TRACKER_DEFECT_LABELS", "bug,defect")))
    # the first sync of a repository logs at most this many of its newest commits (0 = the whole history)
    backfill_commits: int = field(default_factory=lambda: int(_env("TRACKER_BACKFILL_COMMITS", "0")))
    # the code graph (graph.db): built after every sync; "full" replays the default branch's history on the first
    # build, "tip" parses only its current tip
    graph_enabled: bool = field(default_factory=lambda: _env("TRACKER_GRAPH", "1") not in ("0", "false", "no"))
    graph_history: str = field(default_factory=lambda: _env("TRACKER_GRAPH_HISTORY", "full").lower())
    # path segments (node_modules) or globs (*.min.js, docs/*) left out of the graph
    graph_exclude: tuple[str, ...] = field(default_factory=lambda: tuple(x.strip() for x in _env(
        "TRACKER_GRAPH_EXCLUDE", ".git,node_modules,.venv,venv,__pycache__,dist,build,bin,obj,*.min.js").split(",")
        if x.strip()))
    graph_max_file_kb: int = field(default_factory=lambda: int(_env("TRACKER_GRAPH_MAX_FILE_KB", "512")))
    # the enricher (an LLM; off by default): what it analyses and how many subjects per sync at most. The model is
    # TRACKER_LLM_PROVIDER, else DEFAULT_LLM_PROVIDER (harbor_llm)
    enrich_enabled: bool = field(default_factory=lambda: _env("TRACKER_ENRICH", "0") in ("1", "true", "yes"))
    enrich_kinds: frozenset[str] = field(default_factory=lambda: _labels(_env("TRACKER_ENRICH_KINDS",
                                                                              "issues,pulls")))
    enrich_max: int = field(default_factory=lambda: int(_env("TRACKER_ENRICH_MAX", "20")))
    # the MCP query server over HTTP (python -m repo_tracker mcp --http): a bearer token, required there
    mcp_token: str = field(default_factory=lambda: _env("TRACKER_MCP_TOKEN"))
    http_timeout: float = field(default_factory=lambda: float(_env("TRACKER_HTTP_TIMEOUT_SECONDS", "30")))
    git_timeout: float = field(default_factory=lambda: float(_env("TRACKER_GIT_TIMEOUT_SECONDS", "900")))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "tracker.db"

    @property
    def graph_db_path(self) -> Path:
        return self.data_dir / "graph.db"

    @property
    def mirrors_dir(self) -> Path:
        return self.data_dir / "mirrors"
