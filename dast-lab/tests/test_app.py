"""The portal's ordinary behaviour, settings, test control and the OpenAPI document."""

import re

import pytest
from conftest import ACCOUNTS, PASSWORDS, sign_in

from dast_lab import __main__ as entry
from dast_lab.app import SECURITY_HEADERS, create_app
from dast_lab.config import VULNS, Account, Settings, parse_vulns
from tools import export_openapi


def form_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return match.group(1) if match else ""


def browser_login(client, username="alice", password=PASSWORDS["user"], next_=""):
    page = client.get("/login")
    return client.post("/login", data={"username": username, "password": password, "next": next_,
                                       "csrf_token": form_token(page.text)})


# ---------------------------------------------------------------- settings

def test_parse_vulns():
    assert parse_vulns(False, None) == frozenset(VULNS)
    assert parse_vulns(False, " ALL ") == frozenset(VULNS)
    assert parse_vulns(False, "none") == frozenset()
    assert parse_vulns(True, "sqli") == frozenset()
    assert parse_vulns(False, "sqli, idor,") == {"sqli", "idor"}
    with pytest.raises(ValueError, match="unknown DAST_VULNS: nope"):
        parse_vulns(False, "sqli,nope")


def test_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DAST_DATA", str(tmp_path))
    monkeypatch.setenv("DAST_USER_USERNAME", "carol")
    monkeypatch.setenv("DAST_USER_PASSWORD", "pw")
    monkeypatch.setenv("DAST_FIXED", "true")
    monkeypatch.setenv("DAST_SANDBOX_TOKEN", "t")
    s = Settings.from_env()
    assert s.data_dir == tmp_path and s.fixed and s.sandbox_token == "t"
    assert [(a.username, a.role) for a in s.accounts] == [("carol", "user"), ("bob", "user"), ("admin", "admin")]
    assert s.accounts[0].password == "pw" and s.accounts[1].password == ""
    monkeypatch.setenv("DAST_FIXED", "0")
    monkeypatch.setenv("DAST_VULNS", "headers")
    assert Settings.from_env().vulns == {"headers"}


