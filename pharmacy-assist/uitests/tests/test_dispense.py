"""Guided dispensing. Outcomes are checked against both records: the server's and the twin's (what is in the bin)."""

from __future__ import annotations

import pytest

from screens import PharmacyAssist, Services, until


@pytest.mark.catches("stock_not_decremented")
def test_guided_dispense_to_a_patient(signed_in: PharmacyAssist, station: Services) -> None:
    signed_in.search("Amoxicillin")
    assert signed_in.start_dispense(2) == (
        "Dispense D-0001 started: 2 x Amoxicillin 500 mg capsule to Ruth Alvarez (P-10021).")
    assert signed_in.step_text() == "Tap Cabinet A to unlock it."
    signed_in.open_step("cabinet")
    assert station.door("A") == "unlocked"
    for step in ("section", "drawer", "bin"):
        signed_in.open_step(step)
    assert signed_in.step_text() == "Take 2 from the bin, then confirm."
    assert station.twin_state()["open_bin"] == "A-1-1-01"
    assert signed_in.confirm() == "Dispensed 2 x Amoxicillin 500 mg capsule to Ruth Alvarez (P-10021) (D-0001)."
    assert station.door("A") == "locked"
    assert station.in_bin("A-1-1-01") == 38
    assert station.on_record("A-1-1-01") == 38
    assert signed_in.selected_bin().endswith("(38 on hand)")


@pytest.mark.catches("step_order_unenforced")
def test_tiles_open_one_at_a_time(signed_in: PharmacyAssist) -> None:
    signed_in.search("Atorvastatin")
    signed_in.start_dispense(1, nurse=True)
    seen = []
    for step in ("cabinet", "section", "drawer", "bin"):
        seen.append(signed_in.enabled_tiles())
        signed_in.open_step(step)
    assert seen == [["cabinet"], ["section"], ["drawer"], ["bin"]]


def test_cancel_locks_the_cabinet(signed_in: PharmacyAssist, station: Services) -> None:
    signed_in.search("Metformin")
    signed_in.start_dispense(1)
    signed_in.open_step("cabinet")
    signed_in.open_step("section")
    assert signed_in.cancel() == "Dispense D-0001 cancelled. The cabinet is locked."
    assert station.door("A") == "locked"
    assert station.in_bin("A-2-1-05") == 80 == station.on_record("A-2-1-05")
    assert signed_in.enabled_tiles() == []


def test_an_empty_bin_cannot_be_dispensed(signed_in: PharmacyAssist) -> None:
    signed_in.search("Insulin")
    assert signed_in.step_text() == "This bin is empty. Choose another bin."
    assert signed_in.start_dispense(1) == "Insulin glargine 100 units/mL pen is out of stock in bin A-3-4-01."


@pytest.mark.catches("witness_same_user")
def test_controlled_substance_needs_another_pharmacist(signed_in: PharmacyAssist, station: Services) -> None:
    station.scan("0312345000103")
    signed_in.search_message(lambda t: "Oxycodone" in t)
    signed_in.start_dispense(2, nurse=True)
    signed_in.witness_with_password("apatel")
    witness = signed_in.witness()
    assert witness.wait_text("lblWitnessMessage", bool, "the refusal") == "The witness must be a different pharmacist."
    station.finger("FP-1002")                        # Marcus Chen verifies at the reader
    until(lambda: not signed_in.witness_open(0), "the witness dialog to close")
    assert signed_in.dispense_message().startswith("Witnessed by mchen.")
    signed_in.open_all()
    assert signed_in.step_text() == "Take 2 from the bin, count what is left, enter it and confirm."
    assert signed_in.confirm(23) == "Dispensed 2 x Oxycodone 5 mg tablet to Sam Rivera (N-201) (D-0001)."
    assert station.in_bin("B-1-1-01") == 23 == station.on_record("B-1-1-01")


def test_a_wrong_blind_count_is_reported(signed_in: PharmacyAssist, station: Services) -> None:
    signed_in.search("Lorazepam")
    signed_in.start_dispense(1)
    signed_in.witness_with_password("mchen")
    until(lambda: not signed_in.witness_open(0), "the witness dialog to close")
    signed_in.open_all()
    message = signed_in.confirm(5)
    assert message.endswith("The count differs from the record and was reported.")
