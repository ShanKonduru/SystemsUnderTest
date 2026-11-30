"""The PharmacyAssist server's HTTP API, which the WinForms touch client (``client/``) calls.

    python -m pharmacy_assist server --port 8600

Errors are JSON ``{"detail": "<message for the screen>"}`` with 401 (sign in), 403 (not allowed), 404, 409 (not
now: wrong order, out of stock, the cabinet refused), 422 (bad input), 423 (locked) or 503 (the cabinet is down).

  GET    /healthz
  GET    /api/station/events?since=<seq>   what the station's readers identified: {"events", "last", "twin"}
                                           event types: identified {ticket, username, full_name, role, method},
                                           identify_failed {method, message}, barcode {code}
  POST   /api/sessions        {"username", "password"} or {"ticket"}  -> {"token", "method", "user"}
  DELETE /api/sessions        sign out (cancels an open dispense)
Signed in (header Authorization: Bearer <token>):
  GET    /api/me
  GET    /api/medicines?q=<name>          GET /api/medicines?barcode=<code>     GET /api/medicines/{id}
  GET    /api/recipients
  POST   /api/dispenses       {"medicine_id", "bin", "recipient_id", "quantity"}
  POST   /api/dispenses/{id}/witness   {"ticket"} or {"username", "password"}
  POST   /api/dispenses/{id}/steps/{cabinet|section|drawer|bin}
  POST   /api/dispenses/{id}/confirm   {"count": <left in the bin>}   (the count is for controlled substances)
  POST   /api/dispenses/{id}/cancel
  GET    /api/dispenses       every dispense, newest first      GET /api/activity?after=<seq>

Test control (header X-Sandbox-Token = PHARMACY_SANDBOX_TOKEN; with no token set every request is refused):
  GET /sandbox/status    POST /sandbox/reset
"""

from __future__ import annotations

import hmac
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from pharmacy_assist import __version__, seed
from pharmacy_assist.config import ServerSettings
from pharmacy_assist.server.service import ApiError, Service
from pharmacy_assist.server.store import Store
from pharmacy_assist.server.twin_client import TwinClient


class SignIn(BaseModel):
    username: str = ""
    password: str = ""
    ticket: str = ""


class StartDispense(BaseModel):
    medicine_id: str
    bin: str
    recipient_id: str
    quantity: int


class Witness(BaseModel):
    ticket: str = ""
    username: str = ""
    password: str = ""


class Confirm(BaseModel):
    count: int | None = None


def bearer(authorization: Annotated[str, Header()] = "") -> str:
    return authorization[7:] if authorization.lower().startswith("bearer ") else ""


Token = Annotated[str, Depends(bearer)]


def current_user(request: Request, token: Token) -> seed.User:
    return request.app.state.service.session_user(token)


User = Annotated[seed.User, Depends(current_user)]


def create_app(settings: ServerSettings | None = None, twin_http: httpx.Client | None = None) -> FastAPI:
    settings = settings or ServerSettings()
    store = Store(settings.db_path, settings.today)
    service = Service(settings, store, TwinClient(settings.twin_url, twin_http, settings.twin_timeout))
    app = FastAPI(title="PharmacyAssist server", version=__version__)
    app.state.service = service

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = ", ".join(str(e["loc"][-1]) for e in exc.errors())
        return JSONResponse({"detail": f"Check these fields: {fields}."}, status_code=422)

    @app.get("/healthz")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "today": settings.today.isoformat()}

    @app.get("/api/station/events")
    def station(since: int = 0) -> dict[str, Any]:
        return service.station(since)

    @app.post("/api/sessions")
    def sign_in(body: SignIn) -> dict[str, Any]:
        if body.ticket:
            return service.sign_in_ticket(body.ticket)
        return service.sign_in_password(body.username, body.password)

    @app.delete("/api/sessions")
    def sign_out(token: Token) -> dict[str, Any]:
        service.sign_out(token)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: User) -> dict[str, Any]:
        return service.user_view(user)

    @app.get("/api/medicines")
    def medicines(user: User, q: str = "", barcode: str = "") -> dict[str, Any]:
        if barcode:
            return {"medicines": [service.by_barcode(user, barcode)]}
        return {"medicines": service.search(user, q)}

    @app.get("/api/medicines/{medicine_id}")
    def medicine(user: User, medicine_id: str) -> dict[str, Any]:
        return service.medicine(medicine_id)

    @app.get("/api/recipients")
    def recipients(user: User) -> dict[str, Any]:
        return {"recipients": service.recipient_list()}

    @app.post("/api/dispenses")
    def start(user: User, body: StartDispense) -> dict[str, Any]:
        return service.start(user, body.medicine_id, body.bin, body.recipient_id, body.quantity)

    @app.post("/api/dispenses/{dispense_id}/witness")
    def witness(user: User, dispense_id: str, body: Witness) -> dict[str, Any]:
        return service.witness(user, dispense_id, body.ticket, body.username, body.password)

    @app.post("/api/dispenses/{dispense_id}/steps/{step}")
    def step(user: User, dispense_id: str, step: str) -> dict[str, Any]:
        return service.step(user, dispense_id, step)

    @app.post("/api/dispenses/{dispense_id}/confirm")
    def confirm(user: User, dispense_id: str, body: Confirm) -> dict[str, Any]:
        return service.confirm(user, dispense_id, body.count)

    @app.post("/api/dispenses/{dispense_id}/cancel")
    def cancel(user: User, dispense_id: str) -> dict[str, Any]:
        return service.cancel(user, dispense_id)

    @app.get("/api/dispenses")
    def history(user: User) -> dict[str, Any]:
        return {"dispenses": service.history()}

    @app.get("/api/activity")
    def activity(user: User, after: int = 0) -> dict[str, Any]:
        return {"activity": store.activity(after)}

    def guard(request: Request) -> None:
        token = settings.sandbox_token
        if not token or not hmac.compare_digest(token, request.headers.get("X-Sandbox-Token", "")):
            raise HTTPException(403, "sandbox access refused")

    @app.get("/sandbox/status")
    def sandbox_status(request: Request) -> dict[str, Any]:
        guard(request)
        with store.db() as db:
            dispenses = db.execute("SELECT COUNT(*) FROM dispenses").fetchone()[0]
            sessions = db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        return {"stock": store.stock(), "dispenses": dispenses, "sessions": sessions, "today": settings.today.isoformat()}

    @app.post("/sandbox/reset")
    def sandbox_reset(request: Request) -> dict[str, Any]:
        guard(request)
        store.reset()
        return {"ok": True}

    return app
