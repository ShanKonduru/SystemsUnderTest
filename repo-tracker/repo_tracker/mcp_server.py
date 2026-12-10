"""The code graph as MCP tools, read-only, for agents (the later phases) and for Claude Code.

    python -m repo_tracker mcp                       stdio (e.g. claude mcp add repo-graph -- python -m repo_tracker mcp)
    python -m repo_tracker mcp --http [--port 9950]  streamable HTTP at /mcp; needs TRACKER_MCP_TOKEN as a bearer token

Every tool reads the tracker's database (written by the tracker service) and the git mirrors; none writes. Each
takes `repo` (a key such as github:owner/name), optional when one repository is tracked, and most take `at` (a
branch, tag or sha; default: the default branch's tip). Tool metadata says `kind: read` and the scope
`graph:read`, as the other apps' tool servers do.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from repo_tracker.config import Settings
from repo_tracker.graph import GraphQuery, GraphStore, NotFound
from repo_tracker.store import Store
from repo_tracker.sync import Tracker
from repo_tracker.vectors import EmbedError, VectorIndex

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
META = {"kind": "read", "scopes": ["graph:read"]}

Repo = Annotated[str | None, Field(description="Repository key, e.g. github:owner/name; omit when only one")]
At = Annotated[str | None, Field(description="Branch, tag or commit sha; omit for the default branch's tip")]
SymbolId = Annotated[str, Field(description="Symbol id: <path>::<qualified name>, as find_symbol returns it")]


Kind = Literal["symbol", "commit", "pull", "issue", "release"]


def build_server(settings: Settings, store: Store, graph: GraphStore,
                 vectors: VectorIndex | None = None) -> MCPServer:
    tracker = Tracker(settings, store)
    queries = {spec.key: GraphQuery(graph, tracker.mirror(spec)) for spec in settings.repos}
    server = MCPServer(
        "repo-graph",
        instructions="Read-only code graph of the tracked repositories: symbols, callers, tests, files, history, "
                     "pull requests, issues and their suspects. Start with list_repos, find_symbol (by name) or "
                     "search_code (by description).",
        log_level="WARNING",
    )

    def ask(repo: str | None, question: Callable[[GraphQuery, str], Any]) -> Any:
        if repo is None:
            if len(queries) != 1:
                raise ToolError(f"several repositories are tracked; pass repo= one of {sorted(queries)}")
            repo = next(iter(queries))
        if repo not in queries:
            raise ToolError(f"{repo} is not tracked; tracked: {sorted(queries)}")
        try:
            return question(queries[repo], repo)
        except NotFound as exc:
            raise ToolError(str(exc)) from exc

    def tool(fn: Callable[..., Any]) -> Callable[..., Any]:
        return server.tool(annotations=READ, meta=META)(fn)

    @tool
    def list_repos() -> list[dict[str, Any]]:
        """The tracked repositories: key, default branch, last sync and its error, if any."""
        rows = {r["key"]: r for r in store.repos()}
        return [{"key": key, "default_branch": rows.get(key, {}).get("default_branch"),
                 "last_sync_at": rows.get(key, {}).get("last_sync_at"),
                 "last_error": rows.get(key, {}).get("last_error")} for key in sorted(queries)]

    @tool
    def graph_stats(repo: Repo = None, at: At = None) -> dict[str, Any]:
        """Size of the graph at a revision: files by language, symbols by kind, imports and calls."""
        return ask(repo, lambda q, r: q.stats(r, at))

    @tool
    def find_symbol(query: Annotated[str, Field(description="A name, qualified name or id; * is a wildcard")],
                    repo: Repo = None, at: At = None,
                    kind: Annotated[str | None, Field(description="class, function, method or test")] = None,
                    limit: int = 50) -> list[dict[str, Any]]:
        """Symbols (classes, functions, methods, tests) by name, with their file and lines."""
        return ask(repo, lambda q, r: q.find(r, query, at, kind, min(limit, 500)))

    @tool
    def get_symbol(symbol_id: SymbolId, repo: Repo = None, at: At = None) -> dict[str, Any]:
        """One symbol: owners, the commit that introduced it, callers, callees, tests that reach it, its history."""
        return ask(repo, lambda q, r: q.symbol(r, symbol_id, at))

    @tool
    def get_source(symbol_id: SymbolId, repo: Repo = None, at: At = None) -> dict[str, Any]:
        """A symbol's source text and lines."""
        return ask(repo, lambda q, r: q.source(r, symbol_id, at))

    @tool
    def read_file(path: str, repo: Repo = None, at: At = None, start: int = 1, end: int | None = None) -> dict[str, Any]:
        """Lines start..end of a file (at most 400 at a time)."""
        return ask(repo, lambda q, r: q.read_file(r, path, at, start, end))

    @tool
    def callers_of(symbol_id: SymbolId, repo: Repo = None, at: At = None) -> dict[str, Any]:
        """Who calls a symbol, each with how it was matched (same_file, imports, same_namespace, unique_name)."""
        return ask(repo, lambda q, r: q.callers(r, symbol_id, at))

    @tool
    def callees_of(symbol_id: SymbolId, repo: Repo = None, at: At = None) -> dict[str, Any]:
        """What a symbol calls, resolved to symbols where possible."""
        return ask(repo, lambda q, r: q.callees(r, symbol_id, at))

    @tool
    def tests_for(symbol_id: SymbolId, repo: Repo = None, at: At = None) -> dict[str, Any]:
        """Tests that reach a symbol, directly or through up to three callers."""
        return ask(repo, lambda q, r: q.tests_for(r, symbol_id, at))

    @tool
    def get_file(path: str, repo: Repo = None, at: At = None) -> dict[str, Any]:
        """A file: its symbols, imports (resolved), importers, owners and history."""
        return ask(repo, lambda q, r: q.file(r, path, at))

    @tool
    def history_of(repo: Repo = None, path: str | None = None, symbol_id: str | None = None,
                   limit: int = 50) -> list[dict[str, Any]]:
        """Commits that changed a file (any branch) or a symbol (default branch), newest first."""
        if not path and not symbol_id:
            raise ToolError("pass path or symbol_id")
        return ask(repo, lambda q, r: q.history(r, path=path, symbol=symbol_id, limit=min(limit, 500)))

    @tool
    def what_changed_between(start: Annotated[str, Field(description="Older branch, tag or sha")],
                             end: Annotated[str | None, Field(description="Newer one; omit for the tip")] = None,
                             repo: Repo = None) -> dict[str, Any]:
        """Symbols and files added, removed and modified between two revisions, with the commits and pull requests."""
        return ask(repo, lambda q, r: q.changes(r, start, end))

    @tool
    def get_commit(sha: str, repo: Repo = None) -> dict[str, Any]:
        """A commit: files and symbols it changed, its pull requests, issues it fixes, its release, its summary."""
        return ask(repo, lambda q, r: q.commit(r, sha))

    @tool
    def get_pull_request(number: int, repo: Repo = None) -> dict[str, Any]:
        """A pull request: its commits, files, the issues it fixes and its summary."""
        return ask(repo, lambda q, r: q.pull(r, number))

    @tool
    def list_issues(repo: Repo = None, state: str | None = None, defects_only: bool = False,
                    limit: int = 100) -> list[dict[str, Any]]:
        """Issues, newest first; state open or closed; defects_only for issues with a defect label."""
        return ask(repo, lambda q, r: q.issues(r, state, True if defects_only else None, min(limit, 1000)))

    @tool
    def get_issue(number: int, repo: Repo = None) -> dict[str, Any]:
        """An issue: its text, what fixed it, and the enricher's analysis if there is one."""
        return ask(repo, lambda q, r: q.issue(r, number))

    @tool
    def suspects_for_issue(number: int, repo: Repo = None, at: At = None, limit: int = 20) -> dict[str, Any]:
        """The code an issue is most likely about, ranked with reasons, and the recent commits that changed it."""
        return ask(repo, lambda q, r: q.suspects(r, number, at, min(limit, 100)))

    @tool
    def get_release(tag: str, repo: Repo = None) -> dict[str, Any]:
        """A release: the commits since the previous one, their pull requests and the issues they fix."""
        return ask(repo, lambda q, r: q.release(r, tag))

    @tool
    def search_code(query: Annotated[str, Field(description="What to look for, in words: a behaviour, an error, "
                                                            "a concept, names")],
                    repo: Annotated[str | None, Field(description="Repository key; omit to search them all")] = None,
                    kinds: Annotated[list[Kind] | None, Field(description="Only these kinds; omit for all")] = None,
                    limit: Annotated[int, Field(ge=1, le=100)] = 10) -> dict[str, Any]:
        """Similarity search over the embedded graph: symbols (at the tip), commits, pull requests, issues and
        releases most like the query, best first. score is the cosine similarity. A symbol hit's key is a
        symbol_id for get_symbol, get_source and callers_of; a commit's key is its sha."""
        if vectors is None:
            raise ToolError("the vector index is off (TRACKER_EMBED=0 or TRACKER_GRAPH=0)")
        if repo is not None and repo not in queries:
            raise ToolError(f"{repo} is not tracked; tracked: {sorted(queries)}")
        try:
            hits = vectors.search(query, repo, list(kinds) if kinds else None, limit)
        except EmbedError as exc:
            raise ToolError(str(exc)) from exc
        return {"model": vectors.model, "hits": hits}

    @tool
    def recent_events(after: int = 0, repo: Repo = None,
                      kind: Annotated[str | None, Field(description='An event kind or family, e.g. "pr.*"')] = None,
                      limit: int = 100) -> dict[str, Any]:
        """The tracker's event log after a sequence number (commits, branches, tags, PRs, issues, releases)."""
        rows = store.events(after, repo, kind, min(limit, 1000))
        return {"events": rows, "last_seq": rows[-1]["seq"] if rows else after}

    return server


