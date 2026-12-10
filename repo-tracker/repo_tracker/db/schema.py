"""Every table of the tracker, defined once (SQLAlchemy Core). Alembic migrations (repo_tracker/migrations) create
and change them; `alembic revision --autogenerate` compares the database against this module.

Three families share one database (TRACKER_DATABASE_URL):

The event log and the state it diffs against (written by sync.py through store.py):
  events      one row per thing that happened (seq is the consumers' cursor; id makes appends idempotent)
  repos       each tracked repository and how its last sync went
  refs        the branch and tag tips seen at the last sync
  items       the last snapshot of each pull request, issue and release
  cursors     where each host listing resumes (e.g. the newest updated_at seen)
  http_cache  ETag and body of conditional GETs (a 304 costs no API quota)

The code graph (graph/; derived: `python -m repo_tracker graph reset` empties it and the next build replays the log).
Structure is versioned along each repository's default branch: its first-parent commits are numbered revisions, and
a row is live at revision R when from_rev <= R and (to_rev IS NULL or to_rev > R).
  revisions, files, symbols, code_refs (imports and calls, as written), owners (CODEOWNERS rules)
  commits, commit_files, commit_symbols, pulls, pull_commits, issues, fixes, releases, graph_cursors

Vectors (vectors/; derived as well):
  embeddings  one row per (repo, kind, key, model): a symbol, commit, pull request, issue or release, its text's
              digest and its embedding (pgvector `vector` on PostgreSQL, JSON text elsewhere)

Times are ISO-8601 text ("...Z") and JSON documents are text, so every dialect stores them the same way.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import base as postgresql_base
from sqlalchemy.types import TypeDecorator, UserDefinedType

metadata = sa.MetaData(naming_convention={
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
})


class _PgVector(UserDefinedType[Any]):
    """pgvector's `vector` without a fixed dimension, so models of any size share the column."""
    cache_ok = True

    def get_col_spec(self, **kw: Any) -> str:
        return "vector"


# reflection (alembic --autogenerate) reads a `vector` column back as this type instead of warning
postgresql_base.ischema_names["vector"] = _PgVector


class Embedding(TypeDecorator[Any]):
    """An embedding column: pgvector on PostgreSQL, JSON text on every other database. Values are written and
    read by vectors/index.py, which casts on PostgreSQL."""
    impl = sa.Text
    cache_ok = True

    def load_dialect_impl(self, dialect: sa.Dialect) -> sa.types.TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PgVector())
        return dialect.type_descriptor(sa.Text())


def _text(name: str, nullable: bool = True, **kw: Any) -> sa.Column[Any]:
    return sa.Column(name, sa.Text, nullable=nullable, **kw)


def _key(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.String(255), nullable=False)


def _versioned() -> list[sa.Column[Any]]:
    return [sa.Column("from_rev", sa.Integer, nullable=False), sa.Column("to_rev", sa.Integer)]


# ---------------------------------------------------------------------- the event log
events = sa.Table(
    "events", metadata,
    sa.Column("seq", sa.BigInteger().with_variant(sa.Integer, "sqlite"), sa.Identity(), primary_key=True),
    sa.Column("id", sa.String(64), nullable=False, unique=True),
    _key("repo"), _key("kind"), _text("subject", False), _text("occurred_at"), _text("observed_at", False),
    _text("payload", False),
    sa.Index(None, "repo", "seq"), sa.Index(None, "kind", "seq"),
    sqlite_autoincrement=True,
)
repos = sa.Table(
    "repos", metadata,
    sa.Column("key", sa.String(255), primary_key=True),
    _key("provider"), _text("name", False), _text("location", False), _text("default_branch"),
    _text("added_at", False), _text("last_sync_at"), _text("last_ok_at"), _text("last_error"),
)
refs = sa.Table(
    "refs", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("ref", sa.String(512), primary_key=True),
    sa.Column("sha", sa.String(64), nullable=False),
)
items = sa.Table(
    "items", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("kind", sa.String(32), primary_key=True),
    sa.Column("key", sa.String(64), primary_key=True), _text("snapshot", False),
)
cursors = sa.Table(
    "cursors", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("name", sa.String(64), primary_key=True),
    _text("value", False),
)
http_cache = sa.Table(
    "http_cache", metadata,
    sa.Column("url", sa.String(2048), primary_key=True), _text("etag", False), _text("body", False),
)

