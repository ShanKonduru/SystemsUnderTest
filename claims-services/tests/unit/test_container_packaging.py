"""Step 11a: the Windows container packaging (DESIGN.md section 15) agrees with itself
and with the rest of the AUT: Build-Dist.ps1 produces what the Dockerfile copies, the
entrypoint starts things in the documented order with the existing scripts, and the compose
file publishes the right port and volume.

These are static checks: building and running the image needs Docker in Windows-containers
mode (section 15.7). The dist layout check runs when Build-Dist.ps1 has been run.
"""
from __future__ import annotations

import json
import re
import subprocess

import pytest

from conftest import AUT_DIR, SCRIPTS_DIR

REPO = AUT_DIR
CONTAINER = REPO / "container"
DIST = REPO / "dist"

SERVICES = ("HarborClaimFileIngest", "HarborClaimIntake", "HarborClaimValidator", "HarborClaimAdjudicator")
SERVICE_EXES = ("ClaimFileIngestSvc.exe", "ClaimIntakeSvc.exe", "ClaimValidatorSvc.exe", "ClaimAdjudicatorSvc.exe")
DIST_PARTS = ("services", "ui", "api", "db", "scripts", "config")
DATA_DIR = "C:/ProgramData/HarborClaims"


def read(path) -> str:
    return path.read_text(encoding="utf-8-sig")


@pytest.fixture(scope="module")
def dockerfile() -> str:
    return read(CONTAINER / "Dockerfile")


@pytest.fixture(scope="module")
def entrypoint() -> str:
    """The script body: the help comment at the top names the same scripts."""
    return read(CONTAINER / "entrypoint.ps1").split("#>", 1)[1]


@pytest.fixture(scope="module")
def compose() -> str:
    return read(REPO / "docker-compose.yml")


# --- Build-Dist.ps1 -----------------------------------------------------------------------------------

def test_build_dist_documents_its_switches():
    text = read(SCRIPTS_DIR / "Build-Dist.ps1")
    for switch in ("SkipCpp", "SkipUi", "Clean"):
        assert f"[switch]${switch}" in text, switch
        assert f".PARAMETER {switch}" in text, f"{switch} is not documented"


def test_build_dist_never_builds_into_the_folder_installed_services_run_from():
    text = read(SCRIPTS_DIR / "Build-Dist.ps1")
    assert r"services\build\Dist" in text
    assert r"build\Release" not in text.split("#>", 1)[1], "the script body must not touch build\\Release"
    assert "NoTests = $true" in text, "no test executables in the image"
    services = read(SCRIPTS_DIR / "Build-Services.ps1")
    assert "[string]$BuildDir" in services and "-DIM_BUILD_TESTS=" in services


def test_build_dist_builds_the_ui_into_its_own_output_folder():
    text = read(SCRIPTS_DIR / "Build-Dist.ps1")
    assert "--output-path=" in text, "a running UI (ui\\dist) must not be replaced"


def test_build_dist_writes_every_part_the_dockerfile_copies(dockerfile):
    text = read(SCRIPTS_DIR / "Build-Dist.ps1")
    copied = set(re.findall(r"^COPY dist/(\w+)/", dockerfile, re.MULTILINE))
    assert copied == set(DIST_PARTS)
    for part in DIST_PARTS:
        assert f"'{part}'" in text or f"\\{part}" in text, f"Build-Dist.ps1 does not produce dist\\{part}"
    for exe in SERVICE_EXES:
        assert exe in text, f"Build-Dist.ps1 does not check for {exe}"


# --- Dockerfile ----------------------------------------------------------------------------------------

def test_dockerfile_base_msmq_and_ports(dockerfile):
    assert "FROM mcr.microsoft.com/windows/servercore:ltsc2022" in dockerfile, "Nano Server has no MSMQ or SCM"
    assert "MSMQ-Server" in dockerfile and "IgnoreOSNameValidation" in dockerfile
    exposed = set(re.search(r"^EXPOSE (.+)$", dockerfile, re.MULTILINE).group(1).split())
    assert exposed == {"8000", "1801", "135", "2101", "2103", "2105"}
    assert f"VOLUME {DATA_DIR}" in dockerfile


def test_dockerfile_python_is_pinned_and_signature_checked(dockerfile):
    assert re.search(r"^ARG PYTHON_VERSION=3\.12\.\d+$", dockerfile, re.MULTILINE)
    assert "https://www.python.org/ftp/python/" in dockerfile
    assert "Get-AuthenticodeSignature" in dockerfile and "Python Software Foundation" in dockerfile
    assert r"C:\Harbor\api" in dockerfile and "pip install" in dockerfile


def test_dockerfile_has_no_escaped_double_quotes_in_run(dockerfile):
    """The JSON SHELL form passes RUN text to powershell -Command; \\" quoting breaks easily."""
    assert '\\"' not in dockerfile


def test_dockerfile_runs_the_entrypoint(dockerfile):
    assert "COPY container/entrypoint.ps1 C:/Harbor/" in dockerfile
    assert dockerfile.rstrip().splitlines()[-1].startswith("ENTRYPOINT [")
    assert "C:\\\\Harbor\\\\entrypoint.ps1" in dockerfile


