from __future__ import annotations

import json
import time

import pytest
from conftest import git_spec
from fastapi.testclient import TestClient
from harbor_agents.lock import SingleWriterError, single_writer

from repo_tracker.__main__ import main
from repo_tracker.db.migrate import head
from repo_tracker.service import create_app

AUTH = {"Authorization": "Bearer tracktok"}


@pytest.fixture
def tracked(settings, upstream):
    upstream.commit("One")
    upstream.git("checkout", "--quiet", "-b", "dev")
    upstream.commit("Dev")
    upstream.git("checkout", "--quiet", "main")
    upstream.publish()
    settings.repos = [git_spec(upstream)]
    return settings


def test_service_sync_and_read_the_log(tracked):
    dialect = "postgresql" if tracked.database_url else "sqlite"
    with TestClient(create_app(tracked)) as client:
        assert client.get("/healthz").json() == {"status": "ok", "version": "0.1.0", "repos": 1, "last_seq": 0,
                                                 "syncing": False, "vectors": "hash-64",
                                                 "database": {"dialect": dialect, "revision": head()}}
        assert client.get("/repos/git:widgets").json()["last_sync_at"] is None

        assert client.post("/sync").status_code == 401
        assert client.post("/sync", headers={"X-Tracker-Token": "wrong"}).status_code == 401
        assert client.post("/sync?repo=git:other", headers=AUTH).status_code == 404
        reports = client.post("/sync?repo=git:widgets", headers=AUTH).json()["reports"]
        assert reports == [{"repo": "git:widgets", "new_events": 5, "ok": True, "errors": [],
                            "graph": {"events": 5, "revisions": 1},
                            "vectors": {"documents": 2, "embedded": 2, "deleted": 0}}]
        assert client.post("/sync", headers={"X-Tracker-Token": "tracktok"}).json()["reports"][0]["new_events"] == 0

        page = client.get("/events", params={"limit": 2}).json()
        assert [e["seq"] for e in page["events"]] == [1, 2] and page["last_seq"] == 2
        rest = client.get("/events", params={"after": page["last_seq"]}).json()
        assert [e["seq"] for e in rest["events"]] == [3, 4, 5]
        assert client.get("/events", params={"after": 5}).json() == {"events": [], "last_seq": 5}
        branches = client.get("/events", params={"kind": "branch.*", "repo": "git:widgets"}).json()["events"]
        assert [e["payload"]["branch"] for e in branches] == ["main", "dev"]
        assert client.get("/events", params={"limit": 0}).status_code == 422

        repos = client.get("/repos").json()["repos"]
        assert repos[0]["key"] == "git:widgets" and repos[0]["events"] == 5 and repos[0]["last_error"] is None
        assert client.get("/repos/git:nope").status_code == 404


def test_service_without_a_token_refuses_writes(tracked):
    tracked.token = ""
    with TestClient(create_app(tracked)) as client:
        assert client.post("/sync", headers=AUTH).status_code == 403


def test_service_polls_on_a_timer(tracked):
    tracked.poll_seconds = 30
    with TestClient(create_app(tracked)) as client:
        deadline = time.monotonic() + 30
        while client.get("/healthz").json()["last_seq"] < 5 and time.monotonic() < deadline:
            time.sleep(0.1)
        assert client.get("/healthz").json()["last_seq"] == 5


def test_service_refuses_a_second_writer(tracked):
    with single_writer(tracked.db_path), pytest.raises(SingleWriterError), TestClient(create_app(tracked)):
        pass


@pytest.fixture
def env(monkeypatch, tracked):
    monkeypatch.setenv("TRACKER_REPOS", f"git:{tracked.repos[0].location}")
    monkeypatch.setenv("TRACKER_DATA", str(tracked.data_dir))
    return tracked


def test_cli_sync_events_and_repos(env, capsys):
    assert main(["sync"]) == 0
    assert json.loads(capsys.readouterr().out)["new_events"] == 5
    assert main(["sync", "--repo", "git:nope"]) == 2
    assert "not tracked" in capsys.readouterr().err

    assert main(["events", "--kind", "commit.*", "--limit", "1"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["kind"] == "commit.added"
    assert main(["repos"]) == 0
    assert json.loads(capsys.readouterr().out)["key"] == "git:widgets"


def test_cli_sync_fails_on_errors(monkeypatch, settings, capsys, tmp_path):
    monkeypatch.setenv("TRACKER_REPOS", f"git:{tmp_path / 'missing.git'}")
    monkeypatch.setenv("TRACKER_DATA", str(settings.data_dir))
    assert main(["sync"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_the_ui_is_served(tracked):
    with TestClient(create_app(tracked)) as client:
        root = client.get("/", follow_redirects=False)
        assert root.status_code == 307 and root.headers["location"] == "/ui/"
        page = client.get("/ui/")
        assert page.status_code == 200 and '<script src="app.js">' in page.text
        assert "function callGraph" in client.get("/ui/app.js").text
        assert client.get("/ui/style.css").headers["content-type"].startswith("text/css")
        assert "/ui/" not in client.get("/openapi.json").json()["paths"]
