"""Each planted defect does what defects.py says, and only when switched on. Plus settings, seed and entry point."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

from pharmacy_assist import __main__ as entry
from pharmacy_assist import defects, seed
from pharmacy_assist.config import ServerSettings, TwinSettings
from tests.conftest import Station

MakeStation = Callable[..., Station]


def test_parse_defects() -> None:
    assert defects.parse(None) == frozenset()
    assert defects.parse(" no_lockout, ,stock_not_decremented") == {"no_lockout", "stock_not_decremented"}
    with pytest.raises(ValueError, match="unknown PHARMACY_DEFECTS"):
        defects.parse("no_lockout,typo")


def test_location_off_by_one(make_station: MakeStation) -> None:
    s = make_station("location_off_by_one")
    auth = s.sign_in()
    m = s.api.get("/api/medicines/M01", headers=auth).json()
    assert m["locations"][0]["label"] == "Cabinet A · Section 1 · Drawer 1 · Bin 02"
    d = s.start(auth, quantity=1).json()
    s.open_all(auth, d["id"])
    assert s.twin.get("/api/state").json()["open_bin"] == "A-1-1-02"
    r = s.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={})
    assert r.status_code == 409 and "A-1-1-02 holds 0" in r.json()["detail"]


def test_stock_not_decremented(make_station: MakeStation) -> None:
    s = make_station("stock_not_decremented")
    auth = s.sign_in()
    d = s.start(auth, quantity=2).json()
    s.open_all(auth, d["id"])
    assert s.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={}).json()["status"] == "completed"
    assert s.record_count(auth, "M01", "A-1-1-01") == 40 and s.twin_count("A-1-1-01") == 38


def test_barcode_leading_zero(make_station: MakeStation) -> None:
    s = make_station("barcode_leading_zero")
    auth = s.sign_in()
    assert s.api.get("/api/medicines?barcode=0312345000011", headers=auth).status_code == 404
    assert s.api.get("/api/medicines?barcode=3612345000042", headers=auth).status_code == 200


def test_search_case_sensitive(make_station: MakeStation) -> None:
    s = make_station("search_case_sensitive")
    auth = s.sign_in()
    assert s.api.get("/api/medicines?q=amox", headers=auth).json() == {"medicines": []}
    assert len(s.api.get("/api/medicines?q=Amox", headers=auth).json()["medicines"]) == 1


def test_witness_same_user(make_station: MakeStation) -> None:
    s = make_station("witness_same_user")
    auth = s.sign_in()
    d = s.start(auth, "M10", "B-1-1-01", "N-201", 1).json()
    r = s.api.post(f"/api/dispenses/{d['id']}/witness", headers=auth, json={"username": "apatel", "password": "harbor"})
    assert r.json()["witness"] == "apatel"


def test_no_lockout(make_station: MakeStation) -> None:
    s = make_station("no_lockout")
    for _ in range(5):
        assert s.api.post("/api/sessions", json={"username": "mchen", "password": "x"}).status_code == 401
    assert s.api.post("/api/sessions", json={"username": "mchen", "password": "harbor"}).status_code == 200


def test_disabled_badge_accepted(make_station: MakeStation) -> None:
    s = make_station("disabled_badge_accepted")
    assert s.read("rfid", uid="04CAFE01")["username"] == "tbrooks"
    assert s.read("fingerprint", template="FP-1004")["type"] == "identify_failed"


def test_step_order_unenforced(make_station: MakeStation) -> None:
    s = make_station("step_order_unenforced")
    auth = s.sign_in()
    d = s.start(auth).json()
    assert d["allowed_steps"] == ["cabinet", "section", "drawer", "bin"]
    r = s.api.post(f"/api/dispenses/{d['id']}/steps/bin", headers=auth)
    assert r.status_code == 409 and r.json()["detail"].startswith("The cabinet refused")


def test_settings_from_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PHARMACY_TODAY", "2027-01-02")
    monkeypatch.setenv("PHARMACY_DATA", str(tmp_path))
    monkeypatch.setenv("PHARMACY_TWIN_URL", "http://twin:8610/")
    monkeypatch.setenv("PHARMACY_DEFECTS", "no_lockout")
    monkeypatch.setenv("TWIN_DATA", str(tmp_path / "t"))
    s = ServerSettings()
    assert (s.today, s.twin_url, s.defects, s.db_path) == (date(2027, 1, 2), "http://twin:8610", {"no_lockout"},
                                                           tmp_path / "pharmacy.db")
    assert TwinSettings().state_path == tmp_path / "t" / "twin.json"


def test_seed_is_consistent() -> None:
    bins = [b for m in seed.MEDICINES for b, _ in m.stock]
    assert len(bins) == len(set(bins)) and all(seed.Bin.parse(b).id == b for b in bins)
    assert len({m.barcode for m in seed.MEDICINES}) == len(seed.MEDICINES)
    for bad in ("A-1-1-1", "C-1-1-01", "A-4-1-01", "A-1-5-01", "A-1-1-07", ""):
        with pytest.raises(ValueError):
            seed.Bin.parse(bad)


def test_entry_point_runs_the_chosen_role(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(entry.uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    entry.main(["twin"])
    entry.main(["server", "--host", "0.0.0.0", "--port", "9000"])
    assert calls[0][0] == "pharmacy_assist.twin.app:create_app" and calls[0][1]["port"] == 8610
    assert calls[1][1]["host"] == "0.0.0.0" and calls[1][1]["port"] == 9000 and calls[1][1]["factory"] is True
