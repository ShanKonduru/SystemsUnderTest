"""Serving the built Angular UI (section 9) from the API: --ui-dir / CLAIMSAPI_UI_DIR."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from conftest import NOW, FakeQueues, FakeServices
from fastapi.testclient import TestClient

from claimsapi.app import create_app
from claimsapi.settings import Settings
from claimsapi.store import Store


@pytest.fixture
def ui_dir(tmp_path: Path) -> Path:
    d = tmp_path / "browser"
    (d / "media").mkdir(parents=True)
    (d / "index.html").write_text("<app-root>index</app-root>", encoding="utf-8")
    (d / "main-ABC.js").write_text("console.log('ui')", encoding="utf-8")
    (d / "media" / "logo.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the UI folder", encoding="utf-8")
    return d


@pytest.fixture
def ui_client(settings: Settings, ui_dir: Path) -> TestClient:
    s = dataclasses.replace(settings, ui_dir=ui_dir)
    return TestClient(create_app(s, store=Store(s.db_path), queues=FakeQueues(), services=FakeServices(),
                                 clock=lambda: NOW))


def test_root_serves_index(ui_client):
    r = ui_client.get("/")
    assert r.status_code == 200
    assert "index" in r.text
    assert r.headers["content-type"].startswith("text/html")


def test_build_files_are_served(ui_client):
    assert ui_client.get("/main-ABC.js").text == "console.log('ui')"
    assert ui_client.get("/media/logo.svg").text == "<svg/>"


def test_deep_links_fall_back_to_index(ui_client):
    for path in ("/claims", "/claims/CLM-000123", "/queues"):
        r = ui_client.get(path)
        assert (r.status_code, r.text) == (200, "<app-root>index</app-root>"), path


def test_api_routes_still_win_and_unknown_api_paths_stay_404(ui_client):
    assert ui_client.get("/api/health").json()["status"] == "ok"
    assert ui_client.get("/docs").status_code == 200
    r = ui_client.get("/api/nope")
    assert r.status_code == 404
    assert r.headers["content-type"] == "application/json"


@pytest.mark.parametrize("path", ["/..%2Fsecret.txt", "/media/..%2F..%2Fsecret.txt"])
def test_no_files_outside_the_ui_folder(ui_client, path):
    assert "outside" not in ui_client.get(path).text


def test_no_ui_by_default(client):
    assert client.get("/").status_code == 404


def test_missing_build_fails_at_start(settings, tmp_path):
    with pytest.raises(FileNotFoundError, match="ng build"):
        create_app(dataclasses.replace(settings, ui_dir=tmp_path / "missing"), store=Store(settings.db_path),
                   queues=FakeQueues(), services=FakeServices())