def test_main_runs_uvicorn(monkeypatch):
    seen = {}
    monkeypatch.setattr(entry.uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    entry.main(["--port", "8201"])
    assert seen == {"app": "dast_lab.server:app", "host": "127.0.0.1", "port": 8201, "server_header": False}


# ---------------------------------------------------------------- sign-in and pages

@pytest.mark.parametrize("mode", ["vulnerable", "fixed"])
def test_browser_sign_in_and_pages(request, mode):
    client = request.getfixturevalue(mode)
    assert client.get("/").headers["location"] == "/login"
    assert client.get("/claims").headers["location"] == "/login?next=%2Fclaims"
    assert client.get("/claims?q=a").headers["location"] == "/login?next=%2Fclaims%3Fq%3Da"
    page = client.get("/login")
    for testid in ("login-form", "login-username", "login-password", "login-submit"):
        assert f'data-testid="{testid}"' in page.text
    r = browser_login(client, next_="/documents")
    assert r.status_code == 303 and r.headers["location"] == "/documents"
    assert client.get("/").headers["location"] == "/claims"
    claims = client.get("/claims").text
    assert claims.count('data-testid="claim-row"') == 3 and 'data-testid="nav-admin"' not in claims
    assert 'data-testid="nav-user">Alice Moreno<' in claims
    detail = client.get("/claims/1").text
    assert "CLM-1001" in detail and 'data-testid="note-form"' in detail and "Roofer&#39;s estimate" in detail
    assert client.get("/claims/3").text.count('data-testid="claim-documents-empty"') == 1
    assert client.get("/documents").text.count('data-testid="document-row"') == 2
    assert client.get("/documents/download", params={"file": "CLM-1001-estimate.txt"}).text.startswith("Roofer")
    assert client.get("/profile").status_code == 200
    assert client.get("/claims", params={"q": "zzz"}).text.count('data-testid="claims-empty"') == 1
    assert "1 result(s)" in client.get("/claims", params={"q": "Hail"}).text


@pytest.mark.parametrize("mode", ["vulnerable", "fixed"])
def test_wrong_password_and_unset_password(request, mode):
    client = request.getfixturevalue(mode)
    r = browser_login(client, password="wrong")
    assert r.status_code == 401 and 'data-testid="login-error"' in r.text
    assert client.post("/api/login", json={"username": "nobody", "password": "x"}).status_code == 401


def test_account_without_a_password_cannot_sign_in(make_client):
    client = make_client()
    settings = client.app.state.settings
    accounts = (Account("alice", "", "user", "A", "a@x"), *ACCOUNTS[1:])
    client.app.state.store.settings = Settings(settings.data_dir, settings.vulns, accounts)
    client.app.state.store.reset()
    assert client.post("/api/login", json={"username": "alice", "password": ""}).status_code == 401


@pytest.mark.parametrize("mode", ["vulnerable", "fixed"])
def test_admin_sees_admin_pages(request, mode):
    client = request.getfixturevalue(mode)
    browser_login(client, "admin", PASSWORDS["admin"])
    assert 'data-testid="nav-admin"' in client.get("/claims").text
    assert client.get("/admin").text.count('data-testid="admin-user-row"') == 3
    assert client.get("/claims/4").status_code == 200
    assert client.get("/documents/download", params={"file": "CLM-2001-fire-report.txt"}).status_code == 200
    assert len(client.get("/api/admin/users").json()) == 3


def test_fixed_forms_need_their_tokens(fixed):
    assert browser_login(fixed, password=PASSWORDS["user"]).status_code == 303
    assert fixed.post("/login", data={"username": "bob", "password": PASSWORDS["user2"]}).status_code == 403
    page = fixed.get("/profile").text
    token = form_token(page)
    assert token
    r = fixed.post("/profile", data={"email": "new@x.example", "display_name": "", "csrf_token": token})
    assert r.headers["location"] == "/profile?saved=1"
    me = fixed.get("/api/me").json()
    assert me["email"] == "new@x.example" and me["display_name"] == "Alice Moreno"
    assert 'data-testid="profile-saved"' in fixed.get("/profile?saved=1").text
    r = fixed.post("/claims/1/notes", data={"body": "  <b>bold</b>  ", "csrf_token": token})
    assert r.headers["location"] == "/claims/1#notes"
    assert "&lt;b&gt;bold&lt;/b&gt;" in fixed.get("/claims/1").text
    fixed.post("/claims/1/notes", data={"body": "   ", "csrf_token": token})
    assert len(fixed.get("/api/claims/1/notes").json()) == 2
    assert fixed.post("/logout", data={"csrf_token": token}).headers["location"] == "/login"
    assert fixed.get("/api/me").status_code == 401


def test_fixed_login_needs_the_login_cookie(fixed):
    page = fixed.get("/login")
    token = form_token(page.text)
    fixed.cookies.clear()
    r = fixed.post("/login", data={"username": "alice", "password": PASSWORDS["user"], "csrf_token": token})
    assert r.status_code == 403 and 'data-testid="error-message"' in r.text


def test_failed_fixed_login_reissues_the_form_token(fixed):
    r = browser_login(fixed, password="wrong")
    assert r.status_code == 401 and form_token(r.text) and "dast_login_csrf=" in r.headers["set-cookie"]


@pytest.mark.parametrize("target", ["//evil.example", "https://evil.example", "/\\evil.example", "http:/x"])
def test_fixed_redirects_stay_on_site(fixed, target):
    assert browser_login(fixed, next_=target).headers["location"] == "/claims"


def test_fixed_relative_next_is_kept(fixed):
    sign_in(fixed, "user")
    assert fixed.get("/login", params={"next": "/claims/2?x=1"}).headers["location"] == "/claims/2?x=1"
    assert fixed.get("/login").headers["location"] == "/claims"


def test_fixed_sends_every_security_header(fixed):
    for path in ("/login", "/static/style.css", "/health", "/nope"):
        headers = fixed.get(path).headers
        for name, value in SECURITY_HEADERS.items():
            assert headers[name] == value, (path, name)
    sign_in(fixed, "user")
    assert "samesite=lax" in fixed.post("/api/login", json={"username": "bob", "password": PASSWORDS["user2"]}
                                        ).headers["set-cookie"].lower()


def test_vulnerable_sends_none_of_them(vulnerable):
    headers = vulnerable.get("/login").headers
    assert not set(h.lower() for h in SECURITY_HEADERS) & set(headers.keys())


def test_not_found_pages_and_api(vulnerable):
    assert vulnerable.get("/nope").status_code == 404
    assert vulnerable.get("/api/claims/1").json() == {"detail": "sign in first (POST /api/login)"}
    sign_in(vulnerable, "user")
    r = vulnerable.get("/claims/99")
    assert r.status_code == 404 and 'data-testid="error-message">no such claim<' in r.text
    assert vulnerable.get("/api/claims/99").status_code == 404
    for name in ("missing.txt", "../private/none.txt"):
        assert vulnerable.get("/documents/download", params={"file": name}).status_code == 404


def test_fixed_hides_other_peoples_records(fixed):
    sign_in(fixed, "user")
    assert fixed.get("/documents/download", params={"file": "../private/settlement-keys.txt"}).status_code == 404
    assert fixed.get("/api/claims/4/notes").status_code == 404
    assert fixed.post("/api/claims/4/notes", json={"body": "x"}).status_code == 404
    assert fixed.get("/admin").status_code == 403
    assert fixed.get("/claims", params={"q": "x' OR 1=1 --"}).text.count('data-testid="claim-row"') == 0


def test_sql_errors_are_shown_when_injectable(vulnerable):
    sign_in(vulnerable, "user")
    r = vulnerable.get("/claims", params={"q": "'"})
    assert r.status_code == 500 and "Search failed:" in r.text
    r = vulnerable.get("/api/claims", params={"q": "'"})
    assert r.status_code == 500 and r.json()["detail"].startswith("database error:")


def test_api(vulnerable):
    login = sign_in(vulnerable, "user2")
    vulnerable.cookies.clear()
    headers = {"Authorization": f"Bearer {login['token']}"}
    assert login["user"]["username"] == "bob" and login["user"]["csrf_token"]
    assert [c["number"] for c in vulnerable.get("/api/claims", headers=headers).json()] == ["CLM-2001", "CLM-2002"]
    assert [c["number"] for c in vulnerable.get("/api/claims", params={"q": "pipe"}, headers=headers).json()] == ["CLM-2002"]
    assert [d["filename"] for d in vulnerable.get("/api/documents", headers=headers).json()] == [
        "CLM-2001-fire-report.txt", "CLM-2002-invoice.txt"]
    note = vulnerable.post("/api/claims/4/notes", json={"body": "hello"}, headers=headers)
    assert note.status_code == 201 and note.json()["author"] == "Bob Okafor"
    assert vulnerable.post("/api/claims/4/notes", json={"body": ""}, headers=headers).status_code == 422
    assert vulnerable.post("/api/logout", headers=headers).status_code == 204
    assert vulnerable.get("/api/me", headers=headers).status_code == 401


def test_sandbox_control(make_client):
    client = make_client()
    assert client.get("/sandbox/status").status_code == 403
    assert client.get("/sandbox/status", headers={"X-Sandbox-Token": "wrong"}).status_code == 403
    token = {"X-Sandbox-Token": "sandbox-token"}
    status = client.get("/sandbox/status", headers=token).json()
    assert status["mode"] == "vulnerable" and status["open"] == list(VULNS)
    assert status["counts"] == {"users": 3, "claims": 5, "notes": 4, "documents": 4, "sessions": 0}
    sign_in(client, "user")
    client.post("/api/claims/1/notes", json={"body": "temporary"})
    assert client.post("/sandbox/reset", headers=token).json()["counts"]["notes"] == 4
    assert make_client(vulns=()).get("/sandbox/status", headers=token).json()["mode"] == "fixed"
    assert make_client(token="").get("/sandbox/status", headers={"X-Sandbox-Token": ""}).status_code == 403


def test_health(fixed):
    assert fixed.get("/health").json() == {"status": "ok", "version": "0.1.0"}


def test_data_survives_a_restart(make_client, tmp_path):
    client = make_client()
    sign_in(client, "user")
    client.post("/api/claims/1/notes", json={"body": "kept"})
    again = create_app(client.app.state.settings)
    assert again.state.store.counts()["notes"] == 5


def test_openapi_is_checked_in_and_current(capsys):
    assert export_openapi.main(["--check"]) == 0
    spec = export_openapi.render()
    for path in ("/api/login", "/api/claims", "/api/claims/{claim_id}", "/api/claims/{claim_id}/notes",
                 "/api/documents", "/api/admin/users", "/health", "/sandbox/reset"):
        assert f"  {path}:" in spec
    assert "/claims/{claim_id}:" not in spec.replace("/api/claims/{claim_id}:", "")


def test_openapi_export_writes_and_detects_drift(monkeypatch, tmp_path, capsys):
    out = tmp_path / "openapi.yaml"
    monkeypatch.setattr(export_openapi, "OUT", out)
    assert export_openapi.main(["--check"]) == 1
    assert export_openapi.main([]) == 0 and out.read_text(encoding="utf-8").startswith("# OpenAPI")
    assert export_openapi.main(["--check"]) == 0
