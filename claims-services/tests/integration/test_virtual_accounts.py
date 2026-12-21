"""Least privilege: Install-Services.ps1 -Account Virtual (HarborClaimServices.ps1).

Each service runs as NT SERVICE\\<service name> and gets only the MSMQ rights it uses. The
rights table is pure and tested here without admin rights; the admin-only tests check that the
virtual accounts resolve once the services are installed.
"""
from __future__ import annotations

import json
import subprocess

import pytest

from conftest import SCRIPTS_DIR

QUEUES = ("harbor.claims.intake", "harbor.claims.validate", "harbor.claims.adjudicate", "harbor.claims.result", "harbor.claims.error")
# Section 3: who receives from and who sends to each queue.
EXPECTED = {
    "HarborClaimFileIngest": (None, {"harbor.claims.intake"}),
    "HarborClaimIntake": ("harbor.claims.intake", {"harbor.claims.validate", "harbor.claims.error"}),
    "HarborClaimValidator": ("harbor.claims.validate", {"harbor.claims.adjudicate", "harbor.claims.result", "harbor.claims.error"}),
    "HarborClaimAdjudicator": ("harbor.claims.adjudicate", {"harbor.claims.result", "harbor.claims.error"}),
}


def ps(script: str) -> subprocess.CompletedProcess[str]:
    lib = SCRIPTS_DIR / "HarborClaimServices.ps1"
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                           f"$ErrorActionPreference='Stop'; . '{lib}'; {script}"],
                          capture_output=True, text=True, timeout=60)


def rights(service: str) -> dict[str, set[str]]:
    r = ps(f"ConvertTo-Json -Depth 3 -Compress @(Get-ServiceQueueRights {service})")
    assert r.returncode == 0, r.stderr
    return {g["Queue"]: set(g["Rights"]) for g in json.loads(r.stdout)}


def test_each_service_receives_only_from_its_own_input_and_sends_only_where_it_must():
    for service, (input_queue, outputs) in EXPECTED.items():
        got = rights(service)
        assert set(got) <= set(QUEUES)
        receives = {q for q, r in got.items() if "ReceiveMessage" in r}
        sends = {q for q, r in got.items() if "WriteMessage" in r}
        assert receives == ({input_queue} if input_queue else set()), service
        assert sends == outputs, service
        for q, r in got.items():
            assert "FullControl" not in r and "DeleteQueue" not in r and "ChangeQueuePermissions" not in r, (service, q)


def test_nobody_but_the_owner_of_a_queue_can_receive_from_it():
    readers: dict[str, list[str]] = {}
    for service in EXPECTED:
        for q, r in rights(service).items():
            if "ReceiveMessage" in r:
                readers.setdefault(q, []).append(service)
    assert readers == {"harbor.claims.intake": ["HarborClaimIntake"], "harbor.claims.validate": ["HarborClaimValidator"],
                       "harbor.claims.adjudicate": ["HarborClaimAdjudicator"]}, "result and error are read by people, not services"


def _installed(service: str) -> bool:
    return subprocess.run(["sc", "query", service], capture_output=True, text=True).returncode == 0


@pytest.mark.parametrize("service", EXPECTED)
def test_virtual_account_names_resolve_to_service_sids(service):
    # Windows resolves NT SERVICE\<name> only for a service that exists, which is why
    # Install-Services.ps1 grants after --install.
    if not _installed(service):
        pytest.skip(f"{service} is not installed, so its virtual account does not resolve")
    r = ps(f"Resolve-AccountSid (Get-VirtualAccount {service})")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().startswith("S-1-5-80-"), "NT SERVICE\\<name> is a per-service SID"


def test_virtual_account_of_a_service_that_does_not_exist_is_refused():
    r = ps("Resolve-AccountSid (Get-VirtualAccount HCNoSuchService)")
    assert r.returncode != 0 and "Unknown account" in r.stderr


def test_unknown_service_is_refused():
    r = ps("Get-ServiceQueueRights HCNoSuchService")
    assert r.returncode != 0 and "unknown Harbor service" in r.stderr


def test_install_services_offers_only_localsystem_or_virtual():
    text = (SCRIPTS_DIR / "Install-Services.ps1").read_text(encoding="utf-8")
    assert "[ValidateSet('LocalSystem', 'Virtual')]" in text
    assert "[string]$Account = 'LocalSystem'" in text, "LocalSystem stays the default"
