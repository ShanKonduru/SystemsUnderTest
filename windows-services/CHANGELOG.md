# Changelog

## 1.0.0 (2026-12-21)

First tagged release of the four Harbor Mutual Windows services, as described in the README.

- Document Intake (`HarborDocumentIntake`, .NET 8, port 8721), Premium Scheduler (`HarborPremiumScheduler`, .NET 8,
  8722), Notification Relay (`HarborNotificationRelay`, .NET 10, 8723) and Service Monitor (`HarborServiceMonitor`,
  .NET 10, 8724) on the shared `Harbor.ServiceKit`: SCM or console mode, `/health`, token-guarded `/sandbox/*`, a JSON
  record with an activity log.
- Six private transactional MSMQ queues under the `harbor` prefix (`harbor.documents`, `.documents.outcomes`,
  `.billing.payments`, `.billing.invoices`, `.notifications`, `.notifications.dead`); `tools\msmq.ps1` installs MSMQ and
  manages them.
- `build.bat`, `tools\install.ps1` and `tools\uninstall.ps1`.
- 23 planted defects, off by default (`INTAKE_DEFECTS`, `SCHEDULER_DEFECTS`, `RELAY_DEFECTS`, `MONITOR_DEFECTS` or
  `--defects`), each caught by a test marked `catches`; `tools\defect_matrix.py` checks it.
- Deployment guide: `docs/deploying-windows-services.md` at the repository root.
