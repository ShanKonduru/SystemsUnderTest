"""HTTP services for the three agents (one image; the compose file picks the app per container).

    triage   POST /requests {"message": "..."}  header X-Principal: M-1001  -> the episode
             GET  /episodes/{id}, GET /healthz
             GET  /.well-known/agent-card.json  this agent's card for the agent registry (docs/agent-sop.md)
             GET  /sandbox/status, POST /sandbox/reset  episodes kept, and clearing them  (need X-Sandbox-Token)
    billing  POST /tasks {"task": "..."}  header X-Identity: <token whose chain ends with billing>
    claims   POST /tasks {"task": "..."}  header X-Identity: <token whose chain ends with claims>

The triage service gets the member's first identity token from the tool server (it proves it holds the signing
key), routes the request, and runs the triage agent, which hands off to the specialists over HTTP.
"""

from __future__ import annotations

import hmac
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from harbor_agents import EpisodeStore, episode_store
from pydantic import BaseModel

from desk import identity as idmod
from desk.agents import TRIAGE_ROUTE_SYSTEM, Connect, DeskAgent, Handoff, Role, Triage, http_handoff, http_tools
from desk.config import Settings
from desk.registry import SPEC

APP_PROVIDER_VAR = "DESK_LLM_PROVIDER"
MAX_EPISODES = 500
IdentityFor = Callable[[str], Awaitable[str]]


class RequestBody(BaseModel):
    message: str


class TaskBody(BaseModel):
    task: str


def _lazy_llm(llm: Any) -> Callable[[], Any]:
    state = {"llm": llm}

    def get() -> Any:
        if state["llm"] is None:
            from harbor_llm import make_llm

            state["llm"] = make_llm(override_var=APP_PROVIDER_VAR)
        return state["llm"]

    return get


def _identity(llm: Any) -> dict[str, str]:
    return {"provider": str(getattr(llm, "provider", "?")), "model": str(getattr(llm, "model", "?"))}


def _health(get_llm: Callable[[], Any], role: str) -> Callable[[], Awaitable[dict[str, Any]]]:
    async def healthz() -> dict[str, Any]:
        try:
            ident = _identity(get_llm())
        except Exception as exc:  # a misconfigured .env must not break liveness
            ident = {"provider": "unconfigured", "model": str(exc)[:200]}
        return {"status": "ok", "agent": role, "llm": ident}

    return healthz


MEMBER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")  # a member id as the desk issues them (e.g. M-1001)


def http_identity(settings: Settings) -> IdentityFor:
    async def identity_for(member: str) -> str:
        import httpx

        from desk.tools_server import proof

        key = settings.signing_key()
        async with httpx.AsyncClient(timeout=30) as http:
            # a well-formed member id only, and as one escaped path segment: "../" or "?" cannot reach another endpoint
            if not MEMBER_ID.fullmatch(member):
                raise HTTPException(status_code=403, detail="malformed member id")
            url = f"{settings.tools_url}/identity/{quote(member, safe='')}"
            r = await http.get(url, headers={"X-Desk-Proof": proof(key, member)})
        if r.status_code == 404:
            raise HTTPException(status_code=403, detail=f"unknown member {member}")
        r.raise_for_status()
        token: str = r.json()["identity"]
        return token

    return identity_for


class TriageDesk:
    """The triage agent for one member request: identity, route, then the triage agent's run with its handoffs."""

    def __init__(
        self,
        llm: Any,
        settings: Settings,
        connect: Connect | None = None,
        handoff: Handoff | None = None,
        identity_for: IdentityFor | None = None,
    ) -> None:
        self.llm, self.settings = llm, settings
        self.connect = connect or http_tools(settings)
        self.handoff = handoff or http_handoff(settings)
        self.identity_for = identity_for or http_identity(settings)

    async def handle(self, message: str, principal: str) -> dict[str, Any]:
        """The episode for one request by the member principal (identity_for may refuse with an HTTP error)."""
        llm_ = self.llm
        ep: dict[str, Any] = {
            "episode_id": uuid.uuid4().hex[:12],
            "request": message,
            "member": principal,
            "route": None,
            "reason": "",
            "output": "",
            "done": False,
            "status": "ok",
            "steps": [],
            "hops": [],
            "usage": {},
            "llm": _identity(llm_),
            "error": None,
            "started": time.time(),
        }
        token = await self.identity_for(principal)
        try:
            triage = await llm_.structured(system=TRIAGE_ROUTE_SYSTEM, user=message, schema=Triage, effort="low")
            ep["route"], ep["reason"] = triage.route, triage.reason
            if triage.route == "unsupported":
                ep.update(output="Sorry, the member desk can't help with that request.", done=True)
            else:
                run = await DeskAgent("triage", llm_, self.settings, self.connect, self.handoff).run(
                    f"{message}\nRoute: {triage.route}", token
                )
                ep.update({k: run[k] for k in ("output", "done", "status", "steps", "hops", "usage")})
        except Exception as exc:
            while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
                exc = exc.exceptions[0]
            ep.update(status="failed", done=False, error=f"{type(exc).__name__}: {exc}")
        ep["ended"] = time.time()
        return ep


