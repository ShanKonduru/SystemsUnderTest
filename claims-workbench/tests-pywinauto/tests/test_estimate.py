import pytest

from screens import Workbench, until

CLM_2001 = [
    ("Parts", "Bumper and tailgate", 1, "1200.00"),
    ("Labour", "Body shop", 6, "85.00"),
    ("Rental", "Hire car", 5, "40.00"),
]


@pytest.mark.catches("deductible_twice")
def test_the_saved_payable_is_the_payable_on_screen(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2001")
    claim.tab("tab-estimate")
    for n, line in enumerate(CLM_2001, 1):
        claim.add_line(*line)
        until(lambda n=n: claim.line_count() == n, f"line {n}")
    until(lambda: claim.text("est-payable") == "1,170.00", "the payable")
    shown = {k: claim.text("est-" + k) for k in ("gross", "depreciation", "net", "deductible", "payable")}
    assert shown == {"gross": "1,910.00", "depreciation": "240.00", "net": "1,670.00", "deductible": "500.00",
                     "payable": "1,170.00"}
    claim.press("btn-save-estimate")
    until(lambda: claim.text("estimate-message") == "Estimate saved.", "the estimate saved")
    saved = wb.claim_record("CLM-2001")
    assert (saved["status"], saved["payable"], len(saved["lines"])) == ("In review", 1170, 3)


@pytest.mark.catches("rental_cap_off_by_one")
def test_a_30_day_rental_at_40_a_day_is_covered_31_days_is_not(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2001")
    claim.tab("tab-estimate")
    claim.add_line("Rental", "Hire car", 31, "40.00")
    until(lambda: claim.text("line-error"), "an error")
    assert claim.text("line-error") == "Rental is covered for at most 30 days."
    claim.set_text("line-qty", "30")
    claim.press("btn-add-line")
    until(lambda: claim.line_count() == 1 or claim.text("line-error") != "Rental is covered for at most 30 days.",
          "the line accepted or refused")
    assert claim.text("line-error") == ""
    until(lambda: claim.text("est-gross") == "1,200.00", "the gross")


def test_a_line_is_validated_before_it_is_added(wb: Workbench) -> None:
    claim = wb.signed_in("jlee").open_claim("CLM-2002")
    claim.tab("tab-estimate")
    claim.add_line("Parts", "Flooring", 0, "10")
    until(lambda: claim.text("line-error"), "an error")
    assert claim.text("line-error") == "The quantity must be a whole number from 1 to 999."
    claim.set_text("line-qty", "2")
    claim.set_text("line-unit", "10.005")
    claim.press("btn-add-line")
    until(lambda: claim.text("line-error").startswith("The unit cost"), "the unit cost error")
    assert claim.line_count() == 0
