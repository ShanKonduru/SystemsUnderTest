"""HTTP service: polls every tracked repository on a timer and serves the event log.

GET  /healthz              liveness: tracked repositories, last event seq, whether a sync is running
GET  /repos                every tracked repository: default branch, last sync, last error, event count
GET  /repos/{key}          one of them (key as in the events: github:owner/name, git:name)
GET  /events               the log, oldest first: ?after=<seq>&repo=<key>&kind=<kind or family.*>&limit=<1-1000>
                           a consumer keeps the last seq it handled and asks again with after=<that seq>
POST /sync                 sync now (?repo=<key> for one repository)                  (needs the tracker token)

The code graph (each takes repo=<key>, optional when one repository is tracked, and at=<branch, tag or sha>):
GET  /graph/stats                      files by language, symbols by kind, references, revision
GET  /graph/symbols?q=&kind=&limit=    find symbols by name, qualified name or id (* is a wildcard)
GET  /graph/symbol?id=                 one symbol: owners, introduced, callers, callees, tests, history
GET  /graph/callers?id=  /graph/callees?id=  /graph/tests?id=
GET  /graph/file?path=                 symbols, imports (resolved), importers, owners, history
GET  /graph/changes?from=&to=          symbols, files, commits and pull requests between two revisions
GET  /graph/commit?sha=  /graph/pull?number=  /graph/issue?number=  /graph/release?tag=
GET  /graph/suspects?number=&at=&limit=   the code an issue is most likely about, ranked with reasons
GET  /graph/source?id=&at=             a symbol's source text

GET  /ui/                              the browser UI (GET / redirects there): search, repositories, symbols with
                                       their call graph and source, files, commits, pull requests, issues with
                                       their suspects, releases, what changed between two points

Vectors (TRACKER_EMBED=1, the default; refreshed after every graph build):
GET  /search?q=&repo=&kind=&limit=     symbols, commits, pull requests, issues and releases most similar to q
                                       (kind: one or more of symbol,commit,pull,issue,release, comma-separated)
GET  /vectors                          how many documents each repository has embedded, by model and kind

The tracker token goes in "Authorization: Bearer <TRACKER_TOKEN>" or "X-Tracker-Token"; with no token configured
POST /sync is refused. One service per data folder: it holds a single-writer lock beside data/tracker.db (the lock
file is there even when the database is PostgreSQL), and it upgrades the database to the newest migration on start.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from harbor_agents.lock import single_writer

from repo_tracker import __version__
from repo_tracker.components import open_components
from repo_tracker.config import Settings
from repo_tracker.db import current
from repo_tracker.graph import GraphQuery, NotFound
from repo_tracker.store import Store
from repo_tracker.sync import Report, Tracker
from repo_tracker.vectors import KINDS, EmbedError

UI = Path(__file__).resolve().parent / "ui"


def create_app(settings: Settings | None = None, transport: httpx.BaseTransport | None = None) -> FastAPI:
    settings = settings or Settings()
    keys = {spec.key for spec in settings.repos}
    state: dict[str, Any] = {}

    async def run(only: str | None = None) -> list[Report]:
        async with state["lock"]:
            return await asyncio.to_thread(state["tracker"].sync_all, only)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with single_writer(settings.db_path):
            parts = open_components(settings)
            graph = parts.graph
            tracker = Tracker(settings, parts.store, transport, graph, parts.vectors)
            queries = {spec.key: GraphQuery(graph, tracker.mirror(spec)) for spec in settings.repos} if graph else {}
            state.update(store=parts.store, tracker=tracker, lock=asyncio.Lock(), queries=queries,
                         vectors=parts.vectors, db=parts.db, revision=current(parts.db))

            async def poll() -> None:
                while True:
                    await run()
                    await asyncio.sleep(settings.poll_seconds)

            task = asyncio.create_task(poll()) if settings.poll_seconds > 0 else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                parts.close()

    app = FastAPI(title="Harbor repo tracker", version=__version__, lifespan=lifespan)
    # the browser UI: a static page over this API (search, call graphs, files, history); read-only
    app.mount("/ui", StaticFiles(directory=UI, html=True), name="ui")

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/ui/")

    def require_token(request: Request) -> None:
        given = request.headers.get("x-tracker-token", "")
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            given = auth[7:].strip()
        if not settings.token:
            raise HTTPException(403, "the tracker token (TRACKER_TOKEN) is not configured: writes are refused")
        if not hmac.compare_digest(given.encode(), settings.token.encode()):
            raise HTTPException(401, "missing or wrong tracker token")

    def describe(spec_key: str) -> dict[str, Any]:
        store: Store = state["store"]
        row = store.repo(spec_key) or {"key": spec_key, "last_sync_at": None}
        return {**row, "events": store.count(spec_key)}

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "repos": len(keys),
                "last_seq": state["store"].last_seq(), "syncing": state["lock"].locked(),
                "database": {"dialect": state["db"].dialect, "revision": state["revision"]},
                "vectors": state["vectors"].model if state["vectors"] else None}

    @app.get("/repos")
    def repos() -> dict[str, Any]:
        return {"repos": [describe(spec.key) for spec in settings.repos]}

    @app.get("/repos/{key:path}")
    def repo(key: str) -> dict[str, Any]:
        if key not in keys:
            raise HTTPException(404, f"{key} is not tracked (TRACKER_REPOS)")
        return describe(key)

    @app.get("/events")
    def events(after: int = Query(0, ge=0), repo: str | None = None, kind: str | None = None,
               limit: int = Query(100, ge=1, le=1000)) -> dict[str, Any]:
        rows = state["store"].events(after=after, repo=repo, kind=kind, limit=limit)
        return {"events": rows, "last_seq": rows[-1]["seq"] if rows else after}

    @app.post("/sync", dependencies=[Depends(require_token)])
    async def sync(repo: str | None = None) -> dict[str, Any]:
        if repo is not None and repo not in keys:
            raise HTTPException(404, f"{repo} is not tracked (TRACKER_REPOS)")
        return {"reports": [r.as_dict() for r in await run(repo)]}

    # ------------------------------------------------------------------ vectors
    def index() -> Any:
        if state["vectors"] is None:
            raise HTTPException(404, "the vector index is off (TRACKER_EMBED=0 or TRACKER_GRAPH=0)")
        return state["vectors"]

    @app.get("/search")
    def search(q: str = Query(min_length=1), repo: str | None = None, kind: str | None = None,
               limit: int = Query(10, ge=1, le=100)) -> dict[str, Any]:
        vectors = index()
        if repo is not None and repo not in keys:
            raise HTTPException(404, f"{repo} is not tracked (TRACKER_REPOS)")
        kinds = [k.strip() for k in kind.split(",") if k.strip()] if kind else None
        if kinds and (bad := sorted(set(kinds) - set(KINDS))):
            raise HTTPException(400, f"unknown kind {', '.join(bad)}: use {', '.join(KINDS)}")
        try:
            hits = vectors.search(q, repo, kinds, limit)
        except EmbedError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"model": vectors.model, "hits": hits}

    @app.get("/vectors")
    def vector_stats() -> dict[str, Any]:
        vectors = index()
        return {"model": vectors.model, "counts": vectors.stats()}

    # ------------------------------------------------------------------ the code graph
    def ask(repo: str | None, question: Callable[[GraphQuery, str], Any]) -> Any:
        if not state["queries"]:
            raise HTTPException(404, "the code graph is off (TRACKER_GRAPH=0)")
        if repo is None:
            if len(keys) != 1:
                raise HTTPException(400, "several repositories are tracked: say which with repo=<key>")
            repo = next(iter(keys))
        if repo not in keys:
            raise HTTPException(404, f"{repo} is not tracked (TRACKER_REPOS)")
        try:
            return question(state["queries"][repo], repo)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/graph/stats")
    def graph_stats(repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.stats(r, at))

    @app.get("/graph/symbols")
    def graph_symbols(q: str, repo: str | None = None, at: str | None = None, kind: str | None = None,
                      limit: int = Query(50, ge=1, le=500)) -> Any:
        return ask(repo, lambda g, r: {"symbols": g.find(r, q, at, kind, limit)})

    @app.get("/graph/symbol")
    def graph_symbol(id: str, repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.symbol(r, id, at))

    @app.get("/graph/callers")
    def graph_callers(id: str, repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.callers(r, id, at))

    @app.get("/graph/callees")
    def graph_callees(id: str, repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.callees(r, id, at))

    @app.get("/graph/tests")
    def graph_tests(id: str, repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.tests_for(r, id, at))

    @app.get("/graph/file")
    def graph_file(path: str, repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.file(r, path, at))

    @app.get("/graph/changes")
    def graph_changes(start: str = Query(alias="from"), end: str | None = Query(None, alias="to"),
                      repo: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.changes(r, start, end))

    @app.get("/graph/commit")
    def graph_commit(sha: str, repo: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.commit(r, sha))

    @app.get("/graph/pull")
    def graph_pull(number: int, repo: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.pull(r, number))

    @app.get("/graph/issue")
    def graph_issue(number: int, repo: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.issue(r, number))

    @app.get("/graph/suspects")
    def graph_suspects(number: int, repo: str | None = None, at: str | None = None,
                       limit: int = Query(20, ge=1, le=100)) -> Any:
        return ask(repo, lambda q, r: q.suspects(r, number, at, limit))

    @app.get("/graph/source")
    def graph_source(id: str, repo: str | None = None, at: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.source(r, id, at))

    @app.get("/graph/release")
    def graph_release(tag: str, repo: str | None = None) -> Any:
        return ask(repo, lambda q, r: q.release(r, tag))

    return app
