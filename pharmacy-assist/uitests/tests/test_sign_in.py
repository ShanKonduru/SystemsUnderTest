from __future__ import annotations

import pytest

from screens import PharmacyAssist, Services


def test_password_sign_in_and_out(client: PharmacyAssist) -> None:
    client.sign_in("apatel")
    assert client.wait_signed_in("Asha Patel") == "Signed in: Asha Patel (Pharmacist)"
    client.sign_out()
    assert client.signed_in_as() == ""


def test_wrong_password_is_refused(client: PharmacyAssist) -> None:
    client.sign_in("apatel", "nope")
    assert client.login_message() == "Invalid user name or password."


@pytest.mark.catches("no_lockout")
def test_three_wrong_passwords_lock_the_account(client: PharmacyAssist) -> None:
    for attempt in range(3):
        client.sign_in("mchen", f"wrong{attempt}")
        client.login_message(lambda t, a=attempt: bool(t) and (a < 2 or "locked" in t or "Invalid" in t))
    assert client.text("lblLoginMessage") == "This account is locked after 3 failed sign-ins. See your supervisor."
    client.sign_in("mchen", "harbor")
    assert "locked" in client.login_message()


def test_fingerprint_signs_in(client: PharmacyAssist, station: Services) -> None:
    station.finger("FP-1001")
    assert client.wait_signed_in("Asha Patel") == "Signed in: Asha Patel (Pharmacist)"


def test_badge_signs_in(client: PharmacyAssist, station: Services) -> None:
    station.badge("04D4E5F6")
    assert client.wait_signed_in("Marcus Chen") == "Signed in: Marcus Chen (Pharmacist)"


def test_unknown_fingerprint_is_refused(client: PharmacyAssist, station: Services) -> None:
    station.finger("FP-9999")
    assert client.login_message().startswith("Fingerprint not recognised.")


@pytest.mark.catches("disabled_badge_accepted")
def test_disabled_badge_is_refused(client: PharmacyAssist, station: Services) -> None:
    station.badge("04CAFE01")
    assert client.login_message() == "This account is disabled. See your supervisor."
    assert client.signed_in_as() == ""


def test_scanning_before_sign_in_is_refused(client: PharmacyAssist, station: Services) -> None:
    station.scan("0312345000011")
    assert client.login_message() == "Sign in before scanning a package."
