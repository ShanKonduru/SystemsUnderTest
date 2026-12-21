"""Letting one account start and stop the Harbor services without admin rights
(HarborClaimServices.ps1, Install-Services.ps1 -GrantControlTo, Grant-ServiceControl.ps1).
The SDDL editing is pure and tested here without
admin rights; applying it with sc.exe is the admin-only test at the end."""
from __future__ import annotations

import ctypes
import json
import subprocess

import pytest
from conftest import SCRIPTS_DIR

RIGHTS = "CCLCSWRPWPDTLOCRRC"
SID = "S-1-5-21-1111111111-2222222222-3333333333-1001"
DACL = "D:(A;;CCLCSWRPWPDTLOCRRC;;;SY)(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)(A;;CCLCSWLOCRRC;;;IU)"
SACL = "S:(AU;FA;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;WD)"
SERVICES = ("HarborClaimFileIngest", "HarborClaimIntake", "HarborClaimValidator", "HarborClaimAdjudicator")


def ps(script: str) -> subprocess.CompletedProcess[str]:
    lib = SCRIPTS_DIR / "HarborClaimServices.ps1"
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                           f"$ErrorActionPreference='Stop'; . '{lib}'; {script}"],
                          capture_output=True, text=True, timeout=60)


def add_ace(sddl: str, sid: str = SID) -> str:
    r = ps(f"Add-ServiceControlAce '{sddl}' '{sid}'")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_the_entry_goes_at_the_end_of_the_dacl_before_the_sacl():
    ace = f"(A;;{RIGHTS};;;{SID})"
    assert add_ace(DACL + SACL) == DACL + ace + SACL, "existing entries and the SACL untouched"
    assert add_ace(DACL) == DACL + ace, "no SACL: appended"


def test_granting_twice_changes_nothing():
    once = add_ace(DACL + SACL)
    assert add_ace(once) == once


def test_the_rights_are_start_stop_and_query_only():
    rights = [RIGHTS[i:i + 2] for i in range(0, len(RIGHTS), 2)]
    assert set(rights) == {"CC", "LC", "SW", "RP", "WP", "DT", "LO", "CR", "RC"}
    assert not {"SD", "WD", "WO", "DC"} & set(rights), "never delete, change permissions or change config"
    r = ps("$ServiceControlRights")
    assert r.stdout.strip() == RIGHTS


@pytest.mark.parametrize(("sddl", "sid", "why"), [
    ("S:(AU;FA;CC;;;WD)", SID, "DACL"),
    (DACL, "Everyone", "SID"),
    (DACL, "S-1-5-21-1;;;BA)(A;;GA", "SID"),          # no injecting a second entry through the SID
])
def test_bad_input_is_refused(sddl, sid, why):
    r = ps(f"Add-ServiceControlAce '{sddl}' '{sid}'")
    assert r.returncode != 0
    assert why in r.stderr


def test_the_current_account_resolves_to_a_sid():
    r = ps("Resolve-AccountSid (Get-CurrentAccount)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().startswith("S-1-5-")
    bad = ps("Resolve-AccountSid 'NO-SUCH-DOMAIN\\nobody-here'")
    assert bad.returncode != 0 and "Unknown account" in bad.stderr


def test_reading_a_real_service_sddl_needs_no_admin():
    """Get-ServiceSddl on a service every Windows has. This is the sc.exe path Install-Services
    takes; an earlier version piped sc.exe into Select-Object -First 1, which kills sc.exe
    (exit -1) and failed every install."""
    r = ps("$s = Get-ServiceSddl 'EventLog'; $s; Add-ServiceControlAce $s (Resolve-AccountSid (Get-CurrentAccount))")
    assert r.returncode == 0, r.stderr
    original, granted = r.stdout.strip().splitlines()
    assert original.startswith(("D:", "O:")) and "D:" in original
    assert granted != original and f"(A;;{RIGHTS};;;S-1-5-" in granted, "the edit applies to a real descriptor"


def test_an_unknown_service_is_a_clear_error():
    r = ps("Get-ServiceSddl 'NoSuchService-hctests-1234'")
    assert r.returncode != 0
    assert "sc.exe sdshow NoSuchService-hctests-1234 failed (exit 1060)" in r.stderr  # ERROR_SERVICE_DOES_NOT_EXIST


def test_sc_exe_output_is_never_cut_short():
    for script in ("HarborClaimServices.ps1", "Install-Services.ps1", "Grant-ServiceControl.ps1"):
        text = (SCRIPTS_DIR / script).read_text(encoding="utf-8-sig")
        for line in text.splitlines():
            if "sc.exe" in line and "|" in line:
                assert "Select-Object -First" not in line, f"{script}: {line.strip()}"


def test_install_services_grants_after_installing():
    text = (SCRIPTS_DIR / "Install-Services.ps1").read_text(encoding="utf-8-sig")
    assert "[string]$GrantControlTo" in text and "[switch]$NoGrant" in text
    assert text.index("& $exe --install") < text.index("Grant-ServiceControlTo $svc.Name"), \
        "granted after (re)installing: an install resets the service's permissions"
    assert text.index("Resolve-AccountSid $grantee") < text.index("foreach ($svc in $HarborClaimServices)"), \
        "an unknown account fails before any service is touched"


def is_admin() -> bool:
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


@pytest.mark.admin
@pytest.mark.skipif(not is_admin(), reason="needs an elevated shell")
def test_grant_service_control_applies_to_installed_services():
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(SCRIPTS_DIR / "Grant-ServiceControl.ps1")], capture_output=True, text=True, timeout=120)
    if "No Harbor services are installed" in r.stderr:
        pytest.skip("the services are not installed")
    assert r.returncode == 0, r.stderr
    sid = ps("Resolve-AccountSid (Get-CurrentAccount)").stdout.strip()
    for name in SERVICES:
        sddl = subprocess.run(["sc.exe", "sdshow", name], capture_output=True, text=True).stdout
        assert f"(A;;{RIGHTS};;;{sid})" in sddl, name
    again = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(SCRIPTS_DIR / "Grant-ServiceControl.ps1")], capture_output=True, text=True, timeout=120)
    assert "already has control" in again.stdout, json.dumps(again.stdout)
