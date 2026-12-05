import pytest

from screens import Workbench, until


def test_an_adjuster_signs_in_and_sees_the_inbox(wb: Workbench) -> None:
    wb.signed_in("jlee")
    until(lambda: wb.text("status-user") == "Jordan Lee (Adjuster)", "the signed-in user")
    assert wb.text("status-count") == "8 claims"
    assert "sign_in" in wb.activity_kinds()


def test_a_wrong_password_is_refused(wb: Workbench) -> None:
    wb.sign_in("jlee", "wrong")
    until(lambda: wb.text("signin-error"), "an error")
    assert wb.text("signin-error") == "Invalid user name or password."
    assert not wb.exists("inbox-table")


@pytest.mark.catches("no_lockout")
def test_three_wrong_passwords_lock_sign_in(wb: Workbench) -> None:
    for i in range(3):
        wb.sign_in("jlee", f"wrong{i}")
        until(lambda n=i + 1: wb.activity_kinds().count("sign_in_failed") == n, f"attempt {i + 1}")
    until(lambda: wb.text("signin-error").startswith("Too many"), "the lock message", timeout=3)
    assert wb.text("signin-error") == "Too many attempts. Restart the Claims Workbench."
    assert not wb.enabled("btn-sign-in")
