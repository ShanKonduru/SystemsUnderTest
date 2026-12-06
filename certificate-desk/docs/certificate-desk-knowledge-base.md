# Harbor Mutual Certificate Desk — Knowledge Base

As of 2026-12-06 · Shan Konduru · Companion files: [requirements](certificate-desk-requirements.csv), [test cases](certificate-desk-test-cases.csv)

## Overview

The Harbor Mutual Certificate Desk is a native **Win32** desktop application built as a target for desktop test automation: script generation, script execution and self-healing. It is C++ on the raw Win32 API, with no MFC, ATL, .NET or framework of any kind, so it shows the oldest kind of Windows UI: `#32770` dialogs, `SysListView32`, `SysDateTimePick32`, a classic menu bar, native message boxes and the common Save dialog. Agents of the fictitious insurer Harbor Mutual use it to issue and void **certificates of insurance** (COIs) for business policies. It uses no real customer data, has no server and no LLM. It lives in the `SystemsUnderTest` repository in `certificate-desk/`, next to Policy Desk (WinForms), Fleet Desk (WPF) and Claims Workbench (Electron).

Every meaningful action is written to a system of record, `data\certdesk.json`, so a test run can be checked against the record, not only against what the screen shows.

| Item | Value |
| --- | --- |
| Executable | `certificate-desk\app\bin\CertificateDesk.exe` (GUI); `certificate-desk\app\bin\certdesk-cli.exe` (same sources as a console program, for `--self-test`, `--locator-map` and `--help`) |
| Sign-in | Any user name; password `harbor` (`--password` or `CERTDESK_PASSWORD` change it) |
| Stack | C++20 on the Win32 API and Common Controls 6; built by `app\build.bat` with the Visual Studio C++ build tools (x64 compiler and Windows SDK, found with `vswhere`), `/W4 /WX` |
| Data | `certificate-desk\data\certdesk.json` (system of record) and `certificate-desk\data\locator-map.json` (this launch's locators); git-ignored |
| Fixed "today" | 2026-11-03 (`--today`, `CERTDESK_TODAY`), so dates, validation and records are reproducible |
| UI Automation | Use a native UIA3 client: pywinauto (`uia` backend), WinAppDriver, the Appium "Windows" driver, FlaUI, Inspect.exe |
| Audience | Test engineers, TruAssure pilots, demos of desktop script generation and self-healing |

```mermaid
flowchart LR
    S["Test script<br/>pywinauto, WinAppDriver, FlaUI<br/>or your generator"] -->|"drives the UI<br/>(native UI Automation)"| P["CertificateDesk.exe<br/>Win32, C++<br/>UI release v1 v2 v3 v4"]
    S -->|"launch options<br/>--reset --release --today"| P
    P -->|"writes after every change"| D["System of record<br/>data\certdesk.json"]
    P -->|"writes at launch and on drift"| M["data\locator-map.json"]
    C["certdesk-cli.exe<br/>--locator-map, --self-test"] -->|"ground truth for scoring heals"| M2["locator map JSON"]
    S -->|"verify outcome"| D
```

A script starts the app with launch options (the test hooks), drives it through UI Automation, and checks the outcome in `data\certdesk.json`. The console build prints the locator map of any release, which is the ground truth for scoring heals.

### Run it

1. Build: `certificate-desk\app\build.bat`. It writes `app\bin\CertificateDesk.exe`, `app\bin\certdesk-cli.exe` and copies `app\releases.json` to `app\bin\releases.json` (both exes read it).
2. Launch: `app\bin\CertificateDesk.exe --reset` (start from the seed data). Every option is listed under "Test hooks: launch options", e.g. `CertificateDesk.exe --reset --release v3 --drift 10`.
3. The sign-in dialog opens first; the main window appears only after a successful sign-in. Sign in with any user name and the password `harbor`.
4. Close with File > Exit or the window's close button.
5. Built-in checks: `app\bin\certdesk-cli.exe --self-test` prints one `PASS` line per check and "all 11 checks passed"; exit code 0 means all passed. It needs no display.

## Sign-in

The sign-in dialog is a modal `#32770` dialog. It opens before the main window is shown, so in the UI Automation tree it is a **top-level** window (the Issue certificate and Certificates dialogs, by contrast, are children of the main window). Its title is "Sign in - Harbor Mutual Certificate Desk" (v2/v3 "Harbor Mutual - Log in", v4 "Certificate Desk 2.0 - Sign in"). Client size 340 × 180.

| Element | Control (AutomationId v1, key) | Behaviour |
| --- | --- | --- |
| User name: | Edit (`1101`, `txtUser`) | Any non-blank text; leading and trailing spaces are trimmed. Has the focus when the dialog opens. v4 label "Agent ID:" |
| Password: | Edit, password style (`1102`, `txtPassword`) | Must equal the password option exactly (case-sensitive). Default `harbor`. v4 label "Passphrase:" |
| Error line | Text (`1103`, `lblSignInError`) | Empty until a message is shown |
| Sign in | Button (`1104`, `btnSignIn`) | The default button: Enter presses it. v2/v3 "Log in", v4 "Continue" |
| Cancel | Button (`1105`, `btnSignInCancel`) | Also Esc and the close button. Closes the dialog and the application |

| Situation | Result |
| --- | --- |
| User name empty or blank | "Enter your user name." Focus to User name. Not counted as an attempt, nothing logged |
| Wrong password (1st or 2nd time) | "Invalid user name or password." Password text selected and focused. Activity `sign_in_failed` "attempt 1 of 3" (then "attempt 2 of 3"), user = the trimmed user name |
| Wrong password the 3rd time | "Too many attempts. Restart Certificate Desk." Sign in and Password are disabled; User name and Cancel still work. Activity `sign_in_failed` "attempt 3 of 3". Pressing Enter afterwards does nothing and logs nothing. Only a restart allows another try |
| Correct password | Dialog closes; the main window is shown. Status bar: "Signed in as jdoe.", "jdoe", "Release v1". Activity `sign_in` (user jdoe, empty detail). The failure count goes back to zero |
| Cancel, Esc or the close button | The application exits. No `sign_in` is logged (the `reset` and `launch` rows are) |

## Main window

Title "Harbor Mutual Certificate Desk 1.0" (v2/v3 "Certificate Desk 1.1 - Harbor Mutual", v4 "Harbor Mutual Certificate Desk 2.0"). Window class `HarborMutualCertificateDesk`; client area 920 × 520. From top to bottom: menu bar, a search row, the policy list, three buttons, the status bar.

### Search row and buttons

| Element | Control (AutomationId v1, key) | Behaviour |
| --- | --- | --- |
| Search: | Edit (`1001`, `txtSearch`) | Free text. Typing alone filters nothing: press Find (or F5). v4 label "Find policy:" |
| Find | Button (`1002`, `btnFind`) | Applies the search text, the line and the check box to the list (see Filtering). v2/v3 "Search", v4 SysLink "Look up" |
| Line: | Drop-down list (`1003`, `cboLine`) | All lines (default), General Liability, Commercial Auto, Workers Comp, Property. Choosing a line applies the filters at once |
| Active policies only | Check box (`1004`, `chkActiveOnly`) | Unticked. Ticking or unticking applies the filters at once. v2/v3 "Hide inactive policies", v4 "In-force only" |
| Policy list | List view, report view (`1010`, `lvPolicies`) | One row per policy; full-row select; one row selected at a time |
| Issue certificate... | Button (`1020`, `btnIssue`) | Opens the Issue certificate dialog for the selected policy. Enabled only when the selected policy is **Active**. v2/v3 "New certificate...", v4 "Certify..." |
| View certificates... | Button (`1021`, `btnView`) | Opens the Certificates dialog for the selected policy. Enabled whenever a policy is selected. v2/v3 "Certificate history...", v4 "Certificates on file..." |
| Export log... | Button (`1022`, `btnExport`) | Exports every certificate to CSV (see Export). v2/v3 "Export to CSV...", v4 SysLink "Download log..." |
| Status bar | StatusBar (`1030`, `sbMain`) | Four parts (below) |

### Policy list

Columns: Policy, Insured, Line, Status, Expires, Certificates. The column headers are the same in every release.

- In UI Automation each row is a ListItem named by its first column (the policy number); the cells are the item's children, in column order. Cells keep the "&" of a name ("Okafor & Sons, LLC").
- **Certificates** counts the policy's certificates whose status is **Issued**; voided ones are not counted (HMB-3002 shows 0 although it has one voided certificate).
- Rows appear in record order, HMB-3001 to HMB-3008.
- Double-clicking a row opens the Certificates dialog for it (for a policy of any status).
- With no row selected (after launch, after a filter that drops the selection, or when nothing matches), Issue certificate... and View certificates... are disabled, and so are the matching menu items.

### Filtering

The list shows the policies that pass all three filters (AND):

| Filter | Rule | Applied when |
| --- | --- | --- |
| Search | The trimmed text, case-insensitive, is a substring of "\<policy number> \<insured>" | Find, Certificate > Refresh, F5 (also as part of the two below) |
| Line | The policy's line equals the chosen line ("All lines" = no filter) | At once when a line is chosen with the mouse or keyboard |
| Active policies only | Ticked: Expired and Cancelled policies are hidden | At once when it is ticked or unticked |

- Find and Refresh keep the selected policy selected when it is still listed. Choosing a line or clicking the check box clears the selection.
- Status bar part 2 shows the number of **listed** rows: "8 policies", "1 policy", "0 policies".

Useful filter facts (seed): "okafor" → HMB-3001; "3008" → HMB-3008; "LTD" → HMB-3008; "hmb-300" → all 8; "zzz" → none ("0 policies"); Commercial Auto → HMB-3002, HMB-3006, HMB-3008; General Liability → HMB-3001, HMB-3005, HMB-3007; Workers Comp → HMB-3003; Property → HMB-3004; Active policies only → 6 (all but HMB-3005 and HMB-3006); Commercial Auto + Active policies only → HMB-3002, HMB-3008 ("2 policies").

### Status bar

The status bar (`1030`) has four parts with no AutomationId. Each part is a child of the StatusBar and its Name is its current text, so find them by position.

| Part | Content |
| --- | --- |
| 1 | The last message: "Signed in as agent.", "Issued COI-3001-002.", "Exported 2 certificates to C:\...\certificates.csv.", "Export canceled." |
| 2 | The number of listed policies: "8 policies", "1 policy" |
| 3 | The signed-in user name, e.g. "agent" |
| 4 | "Release v1" (the release name; live drift does not change it) |

The reference suite (`screens\certdesk.py`) numbers the parts from 0 (`status(0)` is part 1).

### Menu bar and accelerators

A classic Win32 menu bar (UI Automation: MenuBar "Application"). Menu items have no AutomationId in any release; their Names leave out the "&" and the accelerator text. When a menu is open, its popup is a "Menu" element named after the menu (e.g. "File") under the main window, not under the menu item.

| Menu | Item (v1 Name) | Key | Action |
| --- | --- | --- | --- |
| File | Export log... | Ctrl+E | Same as the Export log... button (v2/v3 "Export to CSV...", v4 "Download log...") |
| File | (separator) | | |
| File | Sign out | — | Logs `sign_out`, hides the main window and shows the sign-in dialog again |
| File | Exit | — | Closes the application |
| Certificate | Issue... | Ctrl+I | Same as Issue certificate...; grayed (and Ctrl+I does nothing) unless an Active policy is selected (v2/v3 "New...", v4 "Certify...") |
| Certificate | View... | Ctrl+L | Same as View certificates...; grayed unless a policy is selected (v2/v3 "History...", v4 "On file...") |
| Certificate | Refresh | F5 | Re-applies the filters, the same as Find |
| Help | About Certificate Desk | F1 | Message box (below) |

The menu titles File, Certificate and Help, and the items Sign out, Exit, Refresh and About Certificate Desk, are the same in every release.

**About:** a native message box titled "About Certificate Desk" (every release) with one OK button and the text:

```text
Harbor Mutual Certificate Desk
Version 1.0, UI release v1
Today is 2026-11-03
```

The release and the date follow `--release` and `--today`.

### Sign out and exit

- **File > Sign out** writes `sign_out` (user = the signed-in user, empty detail), hides the main window and opens the sign-in dialog again (top-level, as at launch). Signing in again shows the main window with "Signed in as \<user>." and the new user in part 3; filters and the list are as they were. Cancel in that dialog exits the application.
- **File > Exit** and the window's close button end the application. They write no activity row.

## Issue certificate dialog

An owned modal `#32770` dialog opened by Issue certificate..., Certificate > Issue... or Ctrl+I for the selected **Active** policy. In UI Automation it is a child window of the main window. Title "Issue certificate - HMB-3001" (v2/v3 "New certificate - HMB-3001", v4 "Certificate for HMB-3001"). Client size 520 × 584.

### Fields

| Label (UIA Name) | Control (AutomationId v1, key) | Values and default |
| --- | --- | --- |
| (policy line) | Text (`1201`, `lblPolicyInfo`) | "HMB-3001 · Okafor & Sons, LLC · General Liability · 2026-01-01 to 2026-12-31" (number · insured · line · effective to expiry). Its UIA Name drops the "&": "HMB-3001 · Okafor  Sons, LLC · …" |
| Certificate holder: | Edit (`1202`, `txtHolder`) | Required; at most 60 characters after trimming. Focused when the dialog opens. v4 "Holder name:" |
| Address: | Edit (`1203`, `txtAddress`) | Required. v4 "Street address:" |
| City: | Edit (`1204`, `txtCity`) | Required. v4 "Town:" |
| State: | Drop-down list (`1205`, `cboState`) | "Choose..." (default, not a state), CA, FL, IL, MA, NY, OH, PA, TX, WA, WI |
| ZIP code: | Edit (`1206`, `txtZip`) | Exactly 5 digits after trimming. v4 "Postal code:" |
| Additional insured (50.00) | Check box (`1207`, `chkAdditionalInsured`) | Unticked. **Enabled only for General Liability and Commercial Auto**; disabled for Workers Comp and Property |
| Waiver of subrogation (25.00) | Check box (`1208`, `chkWaiver`) | Unticked; always enabled |
| Description of operations: | Multi-line Edit (`1209`, `txtOperations`) | Optional; at most 200 characters after trimming. Enter inserts a line break here |
| Effective date: | Date picker (`1210`, `dtpEffective`), format yyyy-MM-dd | Default today (2026-11-03). In UI Automation a Pane whose Value is the date. v4 "Valid from:" |
| Delivery | Group box (`1211`, `grpDelivery`) | Holds the two radio buttons |
| Email | Radio button (`1212`, `rbEmail`) | Selected by default |
| Mail (10.00) | Radio button (`1213`, `rbMail`) | Selecting it disables Email address |
| Email address: | Edit (`1214`, `txtEmail`) | Required with Email delivery; enabled only while Email is selected (its text is kept while disabled). v4 "Send to:" |
| Preview fee | Button (`1215`, `btnPreview`) | Shows the fee in the fee text. v2/v3 "Calculate fee", v4 SysLink "Quote fee" |
| Fee | Text (`1216`, `lblFee`) | "Fee: 0.00" until Preview fee or Issue is pressed |
| Error line | Text (`1217`, `lblIssueError`) | Empty until Issue is refused; then the first problem. While empty its UIA Name borrows the fee text ("Fee: 0.00") |
| Issue | Button (`1218`, `btnIssueOk`) | The default button: Enter (outside the Description box) presses it. v2/v3 "Create", v4 "Certify" |
| Cancel | Button (`1219`, `btnIssueCancel`) | Also Esc and the close button. Closes the dialog; nothing is recorded |

Labels are `IDC_STATIC` (no AutomationId). The check box and radio texts, the "Delivery" group, "State:" and "Description of operations:" are the same in every release.

### Fee

| Item | Fee |
| --- | --- |
| Additional insured | 50.00 |
| Waiver of subrogation | 25.00 |
| Mail delivery | 10.00 |
| Email delivery | 0.00 |

The fee is the sum of the ticked items; a plain emailed certificate is free. Money is shown as `#,##0.00`.

- **Preview fee** computes the fee from the current state of the check boxes and the delivery radio buttons and shows "Fee: \<amount>". It does not validate anything (it works with every field empty).
- The fee text does **not** update by itself when a box is ticked: it changes only on Preview fee or Issue. **Issue** sets the fee text first, then validates, so after a refused Issue the fee text shows the fee of the inputs as they are.
- The saved certificate's `fee` is the fee for its inputs, the same amount the preview shows.

Worked examples:

| Inputs | Fee shown | `fee` in the record |
| --- | --- | --- |
| Email, nothing ticked | Fee: 0.00 | 0 |
| Additional insured | Fee: 50.00 | 50 |
| Waiver | Fee: 25.00 | 25 |
| Mail | Fee: 10.00 | 10 |
| Additional insured + waiver (Email) | Fee: 75.00 | 75 |
| Additional insured + Mail | Fee: 60.00 | 60 |
| Waiver + Mail | Fee: 35.00 | 35 |
| Additional insured + waiver + Mail | Fee: 85.00 | 85 |
| Workers Comp or Property, waiver + Mail (additional insured is disabled) | Fee: 35.00 | 35 |

### Validation

Validation runs when **Issue** is pressed. Only the **first** problem is shown, in the error line under the form, in this order; the dialog stays open and nothing is written. Fix it and press Issue again to see the next one.

| # | Field | Rule | Message |
| --- | --- | --- | --- |
| 1 | Policy | Active policies only (the dialog cannot be opened for others) | Only active policies can have certificates. |
| 2 | Certificate holder | Required after trimming | Enter the certificate holder. |
| 3 | Certificate holder | At most 60 characters after trimming (60 passes, 61 fails) | The certificate holder is longer than 60 characters. |
| 4 | Address | Required after trimming | Enter the holder's address. |
| 5 | City | Required after trimming | Enter the holder's city. |
| 6 | State | A state from the list, not "Choose..." | Choose the holder's state. |
| 7 | ZIP code | After trimming, exactly 5 digits: "62701" passes; "6270", "627011", "6270a", "" fail | The ZIP code must be 5 digits. |
| 8 | Additional insured | General Liability and Commercial Auto only (the box is disabled for other lines) | Additional insured is not available for \<line>. |
| 9 | Effective date | A valid date (the picker always holds one) | Choose the certificate's effective date. |
| 10 | Effective date | Not before today (2026-11-03 passes, 2026-11-02 fails) | The certificate can't start before today. |
| 11 | Effective date | Not before the policy's effective date | The certificate can't start before the policy does. |
| 12 | Effective date | Not after the policy's expiry date; **the expiry date itself passes** | The certificate can't start after the policy expires (\<expiry>). e.g. "(2026-11-30)" |
| 13 | Email address | With Email delivery: required after trimming | Enter the email address to send the certificate to. |
| 14 | Email address | With Email delivery: an "@" that is not the first character, a "." somewhere after the "@", not ending with ".", no spaces | Enter a valid email address. |
| 15 | Description of operations | At most 200 characters after trimming (200 passes, 201 fails) | The description of operations is longer than 200 characters. |

Notes:

- Rules 1, 8 and 9 cannot be broken through the UI (the controls prevent it); they are listed for completeness.
- Rule 11 can only be reached when today is before a policy's start: with the seed and today 2026-11-03 every active policy has already started (HMB-3007 starts today), so rule 10 fires first. Launch with `--today 2026-06-01` and issue on HMB-3003 (starts 2026-07-01) dated 2026-06-15 to see it; 2026-07-01 passes.
- Boundary dates per policy (today 2026-11-03): HMB-3008 expires 2026-11-30, so 2026-11-30 passes and 2026-12-01 fails; HMB-3001 expires 2026-12-31 (2027-01-01 fails); HMB-3007 starts today, so 2026-11-03 passes.
- The date picker has no minimum or maximum, so out-of-range dates can be chosen and are caught on Issue.
- Email examples: "nobody", "@example.com", "a@b", "a@b.", "a b@c.d" fail; "permits@springfield.example" passes. With Mail delivery the Email address is not checked at all.
- The 60- and 200-character limits count the UTF-8 bytes of the trimmed text; use plain ASCII test data at the boundaries.

### Issuing

When Issue is pressed and nothing is wrong:

1. The certificate gets its number: `COI-<policy digits>-<NNN>`, where NNN is one more than the number of certificates the policy already has, **voided ones included**. After a reset: HMB-3001 → COI-3001-002 (it has COI-3001-001); HMB-3002 → COI-3002-002 (its COI-3002-001 is voided); every other policy → COI-300N-001. Voiding never frees a number.
2. It is saved with trimmed texts, `delivery` "Email" or "Mail", `email` "" for Mail, `fee`, `status` "Issued", `issued_by` = the signed-in user, `issued_at` = today + the local time ("2026-11-03T14:05:09"), `voided_by` and `voided_at` empty.
3. Activity `certificate_issued`, subject = the policy, detail "COI-3001-002 to City of Springfield, fee 75.00".
4. The dialog closes, the policy list is refreshed (the Certificates column of the policy goes up by one) with the policy still selected, and status part 1 reads "Issued COI-3001-002.".

## Certificates dialog

An owned modal `#32770` dialog opened by View certificates..., Certificate > View..., Ctrl+L or a double-click on a policy row; it works for a policy of any status. In UI Automation it is a child window of the main window. Title "Certificates - HMB-3001" (v2/v3 "Certificate history - HMB-3001", v4 "HMB-3001 certificates"). Client size 640 × 354.

| Element | Control (AutomationId v1, key) | Behaviour |
| --- | --- | --- |
| Header | Text (`1301`, `lblCertsFor`) | "HMB-3001 · Okafor & Sons, LLC" (UIA Name drops the "&"). Also used for the void messages below |
| Certificate list | List view, report view (`1302`, `lvCertificates`) | Every certificate of the policy, Issued and Voided, in issue order. Columns Certificate, Holder, Effective, Fee (right-aligned, `0.00`), Status |
| Void certificate | Button (`1303`, `btnVoid`) | Voids the selected certificate after a confirmation. v2/v3 "Cancel certificate", v4 "Withdraw" |
| Close | Button (`1304`, `btnCertsClose`) | The default button; also Enter and Esc. Closes the dialog |

Rows are ListItems named by the certificate number, with the cells as children. Seed: HMB-3001 has "COI-3001-001, City of Springfield, 2026-10-01, 50.00, Issued"; HMB-3002 has "COI-3002-001, Harbor Freight Terminal, 2026-09-15, 10.00, Voided"; the others have none (empty list).

### Void

| Situation | Result |
| --- | --- |
| No certificate selected | The header reads "Select a certificate first."; no message box |
| A certificate selected | Message box titled "Void certificate": "Void certificate COI-3001-001? This can't be undone." with Yes and No (No is the default) |
| No | Nothing changes |
| Yes, certificate Issued | Its Status cell reads "Voided", the header reads "Certificate COI-3001-001 voided.", the record has `status` Voided, `voided_by` = the user, `voided_at` = today + local time; activity `certificate_voided`, subject the policy, detail "COI-3001-001" |
| Yes, certificate already Voided | Message box titled "Void certificate": "Certificate COI-3002-001 is already Voided." with OK; nothing changes |

When the dialog closes the policy list is refreshed with the policy still selected, so its Certificates count drops after a void (HMB-3001: 1 → 0). The message box texts and titles are the same in every release.

## Export

Export log... (the button, File > Export log... or Ctrl+E) exports **every certificate in the record**, whatever the list's filters, in record order.

- The Windows common Save dialog opens (a child of the main window in UI Automation), titled "Export the certificate log", file name `certificates-2026-11-03.csv` (from today), types "CSV files (*.csv)" and "All files (*.*)", default extension csv, folder `--export-dir` (else Documents). Replacing an existing file asks for confirmation (Windows' own prompt).
- Cancel writes nothing and logs nothing; status "Export canceled.".
- Save writes UTF-8 (no BOM), CRLF line ends, header `Certificate,Policy,Insured,Holder,City,State,Effective,Fee,Status`, then one line per certificate. The fee is written as `50.00`. A cell with a comma, a quote, CR or LF is wrapped in quotes, with quotes doubled: `Okafor & Sons, LLC` → `"Okafor & Sons, LLC"`; `Smith "Jo"` → `"Smith ""Jo"""`.
- Status "Exported 2 certificates to C:\temp\certificates.csv." (the full path; the word is "certificates" whatever the count). Activity `certificates_exported` "2 certificates to C:\temp\certificates.csv".

Seed export:

```text
Certificate,Policy,Insured,Holder,City,State,Effective,Fee,Status
COI-3001-001,HMB-3001,"Okafor & Sons, LLC",City of Springfield,Springfield,IL,2026-10-01,50.00,Issued
COI-3002-001,HMB-3002,Bello Courier Inc.,Harbor Freight Terminal,Seattle,WA,2026-09-15,10.00,Voided
```

## Business rules summary

| Rule | Value |
| --- | --- |
| Who gets a certificate | **Active** policies only (not Expired or Cancelled): Issue is disabled for the others |
| Holder | Required, at most 60 characters; address and city required; a state from the list; a 5-digit ZIP code |
| Effective date | From today, from the policy's start, and **up to and including** the policy's expiry date |
| Additional insured | General Liability and Commercial Auto only; 50.00 |
| Waiver of subrogation | 25.00 |
| Delivery | Email (needs a valid address) or Mail (10.00, no address) |
| Fee | The sum of the above; a plain emailed certificate is free |
| Number | `COI-<policy digits>-<NNN>`, counting every certificate of the policy, e.g. `COI-3001-002` |
| Void | Issued certificates only, after a Yes in the confirmation box |

Certificate status changes:

```mermaid
stateDiagram-v2
    [*] --> Issued: Issue (valid request, Active policy)
    Issued --> Voided: Void certificate + Yes
    Voided --> Voided: Void + Yes is refused ("is already Voided.")
    Voided --> [*]
```

## Seed data (after `--reset`)

The seed does not move with `--today`: policy terms and seed certificates have fixed dates.

| Policy | Insured | Line | Status | Effective to expiry | Limits | Certificates column |
| --- | --- | --- | --- | --- | --- | --- |
| HMB-3001 | Okafor & Sons, LLC | General Liability | Active | 2026-01-01 to 2026-12-31 | 1,000,000 / 2,000,000 | 1 |
| HMB-3002 | Bello Courier Inc. | Commercial Auto | Active | 2026-03-15 to 2027-03-14 | 1,000,000 CSL | 0 |
| HMB-3003 | Novak Construction | Workers Comp | Active | 2026-07-01 to 2027-06-30 | 500,000 EL | 0 |
| HMB-3004 | Raman Bakery | Property | Active | 2026-02-01 to 2027-01-31 | 750,000 | 0 |
| HMB-3005 | Whitfield Design | General Liability | Expired | 2025-01-01 to 2025-12-31 | 1,000,000 / 2,000,000 | 0 |
| HMB-3006 | Kim Family Farms | Commercial Auto | Cancelled | 2026-01-10 to 2027-01-09 | 500,000 CSL | 0 |
| HMB-3007 | Ortega Landscaping | General Liability | Active | 2026-11-03 to 2027-11-02 (starts today) | 1,000,000 / 2,000,000 | 0 |
| HMB-3008 | Becker Plumbing, Ltd. | Commercial Auto | Active | 2025-12-01 to 2026-11-30 (expires in 27 days) | 1,000,000 CSL | 0 |

The Expires column of the list shows the expiry date (e.g. 2026-12-31).

| Certificate | Policy | Holder, address | Effective | Extras, delivery | Fee | Status | Issued, voided |
| --- | --- | --- | --- | --- | --- | --- | --- |
| COI-3001-001 | HMB-3001 | City of Springfield, 100 Main Street, Springfield, IL 62701 | 2026-10-01 | Additional insured; Email permits@springfield.example; operations "Sidewalk repairs under permit 2026-118." | 50 | Issued | agent, 2026-10-01T10:15:00 |
| COI-3002-001 | HMB-3002 | Harbor Freight Terminal, 9 Dock Road, Seattle, WA 98104 | 2026-09-15 | Mail | 10 | Voided | agent, 2026-09-15T14:02:00; voided by agent 2026-09-20T09:00:00 |

Handy issue data (used by the reference suite): holder "City of Springfield", address "100 Main Street", city "Springfield", state IL, ZIP 62701, email "permits@springfield.example".

## System of record: data\certdesk.json

The store lives in the `--data` folder (default `certificate-desk\data`). It is written after every change through a temporary file that replaces the old one, so a reader never sees half a file (if a read fails mid-swap, retry it). It is created with the seed when it is missing, unreadable or holds no policies; `--reset` overwrites it with the seed. Without `--reset` the existing record is kept and new activity is appended.

```json
{
  "version": 1,
  "today": "2026-11-03",
  "policies": [ {"number": "HMB-3001", "insured": "Okafor & Sons, LLC", "line": "General Liability", "status": "Active",
                 "effective": "2026-01-01", "expiry": "2026-12-31", "limits": "1,000,000 / 2,000,000"} ],
  "certificates": [ {"number": "COI-3001-001", "policy": "HMB-3001", "...": "..."} ],
  "activity": [ {"seq": 1, "at": "2026-11-03T09:41:07", "user": "system", "kind": "reset", "subject": null,
                 "detail": "Seed data: policies HMB-3001 to HMB-3008"} ]
}
```

Policy fields: `number`, `insured`, `line`, `status` (Active, Expired, Cancelled), `effective`, `expiry`, `limits`.

Certificate fields, in order: `number`, `policy`, `holder`, `address`, `city`, `state`, `zip`, `operations`, `effective` (yyyy-MM-dd), `additional_insured`, `waiver` (booleans), `delivery` (Email, Mail), `email` ("" for Mail), `fee` (a number: 75, 10, 0), `status` (Issued, Voided), `issued_by`, `issued_at`, `voided_by`, `voided_at` (`yyyy-MM-ddThh:mm:ss`: today's fixed date with the local clock time; "" until voided).

Activity rows have `seq` (1, 2, 3… from a reset), `at` (today's fixed date with the local time), `user`, `kind`, `subject` (the policy number, or null) and `detail`.

| Kind | User | Subject | Detail (example) | Written when |
| --- | --- | --- | --- | --- |
| `reset` | system | null | Seed data: policies HMB-3001 to HMB-3008 | `--reset`, or a launch with no usable record |
| `launch` | system | null | release v1, seed 1234567, drift 0 s | Every launch (the seed is `--release-seed`, else a random one; drift in seconds) |
| `drift` | system | null | generation 1 | Each live-drift renumbering |
| `sign_in_failed` | the typed user name (trimmed) | null | attempt 1 of 3 | Wrong password |
| `sign_in` | user | null | (empty) | Successful sign-in |
| `sign_out` | user | null | (empty) | File > Sign out |
| `certificate_issued` | user | HMB-3001 | COI-3001-002 to City of Springfield, fee 75.00 | A certificate is issued |
| `certificate_voided` | user | HMB-3001 | COI-3001-001 | A certificate is voided |
| `certificates_exported` | user | null | 2 certificates to C:\temp\certificates.csv | Export saved |

After `--reset` and a sign-in the log holds exactly: 1 `reset`, 2 `launch`, 3 `sign_in`.

### Verifying a run

| To prove | Check in certdesk.json |
| --- | --- |
| A certificate was issued | `certificates[]` has the number with every field and the fee, status Issued, issued_by; activity `certificate_issued` with subject and detail |
| A refused issue wrote nothing | `certificates` and `activity` are unchanged |
| A certificate was voided | `status` Voided, `voided_by`, `voided_at`; activity `certificate_voided` |
| A void was answered No | `status` still Issued; no `certificate_voided` row |
| An export ran | The CSV file itself, and activity `certificates_exported` |
| Sign-in attempts | `sign_in_failed` rows with "attempt N of 3"; `sign_in` with the user |

## Test hooks: launch options

Every option except `--reset`, `--help`, `--self-test`, `--locator-map` and `--out` also has an environment variable; the command line wins and an empty variable is ignored. Values can be given as `--option value` or `--option=value`.

| Option | Variable | Default | Purpose |
| --- | --- | --- | --- |
| `--reset` | — | off | Start from the seed data (policies HMB-3001 to HMB-3008, two certificates) and a new activity log |
| `--today YYYY-MM-DD` | `CERTDESK_TODAY` | 2026-11-03 | Fixed "today" for validation, the default effective date, record times, the export file name and the About box |
| `--data DIR` | `CERTDESK_DATA` | `certificate-desk\data` | Folder for certdesk.json and locator-map.json (created if missing) |
| `--release v1…v4` | `CERTDESK_RELEASE` | v1 | UI release |
| `--release-seed N` | `CERTDESK_RELEASE_SEED` | random | 0 to 2147483647: makes v3/v4 (and drift) control IDs repeatable |
| `--drift N` | `CERTDESK_DRIFT_SECONDS` | 0 | Give every control a new ID every N seconds from launch (0 = off, else 2–300) |
| `--password TEXT` | `CERTDESK_PASSWORD` | harbor | Sign-in password; must not be empty |
| `--export-dir DIR` | `CERTDESK_EXPORT_DIR` | Documents | Folder the Save dialog opens in |
| `--defects a,b` | `CERTDESK_DEFECTS` | (none) | Test runs only (used by `tools\defect_matrix.py`); leave it unset |
| `--locator-map R` | — | — | Write release R's locator map as JSON and exit (`certdesk-cli.exe`; with `--out FILE`, else to the console) |
| `--out FILE` | — | — | Output file for `--locator-map` (nothing is printed when it is given) |
| `--self-test` | — | — | Run the built-in checks and exit (0 = all passed) |
| `--help` | — | — | Print the options and exit 0 |

Invalid options stop the program with exit code 2. `certdesk-cli.exe` prints the message to stderr; `CertificateDesk.exe` shows it in a message box titled "Harbor Mutual Certificate Desk". A bad environment variable gives the same message, naming the option.

| Input | Message |
| --- | --- |
| `--release v9` | --release must be one of v1, v2, v3, v4. |
| `--locator-map v5` | --locator-map must be one of v1, v2, v3, v4. |
| `--drift 1` (or `CERTDESK_DRIFT_SECONDS=1`) | --drift must be 0 (off) or from 2 to 300. |
| `--drift 301` | --drift must be a whole number from 0 to 300. |
| `--release-seed -1` | --release-seed must be a whole number from 0 to 2147483647. |
| `--today 03/11/2026`, `--today 2026-02-30` | --today must be a date like 2026-11-03. |
| `--password ""` | --password must not be empty. |
| `--bogus` | Unknown option --bogus. See --help. |
| `--data` (no value) | --data needs a value. |

Use `certdesk-cli.exe` for `--self-test`, `--locator-map` and `--help` so the output reaches the console and the exit code can be awaited. Without one of those actions it prints "Nothing to do here: launch CertificateDesk.exe (see --help)." and exits 2. `CertificateDesk.exe --help` shows the option list in a message box.

## UI releases, live drift and the locator map (self-healing)

The desk does not heal anything itself: it is the application whose locators break, so a framework's healing can be shown and scored. Every control is declared once, in the catalogue in `app\releases.cpp`, with its authored key (`txtHolder`), v1 control ID (1202), class, text and position; the windows create their controls from it, and the release in force decides the control ID, the texts, the labels, the positions and (v4) the class. The rules live only in `app\releases.json` (copied to `app\bin`). Behaviour, data, messages, message boxes, status texts, list columns and the record never change.

| Locator | v1 Baseline | v2 Redesign | v3 Dynamic | v4 Structural |
| --- | --- | --- | --- | --- |
| Control ID = AutomationId | As authored, e.g. `1202` | Renumbered: 5000 + (ID − 1000) × 7, e.g. `6414` | Random 2000–29999, new on every launch (repeatable with `--release-seed`) | As v3 (the same seed gives the same IDs as v3) |
| Window titles | Harbor Mutual Certificate Desk 1.0; Sign in - Harbor Mutual Certificate Desk; Issue certificate - HMB-3001; Certificates - HMB-3001 | Certificate Desk 1.1 - Harbor Mutual; Harbor Mutual - Log in; New certificate - HMB-3001; Certificate history - HMB-3001 | As v2 | Harbor Mutual Certificate Desk 2.0; Certificate Desk 2.0 - Sign in; Certificate for HMB-3001; HMB-3001 certificates |
| Button, check box and menu texts | As authored | Reworded (list 1) | As v2 | Reworded differently (list 2) |
| Field labels, so the Names of edits, lists and the date picker | As authored | Unchanged | Unchanged | Reworded (list 3) |
| Layout | As authored | Two pairs swapped: City ↔ ZIP code, Certificate holder ↔ Address | As v2 | As v2, plus User name ↔ Password |
| Control types | As authored | Unchanged | Unchanged | Find, Preview fee and Export log become SysLink hyperlinks |
| Messages, status texts, message boxes, list columns, data | Stable | Stable | Stable | Stable |

1. **v2/v3 texts:** Sign in → Log in; Find → Search; Active policies only → Hide inactive policies; Issue certificate... → New certificate...; View certificates... → Certificate history...; Export log... → Export to CSV...; Preview fee → Calculate fee; Issue → Create; Void certificate → Cancel certificate. Menus: Export log... → Export to CSV...; Issue... → New...; View... → History.... Unchanged: Cancel, Close, the two issue check boxes, Email, Mail (10.00), the Delivery group, Sign out, Exit, Refresh, About Certificate Desk.
2. **v4 texts:** Sign in → Continue; Find → Look up; Active policies only → In-force only; Issue certificate... → Certify...; View certificates... → Certificates on file...; Export log... → Download log...; Preview fee → Quote fee; Issue → Certify; Void certificate → Withdraw. Menus: Export log... → Download log...; Issue... → Certify...; View... → On file....
3. **v4 labels:** User name: → Agent ID:; Password: → Passphrase:; Search: → Find policy:; Certificate holder: → Holder name:; Address: → Street address:; City: → Town:; ZIP code: → Postal code:; Effective date: → Valid from:; Email address: → Send to:. Not reworded: Line:, State:, Description of operations:.

**v4 SysLinks:** Find ("Look up"), Preview fee ("Quote fee") and Export log ("Download log..."). In UI Automation each is a Pane that carries the AutomationId, holding a Hyperlink child (no AutomationId) with the link text: click or invoke the Hyperlink. The Export link opens the Save dialog, so click it with the mouse.

**Swaps move controls only:** a swapped field moves with its label, and creation (tab) order is unchanged, so the Names that come from labels stay correct and name-based locators survive, while position-based healing picks the wrong field. In v2–v4 the Issue dialog shows, from the top: Address, Certificate holder, ZIP code, State, City; typing the city "into the fifth box" puts it into City but typing it "into the third box" puts it into ZIP code, which validation then refuses ("The ZIP code must be 5 digits.") or `certdesk.json` stores in the wrong field. In v4 the sign-in dialog shows Passphrase above Agent ID.

### v1 and v2 control IDs

| Window | Key | v1 | v2 |  | Window | Key | v1 | v2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Sign-in | txtUser | 1101 | 5707 | | Issue | txtHolder | 1202 | 6414 |
| Sign-in | txtPassword | 1102 | 5714 | | Issue | txtAddress | 1203 | 6421 |
| Sign-in | lblSignInError | 1103 | 5721 | | Issue | txtCity | 1204 | 6428 |
| Sign-in | btnSignIn | 1104 | 5728 | | Issue | cboState | 1205 | 6435 |
| Sign-in | btnSignInCancel | 1105 | 5735 | | Issue | txtZip | 1206 | 6442 |
| Main | txtSearch | 1001 | 5007 | | Issue | chkAdditionalInsured | 1207 | 6449 |
| Main | btnFind | 1002 | 5014 | | Issue | chkWaiver | 1208 | 6456 |
| Main | cboLine | 1003 | 5021 | | Issue | txtOperations | 1209 | 6463 |
| Main | chkActiveOnly | 1004 | 5028 | | Issue | dtpEffective | 1210 | 6470 |
| Main | lvPolicies | 1010 | 5070 | | Issue | grpDelivery | 1211 | 6477 |
| Main | btnIssue | 1020 | 5140 | | Issue | rbEmail | 1212 | 6484 |
| Main | btnView | 1021 | 5147 | | Issue | rbMail | 1213 | 6491 |
| Main | btnExport | 1022 | 5154 | | Issue | txtEmail | 1214 | 6498 |
| Main | sbMain | 1030 | 5210 | | Issue | btnPreview | 1215 | 6505 |
| Certificates | lblCertsFor | 1301 | 7107 | | Issue | lblFee | 1216 | 6512 |
| Certificates | lvCertificates | 1302 | 7114 | | Issue | lblIssueError | 1217 | 6519 |
| Certificates | btnVoid | 1303 | 7121 | | Issue | btnIssueOk | 1218 | 6526 |
| Certificates | btnCertsClose | 1304 | 7128 | | Issue | btnIssueCancel | 1219 | 6533 |
| | | | | | Issue | lblPolicyInfo | 1201 | 6407 |

### Which release for which kind of healing

| Kind of healing | Use | Why |
| --- | --- | --- |
| Design-time: the tool repairs the saved script once | v2 | Renumbering is fixed, so a repaired locator keeps working on every later launch |
| Run-time: the tool finds the element live, script unchanged | v3 | IDs change on every launch; `--release-seed` makes a failing run repeatable |
| Run-time, hardest | v4 | Labels, texts, positions and control types change too |
| Run-time, mid-session | `--drift N` | Every control ID changes again every N seconds while the script runs, from launch (sign-in included) |

### Choosing a release

1. `--release v2` (or `CERTDESK_RELEASE=v2`) when launching. There is no switch inside the app.
2. Status bar part 4 shows "Release v2"; the `launch` activity row says "release v2, …"; the About box says "Version 1.0, UI release v2".
3. `--release-seed N` fixes v3/v4 random IDs: the same seed gives the same IDs on every launch and in `--locator-map`.

### Live drift

- `--drift N` (2–300 s) starts a timer when the main window is created, before the sign-in dialog opens, so the sign-in dialog is renumbered too and `drift` rows can appear before `sign_in`. Every N seconds every control of every open window (sign-in, main, and an open Issue or Certificates dialog) gets a new random control ID, the first drift included on v1 and v2. Texts, labels, layout and behaviour do not change; menu items are not affected.
- Signals: the `launch` row says "drift 10 s"; each drift logs `drift` "generation N" (user system) and rewrites `data\locator-map.json` with `"scheme": "random"` and `"generation": N`. Status bar part 4 still reads "Release v1".
- Dialogs opened later get the current generation's IDs.

### Locator map (scoring heals)

- `app\bin\certdesk-cli.exe --locator-map v2 [--out map.json]` writes release v2's map and exits 0; add `--release-seed N` for v3/v4 to get the IDs a launch with the same seed will use.
- The running app writes this launch's map to `data\locator-map.json` at launch and after every drift. For v3/v4 without a seed it is the only place the actual IDs are known (its `seed` is the one the launch picked, also shown in the `launch` row).
- Top level: `release`, `scheme` (authored, renamed, random), `seed`, `generation` (0 before any drift), `description`, `windows`, `menu`, `notes`.
- `windows`: `signin` (5 controls), `main` (9), `issue` (19), `certs` (4), 37 in all, each with `title` (the release's title; `{policy}` stands for the policy number) and `controls` keyed by the authored key, each with `automation_id` (string), `class_name` (Edit, Button, ComboBox, SysListView32, SysDateTimePick32, msctls_statusbar32, Static, SysLink), `control_type` (as UI Automation reports it: Edit, Button, CheckBox, RadioButton, Group, ComboBox, List, Pane, StatusBar, Text), `name` (the expected UIA Name, null for unnamed statics, lists and the status bar) and `swapped_with` (null or the partner's key). Labels are not in the map: they have no AutomationId.
- `menu`: for File, Certificate and Help, each authored item (without accelerator text) mapped to the release's Name, e.g. v4 `"Issue...": "Certify..."`.
- The map is ground truth for scoring. A framework under test must not read it to heal.

### Locators that survive

| Strategy | v1 | v2 | v3 | v4 | Live drift |
| --- | --- | --- | --- | --- | --- |
| AutomationId (control ID), absolute path | Yes | No | No | No | No |
| ControlType + Name of a field (from its label) | Yes | Yes | Yes | No: needs synonym or semantic matching (Line:, State:, Description of operations: survive) | Yes |
| ControlType + Name of a button, check box or menu item | Yes | With v2 wording | With v2 wording | No: wording, and for three buttons the control type, change | Yes, at that release's wording |
| Position in the window | Yes | No for swapped fields | No for swapped fields | No | Yes |
| Messages, status texts, message boxes, list columns and cells | Yes | Yes | Yes | Yes | Yes |

## The baseline suite

`certificate-desk\tests\` holds 18 pytest tests built on screen objects in `certificate-desk\screens\` (pywinauto, backend `uia`). They use the v1 AutomationIds (control IDs) the way a recorded suite would, launch a fresh app per test with `--reset` and temporary `--data` and `--export-dir` folders, and check outcomes in `certdesk.json`. They pass on v1 and fail at their first locator on v2–v4 (`pytest --release v2`): that failure is the starting point self-healing is measured from. The suite moves the mouse and types, so it needs an unlocked desktop and no other GUI suite running on it.

## Desktop automation notes and traps

- **Use native UIA3.** pywinauto (`uia`), WinAppDriver, the Appium "Windows" driver, FlaUI (UIA3) and Inspect.exe see a Win32 control's control ID as its AutomationId.
- **AutomationId is the control ID**, a number as text ("1202"). Labels are `IDC_STATIC` (-1): they have no AutomationId at all. Windows (main, dialogs, message boxes) are found by title.
- **A field's Name is the label created before it**, with the "&" mnemonic removed ("Certificate holder:", "ZIP code:"). Buttons, check boxes and radio buttons are named by their own text without "&" ("Additional insured (50.00)", "Mail (10.00)").
- **Static texts drop "&" in their Name:** "Okafor & Sons, LLC" in the Issue dialog's policy line or the Certificates header reads "Okafor  Sons, LLC" (two spaces). List view cells keep it. Compare static texts with the "&" removed.
- **An empty static borrows the Name of the static before it:** the empty error line in the Issue dialog reads "Fee: 0.00" (or the current fee text) until there is an error, and the empty sign-in error line may read like the text before it. Read a message only after the action, wait for the exact text you expect, and treat a borrowed text as empty.
- **Window tree:** the sign-in dialog is top-level (it opens before the main window is shown, and again after File > Sign out). The Issue certificate and Certificates dialogs, the Save dialog and message boxes are children of their owner in the UI Automation tree: look for "Issue certificate - HMB-3001" under the main window and for the "Void certificate" box under the Certificates dialog, not among the top-level windows.
- **Invoke blocks on modal windows:** invoking a button that opens a dialog or a message box (Issue certificate..., View certificates..., Export log..., Void certificate) through the UIA Invoke pattern (BM_CLICK) does not return until it closes. Click with the mouse or use the accelerator, then wait for the window. Invoke is fine for Find, Preview fee, Issue, Cancel, Close and Sign in.
- **Message boxes** are standard `#32770` dialogs: "Void certificate" (Yes / No, or OK), "About Certificate Desk" (OK). The message is a Text element; the buttons are Buttons named "Yes", "No", "OK".
- **The Save dialog** is the Windows common dialog titled "Export the certificate log": type the full path into the "File name:" Edit (AutomationId 1001) and press Enter or Save; wait for the dialog to disappear.
- **Drop-down lists** (Line, State): a selection set through UI Automation sends no `CBN_SELCHANGE`, so the app does not react to it (the Line filter is not applied). Choose with the keyboard, State included: focus, Home, then Down until the Value matches.
- **Date picker:** a Pane (class `SysDateTimePick32`) whose Value is the date (yyyy-MM-dd) and whose Name comes from its label. Focus it, press Left three times to reach the year, then type the year, Right, the month, Right, the day; wait for the Value.
- **Check boxes and radio buttons:** click them with the mouse (or Toggle / SelectionItem patterns) and wait for the state; the Email address box is enabled again only after Email is selected.
- **List views:** rows are ListItems named by their first column (policy or certificate number); the cells are the item's children. Find a row by its name, not by index (filters hide rows), and select it with the SelectionItem pattern; wait until it is selected before pressing Issue or View (they enable on the selection).
- **Status bar:** a StatusBar whose four parts are its children; each part's Name is its text.
- **Menu:** a classic Win32 menu bar (MenuBar "Application"). Click the top item ("File"), then find the item in the open popup, a "Menu" element named after the menu under the main window. Item Names leave out the accelerator text ("Export log...", not "Export log...\tCtrl+E"). Accelerators (Ctrl+E, Ctrl+I, Ctrl+L, F5, F1) work while the main window has the focus.
- **SysLink (v4):** a Pane that carries the AutomationId, holding a Hyperlink child with no AutomationId; click or invoke the Hyperlink.
- **Waits:** wait for states, not time: a window that appears or closes, a button that becomes enabled, a status text ("Issued COI-3001-002."), a row in `certdesk.json`.

### Recommended locator per element kind

| Element kind | Locator | Notes |
| --- | --- | --- |
| Main window | Top-level window of process CertificateDesk.exe, title /Certificate Desk/ | Title changes per release; hidden until sign-in |
| Sign-in dialog | Top-level window of the process, title /Sign in\|Log in/ | v4 "Certificate Desk 2.0 - Sign in" |
| Issue / Certificates dialogs | Window under the main window whose title contains the policy number | /^(Issue certificate\|New certificate) - HMB-3001$/ or "Certificate for HMB-3001"; /^(Certificates\|Certificate history) - HMB-3001$/ or "HMB-3001 certificates" |
| Message boxes, Save dialog | Window under its owner by title | "Void certificate", "About Certificate Desk", "Export the certificate log" |
| Edits, drop-down lists, date picker | ControlType + Name (label text with colon) inside the window | v4 needs the list 3 wording; v1/v2 also by AutomationId |
| Check boxes, radio buttons | ControlType + Name (own text) | Issue dialog ones never change; Active policies only does (lists 1 and 2) |
| Buttons | ControlType Button + Name (regex over the release wordings) | In v4 three are Hyperlinks inside a Pane |
| Menu items | MenuItem + Name in the open popup, or the accelerator | No AutomationId |
| Status texts | Children of the StatusBar by index 1–4 | Name = current text |
| Outputs (fee, error line, header) | AutomationId on v1/v2; on v3/v4 the Text whose Name starts with "Fee:", or the expected message | An empty error line borrows "Fee: …" |
| List rows | ListItem by Name (the number) inside the List | Cells are children |

## Automation guidance and companion files

Two CSV files turn this knowledge base into a requirements baseline and an automation-ready test suite; every acceptance criterion is covered by at least one test case.

| File (in `certificate-desk/docs/`) | Content | Size |
| --- | --- | --- |
| `certificate-desk-requirements.csv` | 26 user stories (REQ-01 to REQ-26) in 8 epics, one row per acceptance criterion in Given/When/Then form | 139 acceptance criteria |
| `certificate-desk-test-cases.csv` | Test cases traced to requirement and AC ids, with type, priority, level (UI, UI+Data, Data, CLI, UI+CLI), preconditions, data, steps, expected result, UI Automation locators, the certdesk.json check, wait strategy, releases and tags | 174 test cases: 98 happy path, 28 negative, 33 edge, 15 boundary |

Locator notation in the test cases: `Edit 'Certificate holder:'` means ControlType Edit with UIA Name "Certificate holder:"; `[id 1202 / 6414]` gives the v1 / v2 AutomationIds (control IDs); `Button /^(Issue certificate...|New certificate...|Certify...)$/` matches the v1, v2/v3 and v4 wordings.

### Writing scripts that survive every release

1. Start each test from a known state: launch with `--reset` and an explicit `--release`, `--today` if dates matter, `--data` and `--export-dir` with temporary folders to keep runs apart.
2. Find the main window by process, the sign-in dialog as a top-level window of the process, other dialogs under their owner by title pattern, and controls by ControlType + Name inside their window.
3. Use AutomationIds only for v1 and v2. For v3 use Names; for v4 add the v4 wordings or semantic matching, and click the Hyperlink inside a SysLink.
4. Open modal dialogs and message boxes with a mouse click or an accelerator, never a synchronous Invoke.
5. Choose drop-down list items with the keyboard; type dates into the picker field by field.
6. Wait for states: a window that appears or closes, an enabled button, a status text, the expected message.
7. Verify outcomes in `data\certdesk.json` (certificates, activity), not only on screen.
8. Score heals against `--locator-map` (with the same `--release-seed`) or `data\locator-map.json`; never let the framework read them.
