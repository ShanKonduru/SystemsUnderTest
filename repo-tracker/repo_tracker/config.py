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


_OFF = ("0", "false", "no", "off")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def parse_tokens(value: str) -> dict[str, str]:
    """TRACKER_GITHUB_TOKENS: "owner:token, owner2:token2" -> {"owner": "token", ...} (owners in lower case)."""
    tokens: dict[str, str] = {}
    for item in value.split(","):
        if not item.strip():
            continue
        owner, sep, token = item.strip().partition(":")
        owner, token = owner.strip().lower(), token.strip()
        if not sep or not owner or not token:
            raise ValueError("TRACKER_GITHUB_TOKENS entries are owner:token, comma-separated (an entry is not)")
        if owner in tokens:
            raise ValueError(f"TRACKER_GITHUB_TOKENS lists {owner} twice")
        tokens[owner] = token
    return tokens


def _labels(value: str) -> frozenset[str]:
    return frozenset(x.strip().lower() for x in value.split(",") if x.strip())


@dataclass
class Settings:
    # the repositories to track (see repos.py for the syntax)
    repos: list[RepoSpec] = field(default_factory=lambda: parse_repos(_env("TRACKER_REPOS")))
    # where the git mirrors (mirrors/) live, and the SQLite database when no TRACKER_DATABASE_URL is set
    data_dir: Path = field(default_factory=lambda: Path(_env("TRACKER_DATA") or PROJECT_ROOT / "data"))
    # any SQLAlchemy URL: postgresql+psycopg://user:pass@host:5432/tracker (Docker), sqlite:///path/tracker.db;
    # empty = SQLite in data_dir/tracker.db. Holds the event log, the code graph and the embeddings.
    database_url: str = field(default_factory=lambda: _env("TRACKER_DATABASE_URL"))
    # upgrade the database to the newest Alembic migration on start (0 = leave it to `python -m repo_tracker db`)
    db_auto_migrate: bool = field(default_factory=lambda: _env("TRACKER_DB_AUTO_MIGRATE", "1") not in _OFF)
    # seconds between polls of every repository; 0 = only when asked (POST /sync, python -m repo_tracker sync)
    poll_seconds: float = field(default_factory=lambda: float(_env("TRACKER_POLL_SECONDS", "300")))
    # POST /sync needs it; with none configured the service refuses every write request
    token: str = field(default_factory=lambda: _env("TRACKER_TOKEN"))
    # GitHub: a token raises the API limit from 60 to 5000 requests an hour and reaches private repositories
    github_token: str = field(default_factory=lambda: _env("TRACKER_GITHUB_TOKEN") or _env("GITHUB_TOKEN"))
    # one token per owner account, for repositories of several accounts: a fine-grained token reaches only its own
    # account's repositories. "owner:token,owner2:token2"; owners not listed use github_token
    github_tokens: dict[str, str] = field(default_factory=lambda: parse_tokens(_env("TRACKER_GITHUB_TOKENS")))
    github_api: str = field(default_factory=lambda: _env("TRACKER_GITHUB_API", "https://api.github.com"))
    github_git: str = field(default_factory=lambda: _env("TRACKER_GITHUB_GIT", "https://github.com"))
    # issues carrying any of these labels are defects (issue events say "defect": true)
    defect_labels: frozenset[str] = field(
        default_factory=lambda: _labels(_env("TRACKER_DEFECT_LABELS", "bug,defect")))
    # the first sync of a repository logs at most this many of its newest commits (0 = the whole history)
    backfill_commits: int = field(default_factory=lambda: int(_env("TRACKER_BACKFILL_COMMITS", "0")))
    # the code graph (graph.db): built after every sync; "full" replays the default branch's history on the first
    # build, "tip" parses only its current tip
    graph_enabled: bool = field(default_factory=lambda: _env("TRACKER_GRAPH", "1") not in _OFF)
    graph_history: str = field(default_factory=lambda: _env("TRACKER_GRAPH_HISTORY", "full").lower())
    # path segments (node_modules) or globs (*.min.js, docs/*) left out of the graph
    graph_exclude: tuple[str, ...] = field(default_factory=lambda: tuple(x.strip() for x in _env(
        "TRACKER_GRAPH_EXCLUDE", ".git,node_modules,.venv,venv,__pycache__,dist,build,bin,obj,*.min.js").split(",")
        if x.strip()))
    graph_max_file_kb: int = field(default_factory=lambda: int(_env("TRACKER_GRAPH_MAX_FILE_KB", "512")))
    # embeddings of symbols, commits, pull requests, issues and releases, refreshed after every graph build
    # (needs the graph). provider: hash (offline, deterministic, the default), openai (any OpenAI-compatible
    # /embeddings endpoint: OpenAI, Ollama, LM Studio, vLLM) or azure (an Azure OpenAI deployment's URL)
    embed_enabled: bool = field(default_factory=lambda: _env("TRACKER_EMBED", "1") not in _OFF)
    embed_provider: str = field(default_factory=lambda: _env("TRACKER_EMBED_PROVIDER", "hash").lower())
    embed_url: str = field(default_factory=lambda: _env("TRACKER_EMBED_URL"))
    embed_model: str = field(default_factory=lambda: _env("TRACKER_EMBED_MODEL"))
    embed_api_key: str = field(default_factory=lambda: _env("TRACKER_EMBED_API_KEY"))
    embed_dim: int = field(default_factory=lambda: int(_env("TRACKER_EMBED_DIM", "0")))
    embed_batch: int = field(default_factory=lambda: int(_env("TRACKER_EMBED_BATCH", "64")))
    # the enricher (an LLM; off by default): what it analyses and how many subjects per sync at most. The model is
    # TRACKER_LLM_PROVIDER, else DEFAULT_LLM_PROVIDER (harbor_llm)
    enrich_enabled: bool = field(default_factory=lambda: _env("TRACKER_ENRICH", "0") in ("1", "true", "yes", "on"))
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

    def github_token_for(self, repo: str) -> str:
        """The token for a GitHub repository "owner/name": its owner's own, else TRACKER_GITHUB_TOKEN."""
        owner = repo.split("/", 1)[0].lower()
        return self.github_tokens.get(owner, self.github_token)

    @property
    def database(self) -> str:
        """The database URL in effect."""
        return self.database_url or f"sqlite:///{self.db_path.as_posix()}"

    @property
    def mirrors_dir(self) -> Path:
        return self.data_dir / "mirrors"
