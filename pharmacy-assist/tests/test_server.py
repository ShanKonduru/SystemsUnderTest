from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from pharmacy_assist import seed
from pharmacy_assist.config import ServerSettings
from pharmacy_assist.server.app import create_app
from pharmacy_assist.server.twin_client import TwinClient, TwinOffline, TwinRefused
from tests.conftest import TOKEN, Station


# ── sign-in ─────────────────────────────────────────────────────────────────
def test_password_sign_in_and_out(station: Station) -> None:
    api = station.api
    assert api.get("/healthz").json()["today"] == "2026-11-03"
    r = api.post("/api/sessions", json={"username": " APatel ", "password": "harbor"})
    assert r.status_code == 200 and r.json()["user"] == {"username": "apatel", "full_name": "Asha Patel",
                                                        "role": "Pharmacist"}
    auth = {"Authorization": f"Bearer {r.json()['token']}"}
    assert api.get("/api/me", headers=auth).json()["username"] == "apatel"
    assert api.delete("/api/sessions", headers=auth).json() == {"ok": True}
    assert api.get("/api/me", headers=auth).status_code == 401
    assert api.get("/api/me").json() == {"detail": "Sign in first."}


def test_password_errors_and_lockout(station: Station) -> None:
    api = station.api

    def attempt(username: str, password: str) -> tuple[int, str]:
        r = api.post("/api/sessions", json={"username": username, "password": password})
        return r.status_code, r.json().get("detail", "")

    assert attempt("", "") == (422, "Enter your user name and password.")
    assert attempt("nobody", "harbor") == (401, "Invalid user name or password.")
    assert attempt("tbrooks", "harbor") == (403, "This account is disabled. See your supervisor.")
    assert attempt("mchen", "wrong")[0] == 401
    assert attempt("mchen", "harbor")[0] == 200            # a success clears the count
    assert attempt("mchen", "wrong")[0] == 401
    assert attempt("mchen", "wrong")[0] == 401
    assert attempt("mchen", "wrong") == (423, "This account is locked after 3 failed sign-ins. See your supervisor.")
    assert attempt("mchen", "harbor")[0] == 423


def test_fingerprint_and_badge_identify_with_a_one_time_ticket(station: Station) -> None:
    event = station.read("fingerprint", template="FP-1002")
    assert event["type"] == "identified" and event["username"] == "mchen" and event["method"] == "fingerprint"
    r = station.api.post("/api/sessions", json={"ticket": event["ticket"]})
    assert r.json()["method"] == "fingerprint" and r.json()["user"]["full_name"] == "Marcus Chen"
    assert station.api.post("/api/sessions", json={"ticket": event["ticket"]}).status_code == 401
    badge = station.read("rfid", uid="04A1B2C3")
    assert badge["method"] == "badge" and badge["username"] == "apatel"


@pytest.mark.parametrize(("device", "body", "message"), [
    ("fingerprint", {"template": seed.UNKNOWN_FINGERPRINT}, "Fingerprint not recognised"),
    ("rfid", {"uid": seed.UNKNOWN_BADGE}, "Badge not recognised"),
    ("rfid", {"uid": "04CAFE01"}, "This account is disabled"),
    ("fingerprint", {"template": "FP-1004"}, "This account is disabled"),
])
def test_unknown_or_disabled_scans_are_refused(station: Station, device: str, body: dict[str, str],
                                               message: str) -> None:
    event = station.read(device, **body)
    assert event["type"] == "identify_failed" and event["message"].startswith(message)


def test_station_ignores_reads_before_first_contact_and_follows_a_twin_reset(tmp_path: Path) -> None:
    s = Station(tmp_path)
    s.twin.post("/api/devices/barcode", json={"code": "1"})
    s.twin.post("/api/devices/barcode", json={"code": "2"})
    assert [e["code"] for e in s.poll()] == ["1", "2"]
    s.twin.post("/sandbox/reset", headers={"X-Sandbox-Token": TOKEN})
    s.twin.post("/api/devices/barcode", json={"code": "3"})
    assert [e["code"] for e in s.poll()] == ["3"]


