import pytest

from screens import FleetDesk, VehicleData, until


def test_an_agent_signs_in_and_sees_the_first_fleet(desk: FleetDesk) -> None:
    desk.signed_in("agent")
    assert desk.text("sbFleet") == "F-100 Okafor Logistics (HMF-7100)"
    assert desk.text("sbRelease") == "Release v1"
    assert desk.count() == "40 of 40 vehicles"
    assert "sign_in" in desk.activity_kinds()


def test_a_wrong_password_is_refused(desk: FleetDesk) -> None:
    dialog = desk.sign_in("agent", "wrong")
    assert until(lambda: dialog.text("txtSignInError"), "an error") == "Invalid user name or password."


@pytest.mark.catches("no_lockout")
def test_three_wrong_passwords_lock_sign_in(desk: FleetDesk) -> None:
    for i in range(3):
        dialog = desk.sign_in("agent", f"wrong{i}")
        until(lambda n=i + 1: desk.activity_kinds().count("sign_in_failed") == n, f"attempt {i + 1}")
    assert until(lambda: dialog.text("txtSignInError"), "an error") == "Too many attempts. Restart Fleet Desk."
    assert not dialog.enabled("btnSignIn")


def test_adding_a_vehicle(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.select_fleet("F-200")
    assert desk.count() == "9 of 9 vehicles"
    dialog = desk.open_add().fill(VehicleData())
    dialog.save()
    until(dialog.closed, "the dialog to close")
    until(lambda: desk.text("sbText") == "Added 200-010.", "the status")
    assert desk.count() == "10 of 10 vehicles"
    saved = desk.vehicle_record("F-200", "200-010")
    assert saved is not None
    assert (saved["vin"], saved["year"], saved["class"], saved["value"], saved["premium"]) == (
        "1FUJGLDR5CLBP8834", 2024, "Light", 42000, 1620)
    assert desk.activity_kinds()[-1] == "vehicle_added"


@pytest.mark.catches("vin_allows_q")
def test_a_vin_with_q_is_refused(signed_in: FleetDesk) -> None:
    dialog = signed_in.open_add().fill(VehicleData(unit="100-041", vin="1FUJGLDR5CLBP883Q"))
    dialog.save()
    assert dialog.error() == "The VIN must be 17 letters and digits, without I, O or Q."
    assert not dialog.closed()


@pytest.mark.catches("hazmat_not_saved")
def test_a_heavy_vehicle_keeps_its_hazmat_flag(signed_in: FleetDesk) -> None:
    desk = signed_in
    dialog = desk.open_add().fill(VehicleData(unit="100-041", vclass="Heavy", make="Volvo", model="VNL 760",
                                              value="120000"))
    dialog.check("chkHazmat")
    dialog.save()
    until(dialog.closed, "the dialog to close")
    saved = desk.vehicle_record("F-100", "100-041")
    assert saved is not None
    assert (saved["hazmat"], saved["premium"]) == (True, 5570)


def test_hazmat_is_for_heavy_vehicles_only(signed_in: FleetDesk) -> None:
    dialog = signed_in.open_add()
    dialog.choose("cboClass", "Medium")
    until(lambda: not dialog.enabled("chkHazmat"), "hazmat disabled")
    dialog.choose("cboClass", "Heavy")
    until(lambda: dialog.enabled("chkHazmat"), "hazmat enabled")


def test_editing_a_vehicle(signed_in: FleetDesk) -> None:
    desk = signed_in
    dialog = desk.open_edit("100-001")
    assert dialog.value("txtUnit") == "100-001"
    dialog.set_text("txtModel", "VNL 860 Sleeper")
    dialog.save()
    until(dialog.closed, "the dialog to close")
    saved = desk.vehicle_record("F-100", "100-001")
    assert saved is not None and saved["model"] == "VNL 860 Sleeper"
    assert desk.find_row("100-001").children()[4].window_text() == "VNL 860 Sleeper"
    assert desk.activity_kinds()[-1] == "vehicle_updated"


@pytest.mark.catches("phantom_remove")
def test_removing_a_vehicle(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.select_fleet("F-200")
    desk.find_row("200-001").select()
    desk.click("btnRemove")
    desk.answer("Remove vehicle", "Yes")
    until(lambda: desk.text("sbText") == "Removed 200-001.", "the status")
    assert all(r[0] != "200-001" for r in desk.rows())
    assert desk.vehicle_record("F-200", "200-001") is None
    assert desk.count() == "8 of 8 vehicles"


def test_search_reaches_rows_the_grid_has_not_created(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.select_fleet("F-300")
    assert desk.count() == "260 of 260 vehicles"
    assert len(desk.rows()) < 260                    # virtualized: only the rows on screen exist
    desk.search("300-250")
    until(lambda: desk.count() == "1 of 260 vehicles", "the search")
    assert desk.rows()[0][0] == "300-250"
