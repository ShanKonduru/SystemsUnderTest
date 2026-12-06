import pytest

from screens import CertificateDesk, until
from screens.certdesk import ACTIVE_ONLY, FIND, ISSUE, LINE, SEARCH, SIGN_IN, SIGN_IN_ERROR, VIEW


def test_an_agent_signs_in_and_sees_every_policy(desk: CertificateDesk) -> None:
    desk.signed_in("agent")
    assert desk.status(1) == "8 policies"
    assert desk.status(2) == "agent"
    assert desk.status(3) == "Release v1"
    assert [r[0] for r in desk.rows()] == [f"HMB-300{n}" for n in range(1, 9)]
    assert "sign_in" in desk.activity_kinds()


def test_a_wrong_password_is_refused(desk: CertificateDesk) -> None:
    dialog = desk.sign_in("agent", "wrong")
    assert until(lambda: dialog.text(SIGN_IN_ERROR), "an error") == "Invalid user name or password."
    assert desk.activity_kinds()[-1] == "sign_in_failed"


@pytest.mark.catches("no_lockout")
def test_three_wrong_passwords_lock_sign_in(desk: CertificateDesk) -> None:
    for i in range(3):
        dialog = desk.sign_in("agent", f"wrong{i}")
        until(lambda n=i + 1: desk.activity_kinds().count("sign_in_failed") == n, f"attempt {i + 1}")
    assert until(lambda: dialog.text(SIGN_IN_ERROR), "an error") == "Too many attempts. Restart Certificate Desk."
    assert not dialog.enabled(SIGN_IN)


def test_the_list_filters_by_text_line_and_status(signed_in: CertificateDesk) -> None:
    desk = signed_in
    desk.set_text(SEARCH, "okafor")
    desk.press(FIND)
    until(lambda: [r[0] for r in desk.rows()] == ["HMB-3001"], "the search")
    desk.set_text(SEARCH, "")
    desk.press(FIND)
    desk.choose(LINE, "Commercial Auto")
    until(lambda: [r[0] for r in desk.rows()] == ["HMB-3002", "HMB-3006", "HMB-3008"], "the line filter")
    desk.check(ACTIVE_ONLY)
    until(lambda: [r[0] for r in desk.rows()] == ["HMB-3002", "HMB-3008"], "active policies only")
    assert desk.status(1) == "2 policies"


@pytest.mark.catches("expired_policy_allowed")
def test_an_expired_or_cancelled_policy_cant_get_a_certificate(signed_in: CertificateDesk) -> None:
    desk = signed_in
    desk.select("HMB-3001")
    until(lambda: desk.enabled(ISSUE), "Issue enabled for an active policy")
    for policy in ("HMB-3005", "HMB-3006"):
        desk.select(policy)
        until(lambda: desk.enabled(VIEW), "the selection")
        assert not desk.enabled(ISSUE), f"Issue certificate is enabled for {policy} ({desk.row(policy)[3]})"
