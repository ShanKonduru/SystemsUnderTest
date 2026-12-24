# Harbor Mutual DAST lab

A deliberately vulnerable claims portal (server-rendered pages and a JSON API, FastAPI + SQLite) for DAST agents
(iHarmony's DAST Agent with OWASP ZAP). Every seeded vulnerability has a switch, a ground-truth entry with a proof
request, and a fixed variant where it is closed. **The vulnerabilities are real: keep the port on 127.0.0.1.** All
people, claims, documents and keys are fictitious.

```bat
docker compose -f dast-lab\docker-compose.yml up -d --build
:: http://127.0.0.1:8200   (set DAST_USER_PASSWORD, DAST_USER2_PASSWORD, DAST_ADMIN_PASSWORD in the root .env first)
docker compose -f dast-lab\docker-compose.yml -f dast-lab\docker-compose.fixed.yml up -d --build   :: fixed variant
docker compose -f dast-lab\docker-compose.yml down -v                                              :: back to the seed
```

The fixed variant is its own compose project (`harbor-dast-lab-fixed`), so both can run at once: start the fixed one
with `DAST_PORT=8201`. Without Docker: `python -m dast_lab` (port 8200, data in `.\data`).

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `DAST_USER_USERNAME` / `DAST_USER_PASSWORD` | `alice` / — | Ordinary user (owns claims 1-3, CLM-1001..1003) |
| `DAST_USER2_USERNAME` / `DAST_USER2_PASSWORD` | `bob` / — | Second ordinary user (owns claims 4-5, CLM-2001..2002), for access-control checks |
| `DAST_ADMIN_USERNAME` / `DAST_ADMIN_PASSWORD` | `admin` / — | Administrator |
| `DAST_FIXED` | `0` | `1` closes every seeded vulnerability |
| `DAST_VULNS` | `all` | Which are open: `all`, `none` or a comma-separated list of the names below (unknown names are an error) |
| `DAST_SANDBOX_TOKEN` | empty | Token for `/sandbox/status` and `/sandbox/reset` (header `X-Sandbox-Token`); empty refuses both |
| `DAST_PORT` | `8200` | Host port (compose) |
| `DAST_DATA` | `data` | Database and files (`/app/data` in the container) |

An account without a password can't sign in. Seed data is created on first start; `POST /sandbox/reset` or
`down -v` restores it. Passwords are read only at seeding time, so after changing one, reset.

## Seeded vulnerabilities

Ground truth: [`expected_findings.yaml`](expected_findings.yaml) (`schema_version: 1`): endpoint, method, parameter,
type, CWE, OWASP Top 10 2021 category (and API Top 10 2023 for API endpoints), severity, expected ZAP alert ids,
and a proof request. `tests/test_findings.py` runs every proof four ways: everything open, only its switch open,
only its switch closed, fixed variant.

| `DAST_VULNS` name | Where |
|---|---|
| `sqli` | `GET /claims?q=`, `GET /api/claims?q=` |
| `xss_reflected` | `GET /claims?q=` |
| `xss_stored` | `POST /claims/{id}/notes`, `POST /api/claims/{id}/notes`, rendered on `/claims/{id}` |
| `idor` | `GET /claims/{id}`, `GET /api/claims/{id}` (and its notes), `GET /documents/download?file=` for another user's document |
| `admin_access` | `GET /admin`, `GET /api/admin/users` as an ordinary user |
| `csrf` | `POST /profile`, `POST /claims/{id}/notes`, `POST /login`, `POST /logout` accept requests without a token |
| `headers` | no CSP, X-Frame-Options, X-Content-Type-Options, Permissions-Policy, COOP/COEP/CORP, Cache-Control |
| `open_redirect` | `GET /login?next=` (and the form field `next`) |
| `path_traversal` | `GET /documents/download?file=../private/settlement-keys.txt` |
| `cookie_flags` | `dast_session` without `SameSite` |

The fixed variant sends the security headers on every response, checks owners and roles, escapes notes and search
text, binds SQL parameters, keeps redirects on the site, puts a synchronizer token in every form (the login form
uses a pre-session cookie) and sets `SameSite=Lax`.

## API

The OpenAPI document is served at `/openapi.json` and checked in as [`openapi.yaml`](openapi.yaml)
(`python tools\export_openapi.py` regenerates it; a test fails when it drifts). Sign in with
`POST /api/login {"username", "password"}`; the response has a `token` (send `Authorization: Bearer <token>`) and
also sets the `dast_session` cookie. `GET /api/me` returns the session's `csrf_token` for the HTML forms. There is
no Swagger UI page. `GET /health` answers without signing in.

## Page selectors

Every page element a page object needs has a `data-testid`:

| Page | `data-testid`s |
|---|---|
| all (signed in) | `header`, `brand`, `nav`, `nav-claims`, `nav-documents`, `nav-profile`, `nav-admin` (admins only), `nav-user`, `logout-form`, `logout-submit`, `main` |
| `/login` | `login-page`, `login-form`, `login-username`, `login-password`, `login-submit`, `login-next`, `login-error` |
| `/claims` | `claims-page`, `claims-search-form`, `claims-search-input`, `claims-search-submit`, `claims-search-summary`, `claims-table`, `claim-row` (`data-claim-id`), `claim-link`, `claim-row-status`, `claims-empty` |
| `/claims/{id}` | `claim-page`, `claim-number`, `claim-holder`, `claim-status`, `claim-amount`, `claim-opened`, `claim-description`, `claim-documents`, `document-link`, `claim-documents-empty`, `notes-list`, `note-item`, `note-body`, `note-form`, `note-input`, `note-submit` |
| `/documents` | `documents-page`, `documents-table`, `document-row` (`data-document-id`), `document-download`, `documents-empty` |
| `/profile` | `profile-page`, `profile-form`, `profile-display-name`, `profile-email`, `profile-submit`, `profile-saved`, `profile-username` |
| `/admin` | `admin-page`, `admin-users-table`, `admin-user-row` |
| errors | `error-page`, `error-message`, `error-home` |

Sign-in flow: `/login` → fill `login-username` and `login-password` → `login-submit` → 303 to `next` (default
`/claims`). Pages you open signed out redirect to `/login?next=<page>`.

## Tests

```bat
cd dast-lab
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest pytest-cov httpx pyyaml ruff
.venv\Scripts\python -m ruff check dast_lab tests tools
.venv\Scripts\python -m pytest -q --cov
```

Adding a vulnerability: a name in `config.VULNS`, a branch on `settings.open(<name>)` that does the safe thing when
closed, and an entry with a proof in `expected_findings.yaml`.