def test_station_reports_an_offline_twin(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    settings = ServerSettings(data_dir=tmp_path, today=date(2026, 11, 3), twin_url="http://twin", defects=frozenset())
    api = TestClient(create_app(settings, twin_http=httpx.Client(transport=httpx.MockTransport(refuse))))
    assert api.get("/api/station/events").json() == {"events": [], "last": 0, "twin": "offline"}
    token = api.post("/api/sessions", json={"username": "apatel", "password": "harbor"}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    d = api.post("/api/dispenses", headers=auth, json={"medicine_id": "M01", "bin": "A-1-1-01",
                                                       "recipient_id": "P-10021", "quantity": 1}).json()
    r = api.post(f"/api/dispenses/{d['id']}/steps/cabinet", headers=auth)
    assert r.status_code == 503 and "not responding" in r.json()["detail"]


def test_twin_client_errors() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("close"):
            return httpx.Response(500, text="boom")
        return httpx.Response(409, json={"detail": "Cabinet A is locked"})

    client = TwinClient("http://twin/", httpx.Client(transport=httpx.MockTransport(answer)))
    with pytest.raises(TwinRefused) as refused:
        client.section("A", 1)
    assert refused.value.status == 409 and refused.value.message == "Cabinet A is locked"
    with pytest.raises(TwinRefused) as broken:
        client.close()
    assert broken.value.message == "Internal Server Error"
    with pytest.raises(TwinOffline):
        TwinClient("http://127.0.0.1:1", timeout=0.2).close()


# ── medicines ───────────────────────────────────────────────────────────────
def test_search_by_name_and_barcode(station: Station) -> None:
    auth = station.sign_in()
    found = station.api.get("/api/medicines?q=ibu", headers=auth).json()["medicines"]
    assert [m["id"] for m in found] == ["M02"]
    assert [loc["label"] for loc in found[0]["locations"]] == [
        "Cabinet A · Section 1 · Drawer 2 · Bin 03", "Cabinet A · Section 3 · Drawer 3 · Bin 05"]
    assert found[0]["on_hand"] == 180
    assert [m["id"] for m in station.api.get("/api/medicines?q=TABLET", headers=auth).json()["medicines"]][:2] == [
        "M02", "M03"]
    assert station.api.get("/api/medicines?q=x", headers=auth).status_code == 422
    assert station.api.get("/api/medicines?q=zzz", headers=auth).json() == {"medicines": []}
    oxy = station.api.get("/api/medicines?barcode=0312345000103", headers=auth).json()["medicines"][0]
    assert (oxy["name"], oxy["schedule"], oxy["controlled"]) == ("Oxycodone", "CII", True)
    r = station.api.get(f"/api/medicines?barcode={seed.UNKNOWN_BARCODE}", headers=auth)
    assert r.status_code == 404 and r.json()["detail"] == f"No medicine has the barcode {seed.UNKNOWN_BARCODE}."
    assert station.api.get("/api/medicines/M99", headers=auth).status_code == 404
    recipients = station.api.get("/api/recipients", headers=auth).json()["recipients"]
    assert recipients[0]["display"] == "Ruth Alvarez (P-10021, Room 304)"


def test_scanned_barcode_reaches_the_station(station: Station) -> None:
    event = station.read("barcode", code="0312345000011")
    assert (event["seq"], event["type"], event["code"]) == (1, "barcode", "0312345000011")


# ── dispensing ──────────────────────────────────────────────────────────────
def test_guided_dispense_updates_record_and_cabinet(station: Station) -> None:
    auth = station.sign_in()
    d = station.start(auth, quantity=3).json()
    assert d["status"] == "open" and d["allowed_steps"] == ["cabinet"] and d["needs_witness"] is False
    assert d["location"]["label"] == "Cabinet A · Section 1 · Drawer 1 · Bin 01"
    r = station.api.post(f"/api/dispenses/{d['id']}/steps/bin", headers=auth)
    assert (r.status_code, r.json()["detail"]) == (409, "Open the cabinet first.")
    assert station.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={}).status_code == 409
    view = station.open_all(auth, d["id"])
    assert view["ready_to_confirm"] and view["steps_done"] == ["cabinet", "section", "drawer", "bin"]
    assert station.api.post(f"/api/dispenses/{d['id']}/steps/bin", headers=auth).status_code == 409
    done = station.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={}).json()
    assert done["status"] == "completed" and done["summary"] == "3 x Amoxicillin 500 mg capsule to Ruth Alvarez (P-10021)"
    assert station.record_count(auth, "M01", "A-1-1-01") == 37 == station.twin_count("A-1-1-01")
    assert station.twin.get("/api/state").json()["cabinets"][0]["door"] == "locked"
    history = station.api.get("/api/dispenses", headers=auth).json()["dispenses"]
    assert [h["id"] for h in history] == ["D-0001"]
    kinds = [a["kind"] for a in station.api.get("/api/activity", headers=auth).json()["activity"]]
    assert kinds[-1] == "dispense_completed" and kinds.count("cabinet_step") == 4
    r = station.api.post(f"/api/dispenses/{d['id']}/steps/cabinet", headers=auth)
    assert r.json()["detail"] == "Dispense D-0001 is completed."
    assert station.api.post(f"/api/dispenses/{d['id']}/cancel", headers=auth).status_code == 409


