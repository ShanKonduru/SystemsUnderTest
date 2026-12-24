<#
.SYNOPSIS
    Creates the claims database and the HarborClaims data folder (DESIGN.md sections 5 and 11).

.DESCRIPTION
    - Creates C:\ProgramData\HarborClaims and its logs folder.
    - Copies config\config.ini there if no config.ini exists yet (never overwrites).
    - Applies db\schema.sql and db\seed.sql to claims.db.
    - Rebuilds claims.baseline.db (schema + seed only, never used by the services).
      Black-box tests can restore reference data from it between tests.

    Safe to re-run: the schema uses IF NOT EXISTS and the seed uses INSERT OR IGNORE,
    so a re-run adds anything missing and leaves existing data alone.
    Use -Reset to delete the database and start clean (stop the services first).

    Uses Python's built-in sqlite3 module, so no SQLite CLI is needed.

.PARAMETER DataDir
    Data folder. Default: C:\ProgramData\HarborClaims

.PARAMETER Reset
    Delete claims.db (and its -wal / -shm files) before creating it.

.PARAMETER GrantTo
    Account that gets inheritable modify access to the data folder (default: you).
    The services (LocalSystem) and this account must both be able to write the
    database's -wal and -shm files.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\Setup-Db.ps1
    powershell -ExecutionPolicy Bypass -File scripts\Setup-Db.ps1 -Reset
#>
[CmdletBinding()]
param(
    [string]$DataDir = (Join-Path $env:ProgramData 'HarborClaims'),
    [switch]$Reset,
    [string]$GrantTo = [Security.Principal.WindowsIdentity]::GetCurrent().Name
)

$ErrorActionPreference = 'Stop'

$repoAut   = Split-Path -Parent $PSScriptRoot
$schemaSql = Join-Path $repoAut 'db\schema.sql'
$seedSql   = Join-Path $repoAut 'db\seed.sql'
$configSrc = Join-Path $repoAut 'config\config.ini'
$dbPath    = Join-Path $DataDir 'claims.db'
$baselinePath = Join-Path $DataDir 'claims.baseline.db'
$logDir    = Join-Path $DataDir 'logs'
$configDst = Join-Path $DataDir 'config.ini'

foreach ($f in @($schemaSql, $seedSql, $configSrc)) {
    if (-not (Test-Path $f)) { throw "Missing file: $f" }
}

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw 'python is not on PATH (needed for the sqlite3 module).' }

# --- Data folder and config --------------------------------------------------
foreach ($d in @($DataDir, $logDir)) {
    if (-not (Test-Path $d)) {
        New-Item -ItemType Directory -Path $d | Out-Null
        Write-Host "Created $d"
    }
}

# --- Permissions -------------------------------------------------------------
# The services run as LocalSystem; test tools, the monitoring API and you run as
# $GrantTo. In WAL mode SQLite needs write access to claims.db-wal and claims.db-shm
# for readers and writers alike, and those files are created by whichever process
# opens the database first, often a service. ProgramData only gives Users read
# access to files other accounts create, so the data folder gets an inheritable
# Modify grant: every file in it stays usable by both, whoever created it.
# /T also repairs existing files; files a service created can only be repaired
# from an elevated shell.
# icacls reports those files on stderr. Under 'Stop', Windows PowerShell 5.1 turns
# each redirected stderr line into a terminating error, which would end the script
# here in a non-elevated shell; 'Continue' keeps them as output for the warning below.
$ErrorActionPreference = 'Continue'
$icaclsOut = & icacls.exe $DataDir /grant "${GrantTo}:(OI)(CI)M" /T /C 2>&1
$ErrorActionPreference = 'Stop'
# With /C icacls skips such files and still exits 0, so its report decides, not the exit code.
$denied = @($icaclsOut | Where-Object { "$_" -match 'Access is denied' })
$failedCount = 0
if ("$icaclsOut" -match 'Failed processing (\d+) files') { $failedCount = [int]$Matches[1] }
if ($LASTEXITCODE -ne 0 -or $denied.Count -gt 0 -or $failedCount -gt 0) {
    $count = [Math]::Max($denied.Count, $failedCount)
    Write-Warning ("Could not grant $GrantTo access to every file in $DataDir " +
                   "($count file(s), probably created by a service). " +
                   "Run Setup-Db.ps1 once from an elevated shell to repair them.")
} else {
    Write-Host "Granted $GrantTo modify access to $DataDir (inherited by new files)"
}

if (Test-Path $configDst) {
    Write-Host "Kept existing $configDst"
} else {
    Copy-Item $configSrc $configDst
    Write-Host "Copied config.ini to $configDst"
}

# --- Optional reset ----------------------------------------------------------
if ($Reset) {
    foreach ($suffix in @('', '-wal', '-shm')) {
        $p = $dbPath + $suffix
        if (Test-Path $p) {
            try { Remove-Item $p -Force }
            catch { throw "Could not delete $p. Stop the Harbor services (and anything else using the database) first. $($_.Exception.Message)" }
        }
    }
    Write-Host "Deleted $dbPath"
}

# --- Apply schema and seed ---------------------------------------------------
$applyPy = @'
import os, sqlite3, sys

db_path, schema_path, seed_path, baseline_path = sys.argv[1:5]

# Baseline: a fresh schema + seed copy, rebuilt on every run. Black-box tests
# restore reference data from it between tests (they may not read the .sql files).
tmp = baseline_path + ".tmp"
if os.path.exists(tmp):
    os.remove(tmp)
base = sqlite3.connect(tmp, isolation_level=None)
try:
    for path in (schema_path, seed_path):
        with open(path, encoding="utf-8") as f:
            base.executescript(f.read())
    base.execute("PRAGMA journal_mode = DELETE")  # single self-contained file
finally:
    base.close()
os.replace(tmp, baseline_path)
print("baseline: %s" % baseline_path)

con = sqlite3.connect(db_path, isolation_level=None)
try:
    con.execute("PRAGMA busy_timeout = 5000")
    for path in (schema_path, seed_path):
        with open(path, encoding="utf-8") as f:
            con.executescript(f.read())
    mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    fk_errors = con.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        sys.exit("Foreign key violations in seed data: %r" % (fk_errors,))
    print("journal_mode=%s sqlite=%s" % (mode, sqlite3.sqlite_version))
    for table in ("payer_plans", "patients", "providers", "fee_schedule", "claims"):
        n = con.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
        print("  %-13s %d rows" % (table, n))
finally:
    con.close()
'@

$tmp = Join-Path ([IO.Path]::GetTempPath()) ("hc-setup-db-{0}.py" -f [guid]::NewGuid().ToString('N'))
try {
    [IO.File]::WriteAllText($tmp, $applyPy, (New-Object Text.UTF8Encoding($false)))
    & $python.Source -I $tmp $dbPath $schemaSql $seedSql $baselinePath
    if ($LASTEXITCODE -ne 0) { throw "Applying the schema/seed failed (exit $LASTEXITCODE)." }
} finally {
    Remove-Item $tmp -ErrorAction SilentlyContinue
}

Write-Host "Database ready: $dbPath" -ForegroundColor Green