def test_dockerignore_keeps_the_build_context_small():
    lines = [ln.strip() for ln in read(REPO / ".dockerignore").splitlines() if ln.strip() and not ln.startswith("#")]
    assert lines[0] == "*", "everything is excluded first"
    assert "!dist/" in lines and "!container/" in lines


# --- entrypoint.ps1 ---------------------------------------------------------------------------------------

def test_entrypoint_parses(entrypoint):
    parse = ("$errs = $null; $tokens = $null; "
             f"[void][System.Management.Automation.Language.Parser]::ParseFile('{CONTAINER / 'entrypoint.ps1'}', "
             "[ref]$tokens, [ref]$errs); "
             "$errs | ForEach-Object { $_.Extent.StartLineNumber.ToString() + ': ' + $_.Message }")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", parse],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "", r.stdout


def test_entrypoint_order(entrypoint):
    """MSMQ -> queues -> database (first start only) -> install -> start -> API (section 15.4)."""
    steps = ["Start-Service MSMQ", "'Setup-Msmq.ps1')", "'Setup-Db.ps1')", "'Install-Services.ps1')",
             "'Start-All.ps1')", "'-m', 'claimsapi'"]
    positions = [entrypoint.index(s) for s in steps]
    assert positions == sorted(positions), dict(zip(steps, positions, strict=True))


def test_entrypoint_uses_the_existing_scripts_with_container_settings(entrypoint):
    assert "Setup-Msmq.ps1') -GrantRemote" in entrypoint
    setup_db = entrypoint.index("'Setup-Db.ps1')")
    guard = entrypoint.rfind("Test-Path", 0, setup_db)
    assert guard != -1 and "claims.db" in entrypoint[guard:setup_db], "the database is created only when missing"
    assert "Install-Services.ps1') -BinDir" in entrypoint
    for var in ("CLAIMSAPI_HOST", "CLAIMSAPI_PORT", "CLAIMSAPI_CONFIG", "CLAIMSAPI_UI_DIR"):
        assert f"$env:{var}" in entrypoint, var
    assert "'0.0.0.0'" in entrypoint


def test_entrypoint_stops_the_services_on_the_way_out(entrypoint):
    finally_at = entrypoint.rindex("} finally {")
    assert "Stop-All.ps1" in entrypoint[finally_at:]
    assert "$api.HasExited" in entrypoint, "the container lives as long as the API process"


def test_the_scripts_the_entrypoint_relies_on_know_the_four_services():
    table = read(SCRIPTS_DIR / "HarborClaimServices.ps1")
    names = re.findall(r"Name = '(HarborClaim\w+)'", table)
    assert tuple(names) == SERVICES, "pipeline order: File Ingest first"
    msmq = read(SCRIPTS_DIR / "Setup-Msmq.ps1")
    assert "[switch]$GrantRemote" in msmq and "WorldSid" in msmq and "AnonymousSid" in msmq


# --- docker-compose.yml ------------------------------------------------------------------------------------

def test_compose_publishes_the_ui_port_with_an_override(compose):
    assert re.search(r'^name: harbor\b', compose, re.MULTILINE), "the folder name must not name the project"
    assert '"${HC_UI_PORT:-8740}:8000"' in compose
    assert f"./.data:{DATA_DIR}" in compose
    assert "dockerfile: container/Dockerfile" in compose
    assert "container_name: harbor-claims" in compose
    assert "stop_grace_period: 30s" in compose
    assert "isolation: hyperv" in compose


def test_container_data_folder_is_not_committed():
    ignored = read(REPO / ".gitignore").splitlines()
    assert ".data/" in ignored and "dist/" in ignored


# --- dist\ as Build-Dist.ps1 left it -------------------------------------------------------------------------

NO_DIST = "dist not built (run scripts\\Build-Dist.ps1)"


@pytest.mark.skipif(not (DIST / "build-info.json").is_file(), reason=NO_DIST)
def test_dist_layout():
    for exe in SERVICE_EXES:
        assert (DIST / "services" / exe).is_file(), exe
    assert not list((DIST / "services").glob("*_tests.exe")), "no test executables in the payload"
    assert (DIST / "ui" / "index.html").is_file()
    assert (DIST / "api" / "pyproject.toml").is_file() and (DIST / "api" / "claimsapi" / "__main__.py").is_file()
    assert sorted(p.name for p in (DIST / "api").iterdir()) == ["claimsapi", "pyproject.toml"], "only what pip needs"
    assert not list((DIST / "api").rglob("__pycache__"))
    for f in ("db/schema.sql", "db/seed.sql", "config/config.ini", "scripts/Setup-Db.ps1", "scripts/Setup-Msmq.ps1",
              "scripts/Install-Services.ps1", "scripts/Start-All.ps1", "scripts/Stop-All.ps1",
              "scripts/HarborClaimServices.ps1"):
        assert (DIST / f).is_file(), f
    info = json.loads((DIST / "build-info.json").read_text(encoding="utf-8-sig"))
    assert set(info) == {"built_utc", "commit", "rebuilt"}


@pytest.mark.skipif(not (DIST / "services").is_dir(), reason=NO_DIST)
def test_dist_executables_need_no_vc_redistributable():
    """Static C runtime (/MT): the Server Core image has no VC++ redistributable."""
    for exe in (DIST / "services").glob("*.exe"):
        data = exe.read_bytes().lower()
        assert b"vcruntime140" not in data and b"msvcp140" not in data, exe.name