# ---------------------------------------------------------------------- the code graph: structure
revisions = sa.Table(
    "revisions", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("rev", sa.Integer, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("sha", sa.String(64), nullable=False), _text("committed_at"), _text("subject"),
    sa.Index(None, "repo", "sha"),
)
files = sa.Table(
    "files", metadata,
    sa.Column("pk", sa.BigInteger().with_variant(sa.Integer, "sqlite"), sa.Identity(), primary_key=True),
    _key("repo"), sa.Column("path", sa.String(1024), nullable=False), sa.Column("lang", sa.String(32)),
    _text("namespace"), sa.Column("blob", sa.String(64), nullable=False), *_versioned(),
    sa.Index(None, "repo", "path", "to_rev"),
)
symbols = sa.Table(
    "symbols", metadata,
    sa.Column("pk", sa.BigInteger().with_variant(sa.Integer, "sqlite"), sa.Identity(), primary_key=True),
    _key("repo"), sa.Column("id", sa.String(2048), nullable=False), sa.Column("path", sa.String(1024), nullable=False),
    sa.Column("kind", sa.String(16), nullable=False), sa.Column("name", sa.String(512), nullable=False),
    sa.Column("qualname", sa.String(1024), nullable=False), sa.Column("line_start", sa.Integer, nullable=False),
    sa.Column("line_end", sa.Integer, nullable=False), sa.Column("digest", sa.String(64), nullable=False),
    *_versioned(),
    sa.Index(None, "repo", "name"), sa.Index(None, "repo", "path", "to_rev"), sa.Index(None, "repo", "id"),
)
code_refs = sa.Table(
    "code_refs", metadata,
    sa.Column("pk", sa.BigInteger().with_variant(sa.Integer, "sqlite"), sa.Identity(), primary_key=True),
    _key("repo"), sa.Column("path", sa.String(1024), nullable=False), sa.Column("kind", sa.String(16), nullable=False),
    _text("source", False), _text("target", False), *_versioned(),
    sa.Index(None, "repo", "kind", "target"), sa.Index(None, "repo", "path", "to_rev"),
)
owners = sa.Table(
    "owners", metadata,
    sa.Column("pk", sa.BigInteger().with_variant(sa.Integer, "sqlite"), sa.Identity(), primary_key=True),
    _key("repo"), sa.Column("ord", sa.Integer, nullable=False), _text("pattern", False), _text("owners", False),
    *_versioned(),
    sa.Index(None, "repo", "to_rev"),
)

# ---------------------------------------------------------------------- the code graph: history
commits = sa.Table(
    "commits", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("sha", sa.String(64), primary_key=True),
    _text("subject"), _text("message"), _text("author"), _text("email"), _text("committed_at"),
    sa.Column("branch", sa.String(512)), sa.Column("ref", sa.String(512)), sa.Column("merge", sa.Integer,
                                                                                      nullable=False),
    _text("parents", False),
    sa.Index(None, "repo", "branch"),
)
commit_files = sa.Table(
    "commit_files", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("sha", sa.String(64), primary_key=True),
    sa.Column("path", sa.String(1024), primary_key=True), sa.Column("status", sa.String(8), nullable=False),
    sa.Column("old_path", sa.String(1024)),
    sa.Index(None, "repo", "path"),
)
commit_symbols = sa.Table(
    "commit_symbols", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("rev", sa.Integer, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("symbol", sa.String(2048), primary_key=True), sa.Column("sha", sa.String(64), nullable=False),
    sa.Column("path", sa.String(1024), nullable=False), sa.Column("change", sa.String(16), nullable=False),
    sa.Index(None, "repo", "symbol"), sa.Index(None, "repo", "sha"),
)
pulls = sa.Table(
    "pulls", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("number", sa.Integer, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("state", sa.String(16), nullable=False), sa.Column("head_ref", sa.String(512)),
    sa.Column("head_sha", sa.String(64)), sa.Column("merge_commit_sha", sa.String(64)), _text("snapshot", False),
)
pull_commits = sa.Table(
    "pull_commits", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("number", sa.Integer, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("sha", sa.String(64), primary_key=True), sa.Column("role", sa.String(16), primary_key=True),
    sa.Index(None, "repo", "sha"),
)
issues = sa.Table(
    "issues", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("number", sa.Integer, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("state", sa.String(16), nullable=False), sa.Column("defect", sa.Integer, nullable=False),
    _text("snapshot", False),
)
fixes = sa.Table(
    "fixes", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("issue", sa.Integer, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("kind", sa.String(16), primary_key=True), sa.Column("source", sa.String(64), primary_key=True),
)
releases = sa.Table(
    "releases", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("id", sa.BigInteger, primary_key=True,
                                                                   autoincrement=False),
    sa.Column("tag", sa.String(512), nullable=False), _text("published_at"), _text("snapshot", False),
)
graph_cursors = sa.Table(
    "graph_cursors", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("name", sa.String(64), primary_key=True),
    _text("value", False),
)
# the enricher's answers (an LLM): commit and pull request summaries, issue analyses
analyses = sa.Table(
    "analyses", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("kind", sa.String(16), primary_key=True),
    sa.Column("subject", sa.String(255), primary_key=True), sa.Column("provider", sa.String(64)),
    sa.Column("model", sa.String(128)), _text("created_at", False), _text("data", False),
)

# ---------------------------------------------------------------------- vectors
embeddings = sa.Table(
    "embeddings", metadata,
    sa.Column("repo", sa.String(255), primary_key=True), sa.Column("kind", sa.String(16), primary_key=True),
    sa.Column("key", sa.String(2048), primary_key=True), sa.Column("model", sa.String(128), primary_key=True),
    sa.Column("dim", sa.Integer, nullable=False), sa.Column("digest", sa.String(64), nullable=False),
    _text("title", False), _text("ref"), _text("text", False), sa.Column("embedding", Embedding(), nullable=False),
    _text("updated_at", False),
    sa.Index(None, "repo", "model", "kind"),
)

GRAPH_TABLES = (revisions, files, symbols, code_refs, owners, commits, commit_files, commit_symbols, pulls,
                pull_commits, issues, fixes, releases, graph_cursors, analyses)
