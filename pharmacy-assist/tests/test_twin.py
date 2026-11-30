from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pharmacy_assist import seed
from pharmacy_assist.config import TwinSettings
from pharmacy_assist.twin.app import create_app
from pharmacy_assist.twin.state import Twin, TwinError

TOKEN = "test-sandbox-token"


@pytest.fixture
def twin(tmp_path: Path) -> TestClient:
    return TestClient(create_app(TwinSettings(data_dir=tmp_path, sandbox_token=TOKEN)))


def test_page_catalog_and_health(twin: TestClient) -> None:
    assert twin.get("/healthz").json()["cabinets"] == ["A", "B"]
    assert "Pharmacy station twin" in twin.get("/").text
    assert twin.get("/static/app.js").status_code == 200
    catalog = twin.get("/api/catalog").json()
    assert catalog["fingerprints"][0]["value"] == "FP-1001"
    assert catalog["badges"][-1]["value"] == seed.UNKNOWN_BADGE
    assert len(catalog["packages"]) == len(seed.MEDICINES) + 1


def test_state_is_seeded_closed_and_locked(twin: TestClient) -> None:
    state = twin.get("/api/state").json()
    assert [c["door"] for c in state["cabinets"]] == ["locked", "locked"]
    bins = [b for c in state["cabinets"] for s in c["sections"] for d in s["drawers"] for b in d["bins"]]
    assert len(bins) == 2 * seed.SECTIONS * seed.DRAWERS * seed.BINS
    amox = next(b for b in bins if b["id"] == "A-1-1-01")
    assert (amox["count"], amox["label"]) == (40, "Amoxicillin 500 mg capsule")


def test_readers_report_events(twin: TestClient) -> None:
    assert twin.post("/api/devices/fingerprint", json={"template": "FP-1001"}).json()["seq"] == 1
    assert twin.post("/api/devices/rfid", json={"uid": "04A1B2C3"}).json()["device"] == "rfid"
    assert twin.post("/api/devices/barcode", json={"code": " 0312345000011 "}).json()["value"] == "0312345000011"
    assert twin.post("/api/devices/barcode", json={"code": ""}).status_code == 422
    data = twin.get("/api/events?since=1").json()
    assert data["last"] == 3 and [e["device"] for e in data["events"]] == ["rfid", "barcode"]


def test_cabinet_enforces_the_physical_order(twin: TestClient) -> None:
    def post(path: str, **body: object) -> tuple[int, str]:
        r = twin.post(f"/api/cabinet/{path}", json=body)
        return r.status_code, r.json().get("detail", "")

    assert post("section", cabinet="A", section=1) == (409, "Cabinet A is locked")
    assert post("unlock", cabinet="Z")[0] == 404
    assert post("unlock", cabinet="A") == (200, "")
    assert post("unlock", cabinet="B") == (409, "Cabinet A is open: close it first")
    assert post("drawer", cabinet="A", section=1, drawer=1)[0] == 409
    assert post("section", cabinet="A", section=9)[0] == 404
    assert post("section", cabinet="A", section=1)[0] == 200
    assert post("bin", bin="A-1-1-01") == (409, "Drawer 1 of section 1 is not open")
    assert post("drawer", cabinet="A", section=1, drawer=1)[0] == 200
    assert post("take", bin="A-1-1-01", quantity=1) == (409, "Bin A-1-1-01 is not open")
    assert post("bin", bin="nonsense")[0] == 404
    assert post("bin", bin="A-1-1-01")[0] == 200
    assert post("take", bin="A-1-1-01", quantity=0)[0] == 422
    assert post("take", bin="A-1-1-01", quantity=41) == (409, "Bin A-1-1-01 holds 40: cannot take 41")
    assert twin.post("/api/cabinet/take", json={"bin": "A-1-1-01", "quantity": 3}).json() == {"left": 37}
    state = twin.get("/api/state").json()
    assert state["open_bin"] == "A-1-1-01" and state["log"][0]["kind"] == "take"
    assert post("close")[0] == 200
    assert twin.get("/api/state").json()["cabinets"][0]["door"] == "locked"


def test_state_survives_a_restart_and_reset_restocks(tmp_path: Path) -> None:
    twin = Twin(tmp_path / "twin.json")
    twin.unlock("A")
    twin.light_section("A", 1)
    twin.open_drawer_at("A", 1, 1)
    twin.open_bin_at("A-1-1-01")
    twin.take("A-1-1-01", 5)
    again = Twin(tmp_path / "twin.json")
    assert again.counts()["A-1-1-01"] == 35 and again.open_drawer == ("A", 1, 1) and again.lit_section == ("A", 1)
    again.reset()
    assert again.counts()["A-1-1-01"] == 40 and again.unlocked is None
    memory = Twin(None)
    memory.close()                       # no file: nothing to write
    with pytest.raises(TwinError):
        memory.read("thermometer", "x")


def test_sandbox_needs_the_token(twin: TestClient, tmp_path: Path) -> None:
    assert twin.get("/sandbox/status").status_code == 403
    headers = {"X-Sandbox-Token": TOKEN}
    twin.post("/api/devices/barcode", json={"code": "1"})
    assert twin.get("/sandbox/status", headers=headers).json()["last_event"] == 1
    assert twin.post("/sandbox/reset", headers=headers).json() == {"ok": True}
    assert twin.get("/sandbox/status", headers=headers).json()["last_event"] == 0
    closed = TestClient(create_app(TwinSettings(data_dir=tmp_path / "closed", sandbox_token="")))
    assert closed.post("/sandbox/reset", headers={"X-Sandbox-Token": ""}).status_code == 403
