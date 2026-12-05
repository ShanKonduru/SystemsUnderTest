import pytest

from screens import Workbench, eventually, until

SMALL = [("Parts", "Bumper", 1, "1200.00"), ("Labour", "Body shop", 6, "85.00")]
LARGE = [("Other", "Frame repair", 1, "6000.00")]


@pytest.mark.catches("phantom_approve", "slow_screen")
def test_approving_a_clear_claim_within_authority_pays_it(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2001")
    claim.save_estimate(SMALL)
    claim.run_screen("Clear")
    claim.press("btn-approve")
    until(lambda: claim.status() == "Approved", "the claim approved")
    assert claim.text("decision-message") == "Approved: payment PAY-2001."
    saved = wb.claim_record("CLM-2001")
    assert (saved["status"], saved["decision"]["payment_ref"], saved["payable"]) == ("Approved", "PAY-2001", 970)


@pytest.mark.catches("authority_ignored")
def test_over_the_adjusters_authority_the_claim_can_only_be_referred(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2001")
    claim.save_estimate(LARGE)
    claim.run_screen("Clear")
    assert not claim.enabled("btn-approve")
    assert claim.text("decision-message") == "Over your authority of 5,000.00: refer to a supervisor."
    claim.press("btn-refer")
    until(lambda: claim.status() == "Referred", "the claim referred")
    saved = wb.claim_record("CLM-2001")
    assert (saved["status"], saved["assigned_to"]) == ("Referred", "spatel")


def test_a_flagged_claim_cant_be_approved_by_an_adjuster(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2003")
    claim.save_estimate([("Parts", "Stereo", 1, "800")])
    claim.run_screen("Flagged")
    assert claim.items("screen-reasons") == ["Loss within 30 days of the policy start"]
    assert not claim.enabled("btn-approve")
    assert claim.enabled("btn-refer")
    assert wb.claim_record("CLM-2003")["screen"]["result"] == "Flagged"


def test_denying_for_other_needs_a_note(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2002")
    claim.deny("Other")
    until(lambda: claim.text("deny-error"), "an error")
    assert claim.text("deny-error") == "Explain the reason in the note."
    claim.set_text("deny-note", "Wear and tear, not a sudden escape of water.")
    claim.press("btn-confirm-deny")
    until(lambda: claim.status() == "Denied", "the claim denied")
    saved = wb.claim_record("CLM-2002")
    assert (saved["status"], saved["decision"]["reason"]) == ("Denied", "Other")


@pytest.mark.catches("inbox_stale")
def test_a_decision_shows_in_the_inbox_without_a_refresh(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2004")
    claim.deny("Policy lapsed")
    until(lambda: claim.status() == "Denied", "the claim denied")
    eventually(lambda: wb.row_cells("CLM-2004")[5], "Denied", "the inbox row's status", timeout=5)