@pytest.mark.parametrize(("body", "status", "message"), [
    ({"medicine_id": "M99"}, 404, "No medicine M99."),
    ({"bin": "A-2-2-01"}, 422, "Amoxicillin 500 mg capsule is not stocked in bin A-2-2-01."),
    ({"recipient": "P-0"}, 422, "Choose a patient or a nurse."),
    ({"quantity": 0}, 422, "Quantity must be 1 to 10."),
    ({"quantity": 11}, 422, "Quantity must be 1 to 10."),
    ({"medicine_id": "M09", "bin_id": "A-3-4-01"}, 409, "Insulin glargine 100 units/mL pen is out of stock in bin A-3-4-01."),
    ({"medicine_id": "M08", "bin_id": "A-3-2-04", "quantity": 4}, 409, "Only 3 left in bin A-3-2-04."),
])
def test_start_is_validated(station: Station, body: dict[str, object], status: int, message: str) -> None:
    auth = station.sign_in()
    if "bin" in body:
        body["bin_id"] = body.pop("bin")
    r = station.start(auth, **body)  # type: ignore[arg-type]
    assert (r.status_code, r.json()["detail"]) == (status, message)


def test_bad_request_body_names_the_fields(station: Station) -> None:
    r = station.api.post("/api/dispenses", headers=station.sign_in(), json={"quantity": "lots"})
    assert r.status_code == 422 and r.json()["detail"].startswith("Check these fields: medicine_id")


def test_one_open_dispense_at_a_time_and_cancel_closes(station: Station) -> None:
    auth = station.sign_in()
    d = station.start(auth).json()
    assert station.start(auth).json()["detail"] == "Finish or cancel dispense D-0001 first."
    station.api.post(f"/api/dispenses/{d['id']}/steps/cabinet", headers=auth)
    assert station.twin.get("/api/state").json()["cabinets"][0]["door"] == "unlocked"
    cancelled = station.api.post(f"/api/dispenses/{d['id']}/cancel", headers=auth).json()
    assert cancelled["status"] == "cancelled" and cancelled["allowed_steps"] == []
    assert station.twin.get("/api/state").json()["cabinets"][0]["door"] == "locked"
    assert station.record_count(auth, "M01", "A-1-1-01") == 40
    assert station.start(auth).status_code == 200
    assert station.api.delete("/api/sessions", headers=auth).status_code == 200   # sign-out cancels it
    auth = station.sign_in()
    assert [h["status"] for h in station.api.get("/api/dispenses", headers=auth).json()["dispenses"]] == [
        "cancelled", "cancelled"]


def test_a_dispense_belongs_to_its_user(station: Station) -> None:
    d = station.start(station.sign_in("apatel")).json()
    r = station.api.post(f"/api/dispenses/{d['id']}/cancel", headers=station.sign_in("mchen"))
    assert r.status_code == 404
    assert station.api.post(f"/api/dispenses/{d['id']}/steps/lid", headers=station.sign_in()).status_code == 404


def test_controlled_needs_a_witness_and_a_blind_count(station: Station) -> None:
    auth = station.sign_in("apatel")
    d = station.start(auth, "M10", "B-1-1-01", "N-201", 2).json()
    assert d["status"] == "awaiting_witness" and d["allowed_steps"] == []
    path = f"/api/dispenses/{d['id']}"
    assert station.api.post(f"{path}/steps/cabinet", headers=auth).json()["detail"] == (
        "A witness must verify this dispense first.")

    def witness(**body: str) -> tuple[int, str]:
        r = station.api.post(f"{path}/witness", headers=auth, json=body)
        return r.status_code, r.json().get("detail", r.json().get("status"))

    assert witness(username="mchen", password="nope") == (401, "Witness user name or password is wrong.")
    assert witness(username="apatel", password="harbor") == (403, "The witness must be a different pharmacist.")
    assert witness(username="lgarcia", password="harbor") == (403, "A witness must be a pharmacist.")
    assert witness(username="tbrooks", password="harbor") == (403, "This account is disabled. See your supervisor.")
    assert witness(ticket="stale") == (401, "That scan has expired. Scan again.")
    ticket = station.read("fingerprint", template="FP-1002")["ticket"]
    assert witness(ticket=ticket) == (200, "open")
    assert witness(ticket=ticket) == (409, "This dispense needs no witness.")
    station.open_all(auth, d["id"])
    assert station.api.post(f"{path}/confirm", headers=auth, json={}).json()["detail"] == "Count what is left in the bin."
    assert station.api.post(f"{path}/confirm", headers=auth, json={"count": -1}).status_code == 422
    done = station.api.post(f"{path}/confirm", headers=auth, json={"count": 22}).json()
    assert done["witness"] == "mchen" and done["discrepancy"] is True and done["count_entered"] == 22
    assert station.record_count(auth, "M10", "B-1-1-01") == 23 == station.twin_count("B-1-1-01")
    kinds = [a["kind"] for a in station.api.get("/api/activity", headers=auth).json()["activity"]]
    assert kinds[-2:] == ["dispense_completed", "count_discrepancy"]


