import pytest
from fastapi.testclient import TestClient

from dast_lab import store
from dast_lab.app import create_app
from dast_lab.config import VULNS, Account, Settings

PASSWORDS = {"user": "alice-pass-1", "user2": "bob-pass-2", "admin": "admin-pass-3"}
ACCOUNTS = (
    Account("alice", PASSWORDS["user"], "user", "Alice Moreno", "alice@harbor-mutual.example"),
    Account("bob", PASSWORDS["user2"], "user", "Bob Okafor", "bob@harbor-mutual.example"),
    Account("admin", PASSWORDS["admin"], "admin", "Dana Whitfield", "admin@harbor-mutual.example"),
)
USERNAMES = {"user": "alice", "user2": "bob", "admin": "admin"}


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    monkeypatch.setattr(store, "PBKDF2_ITERATIONS", 10)


@pytest.fixture
def make_client(tmp_path):
    """A client for an app with the given vulnerabilities open (default: all), on its own data directory."""
    count = 0

    def make(vulns=VULNS, token="sandbox-token") -> TestClient:
        nonlocal count
        count += 1
        settings = Settings(data_dir=tmp_path / f"data{count}", vulns=frozenset(vulns), accounts=ACCOUNTS,
                            sandbox_token=token)
        return TestClient(create_app(settings), follow_redirects=False)

    return make


def sign_in(client: TestClient, who: str) -> dict:
    r = client.post("/api/login", json={"username": USERNAMES[who], "password": PASSWORDS[who]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def vulnerable(make_client):
    return make_client()


@pytest.fixture
def fixed(make_client):
    return make_client(vulns=())
