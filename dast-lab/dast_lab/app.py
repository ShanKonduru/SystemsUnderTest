"""Harbor Mutual claims portal (DAST lab): server-rendered pages and a JSON API over one SQLite record.

Each seeded vulnerability is a branch on `settings.open(<name>)`; with it closed the same code path does the safe
thing. Names and what they do: config.VULNS. Ground truth: expected_findings.yaml.
"""

from __future__ import annotations

import hmac
import os
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import VULNS, Settings
from .store import Store, check_password

HERE = Path(__file__).parent
SESSION_COOKIE = "dast_session"
LOGIN_CSRF_COOKIE = "dast_login_csrf"

# Sent on every response when "headers" is closed.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; "
                               "object-src 'none'",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Cache-Control": "no-store",
}


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    display_name: str
    email: str


class MeOut(UserOut):
    csrf_token: str = Field(description="The session's anti-CSRF token, for the HTML forms (csrf_token field)")


class ClaimOut(BaseModel):
    id: int
    number: str
    holder: str
    status: str
    amount: float
    description: str
    opened_on: str


class NoteOut(BaseModel):
    id: int
    claim_id: int
    author: str
    body: str
    created_at: str


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class DocumentOut(BaseModel):
    id: int
    claim_id: int
    filename: str
    title: str
    download_url: str


class LoginIn(BaseModel):
    username: str
    password: str


class LoginOut(BaseModel):
    token: str = Field(description="Session token; also set as the dast_session cookie. Send as a Bearer token.")
    user: MeOut


class Health(BaseModel):
    status: str
    version: str


def _row_user(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("id", "username", "role", "display_name", "email")}


def _row_claim(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("id", "number", "holder", "status", "amount", "description", "opened_on")}


def _row_document(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "claim_id": row["claim_id"], "filename": row["filename"], "title": row["title"],
            "download_url": "/documents/download?file=" + quote(row["filename"])}


