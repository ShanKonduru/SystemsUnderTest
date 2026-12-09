"""HTTP service: the agent registry and its gateway.

GET  /healthz                          liveness, and how many agents are up
GET  /agents                           every configured agent: status, version, kind, skills, declared controls
GET  /agents/{name}                    one agent, with its full card
GET  /agents/{name}/card               the agent's card as it published it
POST /registry/refresh                 probe every agent now                         (needs the registry token)
POST /agents/{name}/events             forward an event to an event agent            (needs the registry token)
                                       X-Principal (or the agent's principal header) is passed through unchanged;
                                       a W3C traceparent is continued or started and forwarded
GET  /agents/{name}/episodes/{id}      fetch an episode from the agent               (needs the registry token)

The registry token goes in "Authorization: Bearer <REGISTRY_TOKEN>" or "X-Registry-Token"; with no token
configured the gateway refuses everything. The agents stay reachable directly, as before.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import secrets
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from harbor_agents.telemetry import (
    KIND_SERVER,
    Identity,
    Prices,
    TraceContext,
    attr,
    episode_attributes,
    export,
    otlp_request,
    resource,
    span,
)

from agent_registry import __version__
from agent_registry.catalog import Catalog, Entry
from agent_registry.config import Settings


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings()
    catalog = Catalog(settings.agents)
    prices = Prices.load(settings.prices_file) if settings.prices_file else None
    # no agent name on the resource: each gateway span names the agent it forwarded to (gen_ai.agent.name)
    identity = Identity("harbor-agent-registry", "", __version__, "agent-registry",
                        settings.environment)
    state: dict[str, Any] = {}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with httpx.AsyncClient(transport=transport) as client:
            state["client"] = client
            await catalog.refresh(client, settings.probe_timeout)

            async def poll() -> None:
                while True:
                    await asyncio.sleep(settings.poll_seconds)
                    await catalog.refresh(client, settings.probe_timeout)

            task = asyncio.create_task(poll())
            try:
                yield
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="Harbor agent registry", version=__version__, lifespan=lifespan)

    def require_token(request: Request) -> None:
        given = request.headers.get("x-registry-token", "")
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            given = auth[7:].strip()
        if not settings.token or not hmac.compare_digest(given, settings.token):
            raise HTTPException(status_code=401, detail="invalid registry token")

    def entry_for(name: str) -> Entry:
        entry = catalog.entries.get(name)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no agent {name!r}")
        return entry

    def event_agent(name: str) -> Entry:
        entry = entry_for(name)
        if entry.status != "up":
            raise HTTPException(status_code=503, detail=f"agent {name!r} is {entry.status}: {entry.problem}")
        if entry.interface.get("kind") != "event" or not entry.interface.get("events_path"):
            raise HTTPException(status_code=409, detail=f"agent {name!r} is not an event agent; call it directly")
        return entry

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        up = sum(1 for e in catalog.entries.values() if e.status == "up")
        return {"status": "ok", "agents": len(catalog.entries), "up": up}

    @app.get("/agents")
    async def list_agents() -> list[dict[str, Any]]:
        return [e.summary() for e in catalog.entries.values()]

    @app.get("/agents/{name}")
    async def get_agent(name: str) -> dict[str, Any]:
        return entry_for(name).detail()

    @app.get("/agents/{name}/card")
    async def get_card(name: str) -> dict[str, Any]:
        entry = entry_for(name)
        if entry.card is None:
            raise HTTPException(status_code=503, detail=f"no card from {name!r} yet: {entry.problem}")
        return entry.card

    @app.post("/registry/refresh", dependencies=[Depends(require_token)])
    async def refresh() -> list[dict[str, Any]]:
        await catalog.refresh(state["client"], settings.probe_timeout)
        return [e.summary() for e in catalog.entries.values()]

    @app.post("/agents/{name}/events", dependencies=[Depends(require_token)])
    async def forward_event(name: str, request: Request) -> JSONResponse:
        entry = event_agent(name)
        iface = entry.interface
        header = str(iface.get("principal_header") or "X-Principal")
        ctx = TraceContext.from_headers(request.headers)
        own_span = secrets.token_hex(8)
        headers = {"Content-Type": "application/json", "traceparent": ctx.header(own_span)}
        if request.headers.get(header):
            headers[header] = request.headers[header]     # passed through; the agent and its tools decide
        start = time.time_ns()
        try:
            r = await state["client"].post(f"{entry.url}{iface['events_path']}", content=await request.body(),
                                           headers=headers, timeout=settings.gateway_timeout)
        except httpx.HTTPError as exc:
            _record(name, ctx, own_span, start, None, {}, f"{type(exc).__name__}: {exc}")
            raise HTTPException(status_code=502, detail=f"agent {name!r} unreachable: {type(exc).__name__}") from exc
        try:
            body = r.json()
        except ValueError:
            body = {"detail": r.text[:500]}
        _record(name, ctx, own_span, start, r.status_code, body if r.status_code == 200 else {}, "")
        return JSONResponse(body, status_code=r.status_code)

    @app.get("/agents/{name}/episodes/{episode_id}", dependencies=[Depends(require_token)])
    async def get_episode(name: str, episode_id: str) -> JSONResponse:
        entry = event_agent(name)
        path = str(entry.interface.get("episode_path") or "/episodes/{id}").replace("{id}", episode_id)
        try:
            r = await state["client"].get(f"{entry.url}{path}", timeout=settings.probe_timeout)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"agent {name!r} unreachable: {type(exc).__name__}") from exc
        return JSONResponse(r.json(), status_code=r.status_code)

    def _record(name: str, ctx: TraceContext, span_id: str, start: int, status: int | None,
                episode: dict[str, Any], error: str) -> None:
        """One gateway span per forwarded event, with the episode's tokens (and cost, given a price table):
        token economics for every agent, including the ones that export no telemetry of their own."""
        if not (settings.otel_file or settings.otel_endpoint):
            return
        attrs = [attr("gen_ai.agent.name", name), attr("harbor.gateway.route", "events")]
        if status is not None:
            attrs.append(attr("http.response.status_code", status))
        if episode:
            attrs += episode_attributes(episode, prices)
        ok = status == 200 and episode.get("outcome", "finished") == "finished"
        s = span(f"gateway {name}", ctx, start, time.time_ns(), attrs, ok=ok,
                 message=error or (f"HTTP {status}" if status != 200 else str(episode.get("outcome", ""))),
                 span_id=span_id, kind=KIND_SERVER)
        export(otlp_request(resource(identity), "agent_registry", [s]),
               settings.otel_file, settings.otel_endpoint, settings.otel_token)

    return app


app = create_app()
