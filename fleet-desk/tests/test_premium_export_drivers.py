import csv

import pytest

from screens import RATING_TIMEOUT, FleetDesk, VehicleData, until


def add_vehicle(desk: FleetDesk, fleet: str, data: VehicleData) -> None:
    desk.select_fleet(fleet)
    desk.tab("tabVehicles")
    dialog = desk.open_add().fill(data)
    dialog.save()
    until(dialog.closed, "the dialog to close")


@pytest.mark.catches("stale_total")
def test_the_premium_summary_follows_the_vehicles(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.tab("tabPremium")
    assert desk.text("valVehicles") == "40"
    before = desk.text("valTotal")
    add_vehicle(desk, "F-100", VehicleData(unit="100-041"))
    desk.tab("tabPremium")
    assert desk.text("valVehicles") == "41"
    assert desk.text("valTotal") != before


@pytest.mark.catches("discount_tier_off_by_one")
def test_ten_vehicles_earn_the_fleet_discount(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.select_fleet("F-200")
    desk.tab("tabPremium")
    assert desk.text("valDiscount").startswith("0% ")
    add_vehicle(desk, "F-200", VehicleData())
    desk.tab("tabPremium")
    desk.press("btnRateNow")
    until(lambda: desk.text("sbText").startswith("Rated F-200"), "the rating", RATING_TIMEOUT)
    rating = desk.record()["ratings"][-1]
    assert (rating["vehicles"], rating["discount_rate"]) == (10, 0.05)
    assert desk.text("valDiscount").startswith("5% ")


@pytest.mark.catches("slow_rating")
def test_rating_a_fleet(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.tab("tabPremium")
    desk.press("btnRateNow")
    try:
        until(lambda: desk.text("sbText").startswith("Rated F-100"), "the rating", RATING_TIMEOUT)
    except TimeoutError:
        assert desk.text("sbText").startswith("Rated"), "rating took longer than it should"
    rating = desk.record()["ratings"][-1]
    assert rating["id"] == "R-100-001"
    total = desk.text("valTotal")
    assert desk.text("sbText") == f"Rated F-100: {total} (R-100-001)."
    assert f"{rating['total']:,.2f}" == total


@pytest.mark.catches("export_realized_only")
def test_export_writes_every_vehicle_of_a_large_fleet(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.select_fleet("F-300")
    file = desk.export / "f300.csv"
    desk.click("btnExport")
    desk.save_as(file)
    until(lambda: desk.text("sbText").startswith("Exported"), "the export")
    with file.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 261, f"{len(rows) - 1} vehicles exported of 260"
    assert desk.text("sbText") == f"Exported 260 vehicles to {file}."


@pytest.mark.catches("driver_items_unnamed")
def test_driver_items_are_named_after_the_driver(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.tab("tabDrivers")
    items = until(lambda: desk.find("lbDrivers").children(), "the driver list")
    names = [i.window_text() for i in items]
    assert names == [d["name"] for d in desk.fleet_record("F-100")["drivers"]]


def test_the_tree_counts_vehicles_by_class(signed_in: FleetDesk) -> None:
    tree = signed_in.tree_items()
    f200 = tree["F-200 · Bello Courier"]
    assert sum(int(c.split("(")[1].rstrip(")")) for c in f200) == 9
    assert all(c.split(" ")[0] in ("Light", "Medium", "Heavy", "Trailer") for c in f200)


def test_about_is_a_native_message_box(signed_in: FleetDesk) -> None:
    desk = signed_in
    desk.find("mnuHelp").click_input()
    # An open WPF menu lists its items twice in UI Automation (under the menu item and in the popup): take the first.
    about = desk.root.child_window(auto_id="mnuAbout", found_index=0)
    until(lambda: about.exists(timeout=0) and about.wrapper_object().is_visible(), "the Help menu")
    about.wrapper_object().click_input()
    box = desk.message_box("About Fleet Desk")
    texts = [t.window_text() for t in box.root.wrapper_object().descendants(control_type="Text")]
    assert any("UI release v1" in t for t in texts), texts
    desk.answer("About Fleet Desk", "OK")
