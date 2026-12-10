"""HTTP service: polls every tracked repository on a timer and serves the event log.

GET  /healthz              liveness: tracked repositories, last event seq, whether a sync is running
GET  /repos                every tracked repository: default branch, last sync, last error, event count
GET  /repos/{key}          one of them (key as in the events: github:owner/name, git:name)
GET  /events               the log, oldest first: ?after=<seq>&repo=<key>&kind=<kind or family.*>&limit=<1-1000>
                           a consumer keeps the last seq it handled and asks again with after=<that seq>
POST /sync                 sync now (?repo=<key> for one repository)                  (needs the tracker token)

The tracker token goes in "Authorization: Bearer <TRACKER_TOKEN>" or "X-Tracker-Token"; with no token configured
POST /sync is refused. One service per database: it holds a single-writer lock beside tracker.db.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from harbor_agents.lock import single_writer

from repo_tracker import __version__
from repo_tracker.config import Settings
from repo_tracker.store import Store
from repo_tracker.sync import Report, Tracker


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
            store = Store(settings.db_path)
            state.update(store=store, tracker=Tracker(settings, store, transport), lock=asyncio.Lock())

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
                store.close()

    app = FastAPI(title="Harbor repo tracker", version=__version__, lifespan=lifespan)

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
                "last_seq": state["store"].last_seq(), "syncing": state["lock"].locked()}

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

    return app