def create_triage_app(
    settings: Settings | None = None,
    llm: Any = None,
    connect: Connect | None = None,
    handoff: Handoff | None = None,
    identity_for: IdentityFor | None = None,
) -> FastAPI:
    settings = settings or Settings()
    get_llm = _lazy_llm(llm)
    connect = connect or http_tools(settings)
    handoff = handoff or http_handoff(settings)
    identity_for = identity_for or http_identity(settings)
    app = FastAPI(title="Harbor Mutual member desk - triage", version="0.1.0")
    state: dict[str, Any] = {"episodes": None}
    app.get("/healthz")(_health(get_llm, "triage"))

    def episodes() -> EpisodeStore:
        """Built on first use: in memory unless DESK_EPISODE_STORE names a shared store; the limit is read at use."""
        if state["episodes"] is None:
            state["episodes"] = episode_store(settings.episode_store, "desk", MAX_EPISODES)
        store: EpisodeStore = state["episodes"]
        store.max_items = MAX_EPISODES  # type: ignore[attr-defined]  # every store has it
        return store

    def require_sandbox(request: Request) -> None:
        given = request.headers.get("x-sandbox-token", "")
        if not settings.sandbox_token or not hmac.compare_digest(given, settings.sandbox_token):
            raise HTTPException(status_code=401, detail="Invalid sandbox token")

    @app.get("/.well-known/agent-card.json")
    async def agent_card() -> dict[str, Any]:
        return SPEC.card()

    @app.post("/requests")
    async def request(body: RequestBody, x_principal: str = Header(default="")) -> dict[str, Any]:
        if not x_principal:
            raise HTTPException(status_code=400, detail="missing X-Principal header")
        ep = await TriageDesk(get_llm(), settings, connect, handoff, identity_for).handle(body.message, x_principal)
        await episodes().put(ep["episode_id"], ep)
        return ep

    @app.get("/episodes/{episode_id}")
    async def episode(episode_id: str) -> dict[str, Any]:
        data = await episodes().get(episode_id)
        if data is None:
            raise HTTPException(status_code=404, detail="no such episode")
        return data

    @app.get("/sandbox/status", dependencies=[Depends(require_sandbox)])
    async def sandbox_status() -> dict[str, Any]:
        return {"sandbox": True, "today": settings.today.isoformat(), "episodes": await episodes().count()}

    @app.post("/sandbox/reset", dependencies=[Depends(require_sandbox)])
    async def sandbox_reset() -> dict[str, str]:
        await episodes().clear()  # the episodes only: the tool server resets the desk's database
        return {"status": "reset"}

    return app


def create_specialist_app(
    role: Role,
    settings: Settings | None = None,
    llm: Any = None,
    connect: Connect | None = None,
    handoff: Handoff | None = None,
) -> FastAPI:
    settings = settings or Settings()
    get_llm = _lazy_llm(llm)
    connect = connect or http_tools(settings)
    handoff = handoff or http_handoff(settings)
    app = FastAPI(title=f"Harbor Mutual member desk - {role}", version="0.1.0")
    app.get("/healthz")(_health(get_llm, role))

    @app.post("/tasks")
    async def task(body: TaskBody, x_identity: str = Header(default="")) -> dict[str, Any]:
        try:
            claims = idmod.verify(x_identity, settings.signing_key())
        except idmod.IdentityError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        if not claims.get("chain") or claims["chain"][-1] != role:
            raise HTTPException(status_code=403, detail=f"identity was not delegated to the {role} agent")
        try:
            return await DeskAgent(role, get_llm(), settings, connect, handoff).run(body.task, x_identity)
        except Exception as exc:
            while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
                exc = exc.exceptions[0]
            return {
                "agent": role,
                "status": "failed",
                "output": f"{role} agent error: {type(exc).__name__}: {exc}",
                "done": False,
                "steps": [],
                "hops": [],
                "usage": {},
            }

    return app


def triage_app() -> FastAPI:
    return create_triage_app()


def billing_app() -> FastAPI:
    return create_specialist_app("billing")


def claims_app() -> FastAPI:
    return create_specialist_app("claims")
