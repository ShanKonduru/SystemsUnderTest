"""The digital twin's HTTP API and its simulator page.

    python -m pharmacy_assist twin --port 8610        # http://127.0.0.1:8610  (the simulator page)

Readers (what a person does at the station; each read becomes an event):
  POST /api/devices/fingerprint {"template": "FP-1001"}
  POST /api/devices/rfid        {"uid": "04A1B2C3"}
  POST /api/devices/barcode     {"code": "0312345000011"}
  GET  /api/events?since=<seq>  -> {"events": [{seq, at, device, value}], "last"}

Cabinets (what the server tells the hardware to do; refused with 409 out of physical order):
  POST /api/cabinet/unlock  {"cabinet": "A"}
  POST /api/cabinet/section {"cabinet": "A", "section": 1}
  POST /api/cabinet/drawer  {"cabinet": "A", "section": 1, "drawer": 2}
  POST /api/cabinet/bin     {"bin": "A-1-2-03"}
  POST /api/cabinet/take    {"bin": "A-1-2-03", "quantity": 2}   -> {"left"}
  POST /api/cabinet/close
  GET  /api/state           every cabinet, section, drawer and bin with its count; the twin's log
  GET  /api/catalog         the fingers, badges and packages the simulator page offers
  GET  /healthz

Test control (header X-Sandbox-Token = TWIN_SANDBOX_TOKEN; with no token set every request is refused):
  GET /sandbox/status   POST /sandbox/reset
"""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pharmacy_assist import __version__, seed
from pharmacy_assist.config import TwinSettings
from pharmacy_assist.twin.state import Twin, TwinError

STATIC = Path(__file__).parent / "static"
ASSETS = ("app.js", "style.css")


def _page() -> str:
    """index.html with each asset's link carrying a hash of its content, so a changed file is a new URL to a browser
    that cached the old one."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for name in ASSETS:
        digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"/static/{name}"', f'"/static/{name}?v={digest}"')
    return html


class Fingerprint(BaseModel):
    template: str = ""


class Badge(BaseModel):
    uid: str = ""


class Barcode(BaseModel):
    code: str = ""


class Place(BaseModel):
    cabinet: str = ""
    section: int = Field(default=1)
    drawer: int = Field(default=1)


class BinRef(BaseModel):
    bin: str = ""


class Take(BaseModel):
    bin: str = ""
    quantity: int = 1


def catalog() -> dict[str, Any]:
    fingers = [{"value": u.fingerprint, "label": f"{u.full_name} ({u.fingerprint})"} for u in seed.USERS]
    fingers.append({"value": seed.UNKNOWN_FINGERPRINT, "label": f"Not enrolled ({seed.UNKNOWN_FINGERPRINT})"})
    badges = [{"value": u.badge, "label": f"{u.full_name} ({u.badge})"} for u in seed.USERS]
    badges.append({"value": seed.UNKNOWN_BADGE, "label": f"Unknown badge ({seed.UNKNOWN_BADGE})"})
    packages = [{"value": m.barcode, "label": f"{m.display} ({m.barcode})"} for m in seed.MEDICINES]
    packages.append({"value": seed.UNKNOWN_BARCODE, "label": f"Unknown package ({seed.UNKNOWN_BARCODE})"})
    return {"fingerprints": fingers, "badges": badges, "packages": packages}


def create_app(settings: TwinSettings | None = None) -> FastAPI:
    settings = settings or TwinSettings()
    twin = Twin(settings.state_path)
    app = FastAPI(title="PharmacyAssist digital twin", version=__version__)
    app.state.twin = twin

    @app.exception_handler(TwinError)
    async def twin_error(_: Request, exc: TwinError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    @app.get("/healthz")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "cabinets": list(seed.CABINETS)}

    @app.get("/")
    def page() -> HTMLResponse:
        return HTMLResponse(_page())

    @app.get("/api/catalog")
    def get_catalog() -> dict[str, Any]:
        return catalog()

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        return twin.state()

    @app.get("/api/events")
    def get_events(since: int = 0) -> dict[str, Any]:
        return twin.events_since(since)

    @app.post("/api/devices/fingerprint")
    def fingerprint(body: Fingerprint) -> dict[str, Any]:
        return twin.read("fingerprint", body.template)

    @app.post("/api/devices/rfid")
    def rfid(body: Badge) -> dict[str, Any]:
        return twin.read("rfid", body.uid)

    @app.post("/api/devices/barcode")
    def barcode(body: Barcode) -> dict[str, Any]:
        return twin.read("barcode", body.code)

    @app.post("/api/cabinet/unlock")
    def unlock(body: Place) -> dict[str, Any]:
        twin.unlock(body.cabinet)
        return {"ok": True}

    @app.post("/api/cabinet/section")
    def section(body: Place) -> dict[str, Any]:
        twin.light_section(body.cabinet, body.section)
        return {"ok": True}

    @app.post("/api/cabinet/drawer")
    def drawer(body: Place) -> dict[str, Any]:
        twin.open_drawer_at(body.cabinet, body.section, body.drawer)
        return {"ok": True}

    @app.post("/api/cabinet/bin")
    def open_bin(body: BinRef) -> dict[str, Any]:
        twin.open_bin_at(body.bin)
        return {"ok": True}

    @app.post("/api/cabinet/take")
    def take(body: Take) -> dict[str, Any]:
        return {"left": twin.take(body.bin, body.quantity)}

    @app.post("/api/cabinet/close")
    def close() -> dict[str, Any]:
        twin.close()
        return {"ok": True}

    def guard(request: Request) -> None:
        token = settings.sandbox_token
        given = request.headers.get("X-Sandbox-Token", "")
        if not token or not hmac.compare_digest(token, given):
            raise HTTPException(403, "sandbox access refused")

    @app.get("/sandbox/status")
    def sandbox_status(request: Request) -> dict[str, Any]:
        guard(request)
        return {"counts": twin.counts(), "open_bin": twin.open_bin, "unlocked": twin.unlocked, "last_event": twin.seq}

    @app.post("/sandbox/reset")
    def sandbox_reset(request: Request) -> dict[str, Any]:
        guard(request)
        twin.reset()
        return {"ok": True}

    @app.middleware("http")
    async def revalidate_the_page(request: Request, call_next: Any) -> Any:
        # The simulator page and its files change with the image; without this a browser keeps the old ones.
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app

