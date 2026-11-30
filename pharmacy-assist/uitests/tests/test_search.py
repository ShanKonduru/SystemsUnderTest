from __future__ import annotations

import pytest

from screens import PharmacyAssist, Services


@pytest.mark.catches("location_off_by_one")
def test_search_shows_where_the_medicine_is(signed_in: PharmacyAssist) -> None:
    assert signed_in.search("Amoxicillin") == "1 medicine found."
    assert signed_in.medicine() == "Amoxicillin 500 mg capsule"
    assert signed_in.location() == ["Cabinet A", "Section 1", "Drawer 1", "Bin 01"]
    assert signed_in.selected_bin().startswith("Cabinet A · Section 1 · Drawer 1 · Bin 01")
    assert signed_in.enabled_tiles() == []          # nothing opens before a dispense starts


@pytest.mark.catches("search_case_sensitive")
def test_search_ignores_case(signed_in: PharmacyAssist) -> None:
    assert signed_in.search("lisinopril") == "1 medicine found."
    assert signed_in.results() == ["Lisinopril 10 mg tablet"]


def test_search_lists_every_match(signed_in: PharmacyAssist) -> None:
    assert signed_in.search("capsule") == "2 medicines found."
    assert signed_in.results() == ["Amoxicillin 500 mg capsule", "Omeprazole 20 mg capsule"]
    signed_in.pick(1)
    assert signed_in.location() == ["Cabinet A", "Section 2", "Drawer 4", "Bin 06"]


def test_search_with_no_match(signed_in: PharmacyAssist) -> None:
    assert signed_in.search("zzz") == 'No medicine matches "zzz".'
    assert signed_in.results() == []


@pytest.mark.catches("barcode_leading_zero")
def test_scanned_barcode_finds_the_medicine(signed_in: PharmacyAssist, station: Services) -> None:
    station.scan("0312345000011")
    assert signed_in.search_message() == "Scanned 0312345000011: Amoxicillin 500 mg capsule"
    assert signed_in.location() == ["Cabinet A", "Section 1", "Drawer 1", "Bin 01"]


def test_unknown_barcode(signed_in: PharmacyAssist, station: Services) -> None:
    station.scan("0099999999999")
    assert signed_in.search_message() == "No medicine has the barcode 0099999999999."


def test_a_medicine_in_two_bins(signed_in: PharmacyAssist) -> None:
    signed_in.search("Ibuprofen")
    assert signed_in.selected_bin() == "Cabinet A · Section 1 · Drawer 2 · Bin 03  (120 on hand)"
    signed_in.choose("cboLocation", "Cabinet A · Section 3 · Drawer 3 · Bin 05  (60 on hand)")
    assert signed_in.location() == ["Cabinet A", "Section 3", "Drawer 3", "Bin 05"]
