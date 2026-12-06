import pytest

from screens import CertificateDesk, Holder, until
from screens.dialogs import (
    ADDITIONAL_INSURED,
    ADDRESS,
    CITY,
    EFFECTIVE,
    EMAIL,
    HOLDER,
    MAIL_DELIVERY,
    OPERATIONS,
    STATE,
    WAIVER,
    ZIP,
)


@pytest.mark.catches("fee_waiver_ignored")
def test_the_saved_fee_is_the_fee_on_screen(signed_in: CertificateDesk) -> None:
    desk = signed_in
    dialog = desk.open_issue("HMB-3001").fill(Holder())
    dialog.check(ADDITIONAL_INSURED)
    dialog.check(WAIVER)
    assert dialog.fee() == "75.00"
    dialog.issue()
    until(dialog.closed, "the dialog to close")
    until(lambda: desk.status(0) == "Issued COI-3001-002.", "the status")
    saved = desk.certificate("COI-3001-002")
    assert (saved["fee"], saved["additional_insured"], saved["waiver"], saved["status"]) == (75, True, True, "Issued")
    assert (saved["holder"], saved["zip"], saved["delivery"]) == ("City of Springfield", "62701", "Email")


@pytest.mark.catches("zip_four_digits")
def test_a_four_digit_zip_code_is_refused(signed_in: CertificateDesk) -> None:
    dialog = signed_in.open_issue("HMB-3002").fill(Holder(zip="6270"))
    dialog.issue()
    assert dialog.error() == "The ZIP code must be 5 digits."
    assert not dialog.closed()


@pytest.mark.catches("date_end_exclusive")
def test_a_certificate_can_start_on_the_policys_expiry_date(signed_in: CertificateDesk) -> None:
    desk = signed_in
    dialog = desk.open_issue("HMB-3008").fill(Holder())
    dialog.set_date(EFFECTIVE, "2026-11-30")
    dialog.issue()
    until(lambda: dialog.closed() or dialog.text("1217").startswith("The certificate"), "the dialog to answer")
    assert dialog.closed(), dialog.text("1217")
    assert desk.certificate("COI-3008-001")["effective"] == "2026-11-30"


def test_a_certificate_cant_start_after_the_policy_expires(signed_in: CertificateDesk) -> None:
    dialog = signed_in.open_issue("HMB-3008").fill(Holder())
    dialog.set_date(EFFECTIVE, "2026-12-01")
    dialog.issue()
    assert dialog.error() == "The certificate can't start after the policy expires (2026-11-30)."


def test_additional_insured_isnt_offered_for_workers_comp(signed_in: CertificateDesk) -> None:
    dialog = signed_in.open_issue("HMB-3003")
    assert not dialog.enabled(ADDITIONAL_INSURED)
    assert dialog.enabled(WAIVER)


def test_mail_delivery_needs_no_email_and_costs_ten(signed_in: CertificateDesk) -> None:
    desk = signed_in
    dialog = desk.open_issue("HMB-3004").fill(Holder(email=""))
    dialog.issue()
    assert dialog.error() == "Enter the email address to send the certificate to."
    dialog.check(MAIL_DELIVERY)
    until(lambda: not dialog.enabled(EMAIL), "the email box disabled")
    assert dialog.fee() == "10.00"
    dialog.issue()
    until(dialog.closed, "the dialog to close")
    saved = desk.certificate("COI-3004-001")
    assert (saved["delivery"], saved["email"], saved["fee"]) == ("Mail", "", 10)


@pytest.mark.catches("list_not_refreshed")
def test_the_policy_list_counts_the_new_certificate(signed_in: CertificateDesk) -> None:
    desk = signed_in
    assert desk.row("HMB-3002")[5] == "0"
    dialog = desk.open_issue("HMB-3002").fill(Holder())
    dialog.issue()
    until(dialog.closed, "the dialog to close")
    until(lambda: desk.status(0).startswith("Issued"), "the status")
    assert desk.row("HMB-3002")[5] == "1"


@pytest.mark.catches("email_label_missing")
def test_every_field_is_named_by_its_label(signed_in: CertificateDesk) -> None:
    dialog = signed_in.open_issue("HMB-3001")
    fields = (HOLDER, ADDRESS, CITY, STATE, ZIP, OPERATIONS, EFFECTIVE, EMAIL)
    names = {auto_id: dialog.name(auto_id) for auto_id in fields}
    assert names == {
        HOLDER: "Certificate holder:", ADDRESS: "Address:", CITY: "City:", STATE: "State:", ZIP: "ZIP code:",
        OPERATIONS: "Description of operations:", EFFECTIVE: "Effective date:", EMAIL: "Email address:",
    }