class TokenGate:
    """ASGI wrapper: every request needs "Authorization: Bearer <TRACKER_MCP_TOKEN>"; none configured = refused."""

    def __init__(self, app: Any, token: str) -> None:
        self.app, self.token = app, token

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            given = headers.get(b"authorization", b"").decode()
            given = given[7:].strip() if given.lower().startswith("bearer ") else ""
            if not self.token or not hmac.compare_digest(given.encode(), self.token.encode()):
                status = 403 if not self.token else 401
                body = b"the MCP token (TRACKER_MCP_TOKEN) is not configured" if not self.token else b"bad token"
                await send({"type": "http.response.start", "status": status,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def http_app(settings: Settings, store: Store, graph: GraphStore, vectors: VectorIndex | None = None) -> Any:
    from mcp.server.transport_security import TransportSecuritySettings

    server = build_server(settings, store, graph, vectors)
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"])
    return TokenGate(server.streamable_http_app(transport_security=security), settings.mcp_token)


def run(http: bool = False, host: str = "127.0.0.1", port: int = 9950) -> None:  # pragma: no cover - blocks
    from repo_tracker.components import open_components

    settings = Settings()
    parts = open_components(settings, graph=True)     # vectors as TRACKER_EMBED says: search_code needs them
    assert parts.graph is not None
    try:
        if http:
            import uvicorn

            uvicorn.run(http_app(settings, parts.store, parts.graph, parts.vectors), host=host, port=port,
                        log_level="warning")
        else:
            build_server(settings, parts.store, parts.graph, parts.vectors).run("stdio")
    finally:
        parts.close()
