# Changelog

## 1.0.0 (2026-12-21)

First release of Harbor Mutual's claims pipeline as a system under test in this repository. The services, the
monitoring API and the binary message layout (DESIGN.md section 4) are versioned together from here on; a change to
names, ports, queues, payer codes or the message layout is a new version.

- Four C++20 Windows services for X12 837P claims: `HarborClaimFileIngest`, `HarborClaimIntake`,
  `HarborClaimValidator` (rules V001-V008) and `HarborClaimAdjudicator`, over five private transactional MSMQ queues
  `harbor.claims.intake`, `.validate`, `.adjudicate`, `.result` and `.error`, with SQLite in
  `C:\ProgramData\HarborClaims`. Run under the SCM or with `--console`.
- Monitoring API (`claimsapi`, FastAPI) and Angular 20 UI on http://127.0.0.1:8740.
- Set-up, install and service-control scripts in `scripts\` (`Setup-Msmq.ps1`, `Setup-Db.ps1`,
  `Install-Services.ps1`, `Start-All.ps1`, `Stop-All.ps1`, ...); an optional Windows container.
- Fault injection in `[test_hooks]` (off by default).
- Eight planted defects, off by default, switched on with `CLAIMSVC_DEFECTS` or `[defects] enabled` (DESIGN.md
  section 11), each caught by a test in `tests/integration/test_business_rules.py`; `tools/defect_matrix.py` checks it.
- Deployment guide: `docs/deploying-windows-services.md` at the repository root.
