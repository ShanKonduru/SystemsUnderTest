from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pharmacy_assist.config import ServerSettings, TwinSettings
from pharmacy_assist.server.app import create_app
from pharmacy_assist.twin.app import create_app as create_twin

TOKEN = "test-sandbox-token"


class Station:
    """A server wired to an in-process twin, with helpers that act like a person at the station."""

    def __init__(self, tmp_path: Path, defects: frozenset[str] = frozenset()) -> None:
        self.twin = TestClient(create_twin(TwinSettings(data_dir=tmp_path / "twin", sandbox_token=TOKEN)))
        settings = ServerSettings(data_dir=tmp_path / "server", today=date(2026, 11, 3), password="harbor",
                                  twin_url="http://testserver", sandbox_token=TOKEN, defects=defects)
        self.api = TestClient(create_app(settings, twin_http=self.twin))
        self.since = 0
        self.poll()                                  # first contact: the server takes the twin's cursor

    def poll(self) -> list[dict[str, Any]]:
        data = self.api.get(f"/api/station/events?since={self.since}").json()
        self.since = data["last"]
        return data["events"]

    def read(self, device: str, **body: str) -> dict[str, Any]:
        assert self.twin.post(f"/api/devices/{device}", json=body).status_code == 200
        events = self.poll()
        assert len(events) == 1, events
        return events[0]

    def sign_in(self, username: str = "apatel") -> dict[str, str]:
        r = self.api.post("/api/sessions", json={"username": username, "password": "harbor"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def start(self, auth: dict[str, str], medicine_id: str = "M01", bin_id: str = "A-1-1-01",
              recipient: str = "P-10021", quantity: int = 2) -> Any:
        return self.api.post("/api/dispenses", headers=auth, json={"medicine_id": medicine_id, "bin": bin_id,
                                                                   "recipient_id": recipient, "quantity": quantity})

    def open_all(self, auth: dict[str, str], dispense_id: str) -> dict[str, Any]:
        view: dict[str, Any] = {}
        for step in ("cabinet", "section", "drawer", "bin"):
            r = self.api.post(f"/api/dispenses/{dispense_id}/steps/{step}", headers=auth)
            assert r.status_code == 200, r.text
            view = r.json()
        return view

    def twin_count(self, bin_id: str) -> int:
        state = self.twin.get("/api/state").json()
        for cabinet in state["cabinets"]:
            for section in cabinet["sections"]:
                for drawer in section["drawers"]:
                    for b in drawer["bins"]:
                        if b["id"] == bin_id:
                            return int(b["count"])
        raise AssertionError(bin_id)

    def record_count(self, auth: dict[str, str], medicine_id: str, bin_id: str) -> int:
        m = self.api.get(f"/api/medicines/{medicine_id}", headers=auth).json()
        return next(loc["on_hand"] for loc in m["locations"] if loc["bin"] == bin_id)


@pytest.fixture
def station(tmp_path: Path) -> Station:
    return Station(tmp_path)


@pytest.fixture
def make_station(tmp_path: Path) -> Callable[..., Station]:
    def make(*defects: str) -> Station:
        return Station(tmp_path / "-".join(defects or ("clean",)), frozenset(defects))
    return make
