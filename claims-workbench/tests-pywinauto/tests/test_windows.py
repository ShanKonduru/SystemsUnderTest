import time

import pytest

from screens import Workbench, until


@pytest.mark.catches("duplicate_window")
def test_opening_a_claim_that_is_already_open_brings_its_window_back(wb: Workbench) -> None:
    wb.signed_in("jlee").open_claim("CLM-2005")
    wb.select_row("CLM-2005")
    wb.press("btn-open-claim")
    until(lambda: wb.activity_kinds().count("claim_opened") == 2, "the second open")
    time.sleep(1)                                   # give a second window, if any, time to appear
    assert len(wb.windows("CLM-2005")) == 1


@pytest.mark.catches("note_unlabeled")
def test_the_new_note_box_is_labelled_and_a_note_is_kept(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2005")
    claim.tab("tab-notes")
    assert claim.name("note-text") == "New note"
    claim.set_text("note-text", "Called the policyholder; roofer booked for Friday.")
    claim.press("btn-add-note")
    until(lambda: wb.claim_record("CLM-2005")["notes"][-1]["text"].startswith("Called"), "the note saved")
    assert "roofer booked for Friday" in claim.text("notes-list")


def test_a_document_is_attached_through_the_open_dialog(wb: Workbench) -> None:
    file = wb.export / "police-report.pdf"
    file.write_bytes(b"%PDF-1.4 police report")
    claim = wb.signed_in("jlee").open_claim("CLM-2003")
    claim.attach(file)
    until(lambda: wb.claim_record("CLM-2003")["documents"], "the document recorded")
    assert wb.claim_record("CLM-2003")["documents"][0] | {"at": None} == {
        "name": "police-report.pdf", "size": 22, "by": "jlee", "at": None}


def test_signing_out_closes_the_claim_windows(wb: Workbench) -> None:
    wb.signed_in("jlee").open_claim("CLM-2001")
    wb.press("btn-sign-out")
    wb.find("btn-sign-in")
    until(lambda: not wb.windows("CLM-2001"), "the claim window closed")
    assert wb.activity_kinds()[-1] == "sign_out"


def test_closing_with_an_unsaved_estimate_asks_first(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2001")
    claim.tab("tab-estimate")
    claim.add_line("Parts", "Bumper", 1, "100")
    until(lambda: claim.line_count() == 1, "the line added")
    claim.press("btn-close-claim")
    claim.press("btn-keep-editing")
    assert claim.line_count() == 1
    claim.press("btn-close-claim")
    claim.press("btn-confirm-discard")
    until(lambda: not wb.windows("CLM-2001"), "the claim window closed")
    assert wb.claim_record("CLM-2001")["lines"] == []