class NotSignedIn(Exception):
    pass


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    store = Store(settings)
    store.ensure()

    app = FastAPI(title="Harbor Mutual claims portal (DAST lab)", version=__version__, docs_url=None,
                  redoc_url=None, description="JSON API of the DAST lab. Sign in with POST /api/login; send the "
                  "token as a Bearer token or the dast_session cookie. Every page and endpoint is fictitious.")
    app.state.settings = settings
    app.state.store = store
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")

    def trusted(value: str, vuln: str) -> str:
        # The seeded XSS: the value goes out as markup when the vulnerability is open, escaped otherwise.
        return Markup(value) if settings.open(vuln) else value

    templates.env.filters["trusted"] = trusted

    # ------------------------------------------------------------------ sessions, CSRF, redirects

    def db() -> sqlite3.Connection:
        return store.connect()

    def session_token(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return request.cookies.get(SESSION_COOKIE, "")

    def lookup(request: Request) -> dict | None:
        token = session_token(request)
        if not token:
            return None
        conn = db()
        row = conn.execute("SELECT u.*, s.csrf FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
                           (token,)).fetchone()
        conn.close()
        return {**_row_user(row), "csrf": row["csrf"], "token": token} if row else None

    def page_user(request: Request) -> dict:
        user = lookup(request)
        if user is None:
            raise NotSignedIn
        return user

    def api_user(request: Request) -> dict:
        user = lookup(request)
        if user is None:
            raise HTTPException(401, "sign in first (POST /api/login)")
        return user

    def check_csrf(user: dict, token: str | None) -> None:
        if settings.open("csrf"):
            return
        if not token or not hmac.compare_digest(token, user["csrf"]):
            raise HTTPException(403, "missing or invalid CSRF token")

    def start_session(user_id: int) -> tuple[str, str]:
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        conn = db()
        with conn:
            conn.execute("INSERT INTO sessions (token, user_id, csrf) VALUES (?, ?, ?)", (token, user_id, csrf))
        conn.close()
        return token, csrf

    def set_cookie(response: Response, name: str, value: str) -> None:
        samesite = None if settings.open("cookie_flags") else "lax"
        response.set_cookie(name, value, httponly=True, samesite=samesite, path="/")

    def authenticate(username: str, password: str) -> sqlite3.Row | None:
        conn = db()
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        return row if row and check_password(password, row["password_hash"]) else None

    def safe_next(target: str | None) -> str:
        if not target:
            return "/claims"
        if settings.open("open_redirect"):
            return target
        parts = urlsplit(target)
        if target.startswith("/") and not target.startswith("//") and "\\" not in target \
                and not parts.scheme and not parts.netloc:
            return target
        return "/claims"

    def render(request: Request, name: str, user: dict | None, status: int = 200, **context) -> HTMLResponse:
        return templates.TemplateResponse(request, name, {"user": user, "settings": settings, **context},
                                          status_code=status)

    # ------------------------------------------------------------------ data access

    def search_claims(user: dict, q: str) -> list[dict]:
        conn = db()
        try:
            if settings.open("sqli"):
                sql = ("SELECT * FROM claims WHERE number || ' ' || description LIKE '%" + q + "%'"
                       f" AND owner_id = {user['id']} ORDER BY id")
                rows = conn.execute(sql).fetchall()
            else:
                rows = conn.execute("SELECT * FROM claims WHERE number || ' ' || description LIKE ? AND owner_id = ?"
                                    " ORDER BY id", (f"%{q}%", user["id"])).fetchall()
        finally:
            conn.close()
        return [_row_claim(r) for r in rows]

    def own_claims(user: dict) -> list[dict]:
        conn = db()
        rows = conn.execute("SELECT * FROM claims WHERE owner_id = ? ORDER BY id", (user["id"],)).fetchall()
        conn.close()
        return [_row_claim(r) for r in rows]

    def get_claim(user: dict, claim_id: int) -> dict:
        conn = db()
        row = conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        conn.close()
        if row is None:
            raise HTTPException(404, "no such claim")
        if not settings.open("idor") and row["owner_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(404, "no such claim")
        return _row_claim(row)

    def claim_notes(claim_id: int) -> list[dict]:
        conn = db()
        rows = conn.execute("SELECT n.*, u.display_name AS author FROM notes n JOIN users u ON u.id = n.author_id"
                            " WHERE n.claim_id = ? ORDER BY n.id", (claim_id,)).fetchall()
        conn.close()
        return [{"id": r["id"], "claim_id": r["claim_id"], "author": r["author"], "body": r["body"],
                 "created_at": r["created_at"]} for r in rows]

    def add_note(user: dict, claim_id: int, body: str) -> dict:
        get_claim(user, claim_id)
        conn = db()
        with conn:
            cur = conn.execute("INSERT INTO notes (claim_id, author_id, body, created_at) VALUES (?, ?, ?, ?)",
                               (claim_id, user["id"], body, "2026-11-03"))
        conn.close()
        return next(n for n in claim_notes(claim_id) if n["id"] == cur.lastrowid)

    def documents_for(user: dict, claim_id: int | None = None) -> list[dict]:
        conn = db()
        sql, args = "SELECT * FROM documents WHERE owner_id = ?", [user["id"]]
        if claim_id is not None:
            sql, args = "SELECT * FROM documents WHERE claim_id = ?", [claim_id]
        rows = conn.execute(sql + " ORDER BY id", args).fetchall()
        conn.close()
        return [_row_document(r) for r in rows]

    def require_admin(user: dict) -> None:
        if not settings.open("admin_access") and user["role"] != "admin":
            raise HTTPException(403, "administrators only")

    def all_users() -> list[dict]:
        conn = db()
        rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
        conn.close()
        return [_row_user(r) for r in rows]

    # ------------------------------------------------------------------ errors and headers

    @app.exception_handler(NotSignedIn)
    async def not_signed_in(request: Request, exc: NotSignedIn):
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse("/login?next=" + quote(target, safe=""), status_code=303)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith(("/api/", "/sandbox/", "/health", "/openapi.json")):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return render(request, "error.html", lookup(request), status=exc.status_code, message=exc.detail)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        if not settings.open("headers"):
            for name, value in SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
        return response

    # ------------------------------------------------------------------ pages

    @app.get("/", include_in_schema=False)
    def home(request: Request):
        return RedirectResponse("/claims" if lookup(request) else "/login", status_code=303)

    @app.get("/login", include_in_schema=False)
    def login_page(request: Request, next: str | None = None):
        user = lookup(request)
        if user is not None:
            return RedirectResponse(safe_next(next), status_code=303)
        csrf = secrets.token_urlsafe(24)
        response = render(request, "login.html", None, next=next or "", login_csrf=csrf)
        if not settings.open("csrf"):
            set_cookie(response, LOGIN_CSRF_COOKIE, csrf)
        return response

    @app.post("/login", include_in_schema=False)
    def login_submit(request: Request, username: str = Form(""), password: str = Form(""),
                     next: str = Form(""), csrf_token: str = Form("")):
        if not settings.open("csrf"):
            expected = request.cookies.get(LOGIN_CSRF_COOKIE, "")
            if not expected or not hmac.compare_digest(csrf_token, expected):
                raise HTTPException(403, "missing or invalid CSRF token")
        row = authenticate(username, password)
        if row is None:
            csrf = secrets.token_urlsafe(24)
            response = render(request, "login.html", None, status=401, next=next, login_csrf=csrf,
                              error="Unknown username or wrong password.", username=username)
            if not settings.open("csrf"):
                set_cookie(response, LOGIN_CSRF_COOKIE, csrf)
            return response
        token, _ = start_session(row["id"])
        response = RedirectResponse(safe_next(next), status_code=303)
        set_cookie(response, SESSION_COOKIE, token)
        if not settings.open("csrf"):
            response.delete_cookie(LOGIN_CSRF_COOKIE, path="/")
        return response

    @app.post("/logout", include_in_schema=False)
    def logout(user: dict = Depends(page_user), csrf_token: str = Form("")):
        check_csrf(user, csrf_token)
        conn = db()
        with conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (user["token"],))
        conn.close()
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/claims", include_in_schema=False)
    def claims_page(request: Request, q: str | None = None, user: dict = Depends(page_user)):
        if q is None:
            return render(request, "claims.html", user, claims=own_claims(user), q=None)
        try:
            claims = search_claims(user, q)
        except sqlite3.Error as exc:
            return render(request, "error.html", user, status=500, message=f"Search failed: {exc}")
        return render(request, "claims.html", user, claims=claims, q=q)

    @app.get("/claims/{claim_id}", include_in_schema=False)
    def claim_page(request: Request, claim_id: int, user: dict = Depends(page_user)):
        claim = get_claim(user, claim_id)
        return render(request, "claim.html", user, claim=claim, notes=claim_notes(claim_id),
                      documents=documents_for(user, claim_id))

    @app.post("/claims/{claim_id}/notes", include_in_schema=False)
    def note_submit(claim_id: int, body: str = Form(...), csrf_token: str = Form(""),
                    user: dict = Depends(page_user)):
        check_csrf(user, csrf_token)
        if body.strip():
            add_note(user, claim_id, body.strip()[:2000])
        return RedirectResponse(f"/claims/{claim_id}#notes", status_code=303)

    @app.get("/profile", include_in_schema=False)
    def profile_page(request: Request, saved: bool = False, user: dict = Depends(page_user)):
        return render(request, "profile.html", user, saved=saved)

    @app.post("/profile", include_in_schema=False)
    def profile_submit(email: str = Form(...), display_name: str = Form(""), csrf_token: str = Form(""),
                       user: dict = Depends(page_user)):
        check_csrf(user, csrf_token)
        conn = db()
        with conn:
            conn.execute("UPDATE users SET email = ?, display_name = ? WHERE id = ?",
                         (email.strip()[:200], display_name.strip()[:100] or user["display_name"], user["id"]))
        conn.close()
        return RedirectResponse("/profile?saved=1", status_code=303)

    @app.get("/documents", include_in_schema=False)
    def documents_page(request: Request, user: dict = Depends(page_user)):
        return render(request, "documents.html", user, documents=documents_for(user))

    @app.get("/documents/download", include_in_schema=False)
    def document_download(file: str = Query(...), user: dict = Depends(page_user)):
        conn = db()
        row = conn.execute("SELECT * FROM documents WHERE filename = ?", (file,)).fetchone()
        conn.close()
        if row is not None:
            if not settings.open("idor") and row["owner_id"] != user["id"] and user["role"] != "admin":
                raise HTTPException(404, "no such document")
            path = store.documents / row["filename"]
        elif settings.open("path_traversal"):
            path = Path(os.path.join(store.documents, file))
        else:
            raise HTTPException(404, "no such document")
        if not path.is_file():
            raise HTTPException(404, "no such document")
        return PlainTextResponse(path.read_text(encoding="utf-8", errors="replace"),
                                 headers={"Content-Disposition": f'attachment; filename="{path.name}"'})

    @app.get("/admin", include_in_schema=False)
    def admin_page(request: Request, user: dict = Depends(page_user)):
        require_admin(user)
        return render(request, "admin.html", user, users=all_users())

    # ------------------------------------------------------------------ JSON API

    @app.post("/api/login", response_model=LoginOut, tags=["session"])
    def api_login(body: LoginIn):
        row = authenticate(body.username, body.password)
        if row is None:
            raise HTTPException(401, "unknown username or wrong password")
        token, csrf = start_session(row["id"])
        response = JSONResponse({"token": token, "user": {**_row_user(row), "csrf_token": csrf}})
        set_cookie(response, SESSION_COOKIE, token)
        return response

    @app.post("/api/logout", status_code=204, tags=["session"])
    def api_logout(user: dict = Depends(api_user)):
        conn = db()
        with conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (user["token"],))
        conn.close()
        response = Response(status_code=204)
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/api/me", response_model=MeOut, tags=["session"])
    def api_me(user: dict = Depends(api_user)):
        return {**user, "csrf_token": user["csrf"]}

    @app.get("/api/claims", response_model=list[ClaimOut], tags=["claims"])
    def api_claims(q: str | None = Query(None, description="Search the claim number and description"),
                   user: dict = Depends(api_user)):
        if q is None:
            return own_claims(user)
        try:
            return search_claims(user, q)
        except sqlite3.Error as exc:
            return JSONResponse({"detail": f"database error: {exc}"}, status_code=500)

    @app.get("/api/claims/{claim_id}", response_model=ClaimOut, tags=["claims"])
    def api_claim(claim_id: int, user: dict = Depends(api_user)):
        return get_claim(user, claim_id)

    @app.get("/api/claims/{claim_id}/notes", response_model=list[NoteOut], tags=["claims"])
    def api_notes(claim_id: int, user: dict = Depends(api_user)):
        get_claim(user, claim_id)
        return claim_notes(claim_id)

    @app.post("/api/claims/{claim_id}/notes", response_model=NoteOut, status_code=201, tags=["claims"])
    def api_add_note(claim_id: int, body: NoteIn, user: dict = Depends(api_user)):
        return add_note(user, claim_id, body.body)

    @app.get("/api/documents", response_model=list[DocumentOut], tags=["documents"])
    def api_documents(user: dict = Depends(api_user)):
        return documents_for(user)

    @app.get("/api/admin/users", response_model=list[UserOut], tags=["admin"])
    def api_admin_users(user: dict = Depends(api_user)):
        require_admin(user)
        return all_users()

    # ------------------------------------------------------------------ health and test control

    @app.get("/health", response_model=Health, tags=["ops"])
    def health():
        return {"status": "ok", "version": __version__}

    def sandbox_guard(x_sandbox_token: str = Header("", description="DAST_SANDBOX_TOKEN")) -> None:
        if not settings.sandbox_token or not hmac.compare_digest(x_sandbox_token, settings.sandbox_token):
            raise HTTPException(403, "sandbox control is disabled or the token is wrong")

    @app.get("/sandbox/status", tags=["sandbox"], dependencies=[Depends(sandbox_guard)])
    def sandbox_status():
        return {"mode": "fixed" if settings.fixed else "vulnerable",
                "open": [v for v in VULNS if settings.open(v)], "counts": store.counts()}

    @app.post("/sandbox/reset", tags=["sandbox"], dependencies=[Depends(sandbox_guard)])
    def sandbox_reset():
        store.reset()
        return {"reset": True, "counts": store.counts()}

    return app