def test_controlled_count_that_matches_is_no_discrepancy(station: Station) -> None:
    auth = station.sign_in("mchen")
    d = station.start(auth, "M12", "B-2-1-03", "P-10022", 1).json()
    station.api.post(f"/api/dispenses/{d['id']}/witness", headers=auth, json={"username": "apatel", "password": "harbor"})
    station.open_all(auth, d["id"])
    done = station.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={"count": 19}).json()
    assert done["discrepancy"] is False


def test_technicians_cannot_dispense_schedule_ii(station: Station) -> None:
    r = station.start(station.sign_in("lgarcia"), "M10", "B-1-1-01")
    assert (r.status_code, r.json()["detail"]) == (403, "Schedule II medicines must be dispensed by a pharmacist.")
    assert station.start(station.sign_in("lgarcia")).status_code == 200


def test_cabinet_refusals_are_reported(station: Station) -> None:
    auth = station.sign_in()
    d = station.start(auth, quantity=1).json()
    station.open_all(auth, d["id"])
    station.twin.post("/api/cabinet/close")                       # someone shut it at the station
    r = station.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={})
    assert r.status_code == 409 and r.json()["detail"] == "The cabinet refused: Bin A-1-1-01 is not open"
    assert station.record_count(auth, "M01", "A-1-1-01") == 40
    other = station.sign_in("mchen")
    d2 = station.start(other, "M10", "B-1-1-01", "N-201", 1).json()
    station.api.post(f"/api/dispenses/{d2['id']}/witness", headers=other, json={"username": "apatel", "password": "harbor"})
    station.twin.post("/api/cabinet/unlock", json={"cabinet": "A"})
    r = station.api.post(f"/api/dispenses/{d2['id']}/steps/cabinet", headers=other)
    assert r.json()["detail"] == "The cabinet refused: Cabinet A is open: close it first"


def test_confirm_and_close_when_the_twin_drops(station: Station, monkeypatch: pytest.MonkeyPatch) -> None:
    auth = station.sign_in()
    d = station.start(auth, quantity=1).json()
    station.open_all(auth, d["id"])
    twin = station.api.app.state.service.twin

    def offline(*_: object) -> None:
        raise TwinOffline("gone")

    monkeypatch.setattr(twin, "take", offline)
    r = station.api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={})
    assert r.status_code == 503
    monkeypatch.setattr(twin, "close", offline)
    assert station.api.post(f"/api/dispenses/{d['id']}/cancel", headers=auth).json()["status"] == "cancelled"
    kinds = [a["kind"] for a in station.api.get("/api/activity", headers=auth).json()["activity"]]
    assert "twin_close_failed" in kinds


# ── test control ────────────────────────────────────────────────────────────
def test_sandbox(station: Station, tmp_path: Path) -> None:
    api = station.api
    assert api.get("/sandbox/status").status_code == 403
    headers = {"X-Sandbox-Token": TOKEN}
    auth = station.sign_in()
    d = station.start(auth, quantity=1).json()
    station.open_all(auth, d["id"])
    api.post(f"/api/dispenses/{d['id']}/confirm", headers=auth, json={})
    status = api.get("/sandbox/status", headers=headers).json()
    assert status["stock"]["A-1-1-01"] == 39 and status["dispenses"] == 1 and status["sessions"] == 1
    assert api.post("/sandbox/reset", headers=headers).json() == {"ok": True}
    assert api.get("/sandbox/status", headers=headers).json()["stock"]["A-1-1-01"] == 40
    closed = TestClient(create_app(ServerSettings(data_dir=tmp_path / "closed", sandbox_token="", defects=frozenset())))
    assert closed.post("/sandbox/reset", headers={"X-Sandbox-Token": ""}).status_code == 403
