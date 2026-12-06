# Harbor Mutual Certificate Desk (system under test)

A native **Win32** desktop app for showing **desktop test automation, test-script generation and self-healing** on
the oldest kind of Windows UI: C++ on the raw Win32 API, with no MFC, ATL, .NET or framework of any kind. Agents of the
fictitious insurer Harbor Mutual use it to issue and void **certificates of insurance** for business policies. It has
no LLM, no server and no image.

It completes the Windows set: [Policy Desk](../policy-desk) (WinForms), [Fleet Desk](../fleet-desk) (WPF) and
[Claims Workbench](../claims-workbench) (Electron). Everything it does is recorded in a system of record
(`data\certdesk.json`), so a test can check the outcome in the record and not only on the screen.

| Window | What it exercises |
|---|---|
| Sign-in (a modal `#32770` dialog) | Edits, a password edit, an error static, a default button, lockout after 3 wrong passwords |
| Main window | A Win32 **menu bar** with accelerators (Ctrl+E, Ctrl+I, Ctrl+L, F5, F1), a search edit, a drop-down list, a check box, a **report-view list view** (`SysListView32`), buttons and a 4-part **status bar** |
| Issue certificate (an owned modal dialog) | Edits, a drop-down list, check boxes (one disabled for some lines), a multi-line edit, a **date picker** (`SysDateTimePick32`), a group box with radio buttons, a fee preview, validation messages |
| Certificates (an owned modal dialog) | A list view of the policy's certificates, Void with a **native message box** (Yes/No) |
| Export log | The **common Save dialog** (`GetSaveFileName`) |
| About (Help menu) | A native message box |

## Build and run

Needs the Visual Studio C++ build tools (x64 compiler and Windows SDK), found with `vswhere`; a Visual Studio
Developer prompt works too.

```bat
cd certificate-desk
app\build.bat                                         :: app\bin\CertificateDesk.exe and certdesk-cli.exe
app\bin\CertificateDesk.exe --reset                   :: start from the seed data
app\bin\CertificateDesk.exe --release v3 --drift 10   :: UI release v3, every control renumbered every 10 s
app\bin\certdesk-cli.exe --help                       :: the options
```

The build compiles with `/W4 /WX` (warnings are errors) and gives:

- `app\bin\CertificateDesk.exe`: the app.
- `app\bin\certdesk-cli.exe`: the same sources as a console program, for `--self-test` and `--locator-map`.
- `app\bin\releases.json`: the UI release rules both read.

**Sign in:** any user name. The password is `--password`, else `CERTDESK_PASSWORD`, else `harbor`.

## Test hooks: launch options

Every option also has an environment variable; the command line wins. An unknown option or a bad value is refused
with a message and exit code 2.

| Option | Variable | Default | Purpose |
|---|---|---|---|
| `--reset` | | off | Start from the seed data: policies HMB-3001 to HMB-3008 and two certificates |
| `--today YYYY-MM-DD` | `CERTDESK_TODAY` | `2026-11-03` | Fixed "today", so dates, validation and records are reproducible |
| `--data DIR` | `CERTDESK_DATA` | `certificate-desk\data` | The system of record and the live locator map |
| `--release v1…v4` | `CERTDESK_RELEASE` | `v1` | UI release (below) |
| `--release-seed N` | `CERTDESK_RELEASE_SEED` | random | Makes v3/v4 control IDs repeatable |
| `--drift N` | `CERTDESK_DRIFT_SECONDS` | `0` | Give every control a new ID every N seconds (0 = off, else 2–300) |
| `--password TEXT` | `CERTDESK_PASSWORD` | `harbor` | Sign-in password |
| `--export-dir DIR` | `CERTDESK_EXPORT_DIR` | Documents | Folder the Save dialog opens in |
| `--defects a,b` | `CERTDESK_DEFECTS` | (none) | **Test runs only.** A "buggy build": planted defects (below) |
| `--locator-map R [--out F]` | | | Write release R's locator map and exit (`certdesk-cli.exe`) |
| `--self-test` | | | Run the built-in checks and exit, 0 = all passed (`certdesk-cli.exe`) |

## Business rules

| Rule | Value |
|---|---|
| Who gets a certificate | **Active** policies only (not Expired or Cancelled) |
| Holder | Required, at most 60 characters; address and city required; a state from the list; a **5-digit** ZIP code |
| Effective date | From today, from the policy's start, and **up to and including** the policy's expiry date |
| Additional insured | **General Liability and Commercial Auto only** (the check box is disabled for other lines); 50.00 |
| Waiver of subrogation | 25.00 |
| Delivery | Email (needs a valid address) or Mail (10.00, no address) |
| Fee | The sum of the above; a plain emailed certificate is free |
| Number | `COI-<policy digits>-<NNN>`, counting every certificate of the policy, e.g. `COI-3001-002` |
| Void | Issued certificates only, after a Yes in the confirmation box |

Seed policies (a contract: the suite and documents use them):

| Policy | Insured | Line | Status | Term | Certificates |
|---|---|---|---|---|---|
| HMB-3001 | Okafor & Sons, LLC | General Liability | Active | 2026-01-01 to 2026-12-31 | COI-3001-001 Issued (additional insured, 50.00) |
| HMB-3002 | Bello Courier Inc. | Commercial Auto | Active | 2026-03-15 to 2027-03-14 | COI-3002-001 Voided |
| HMB-3003 | Novak Construction | Workers Comp | Active | 2026-07-01 to 2027-06-30 | |
| HMB-3004 | Raman Bakery | Property | Active | 2026-02-01 to 2027-01-31 | |
| HMB-3005 | Whitfield Design | General Liability | Expired | 2025-01-01 to 2025-12-31 | |
| HMB-3006 | Kim Family Farms | Commercial Auto | Cancelled | 2026-01-10 to 2027-01-09 | |
| HMB-3007 | Ortega Landscaping | General Liability | Active | 2026-11-03 to 2027-11-02 (starts today) | |
| HMB-3008 | Becker Plumbing, Ltd. | Commercial Auto | Active | 2025-12-01 to 2026-11-30 (expires in 27 days) | |

## The system of record

`data\certdesk.json` is written atomically after every change: `policies`, `certificates` (every field, the fee,
who issued and voided it and when) and `activity`. Activity kinds: `reset`, `launch`, `drift`, `sign_in`,
`sign_in_failed`, `sign_out`, `certificate_issued`, `certificate_voided`, `certificates_exported`.

## Planted defects

`--defects a,b` or `CERTDESK_DEFECTS=a,b` turns on deliberate bugs, so a suite can show it catches them. They are off
by default, and an unknown name is refused. The app never reveals which defects are on: not on screen, not in the
record, not in the locator map. They live in [`app/domain.hpp`](app/domain.hpp) and the places it lists.

| Defect | What goes wrong | Kind of bug | Caught by |
|---|---|---|---|
| `fee_waiver_ignored` | The preview charges the waiver, the saved certificate doesn't | Screen and record disagree | `test_the_saved_fee_is_the_fee_on_screen` |
| `zip_four_digits` | A 4-digit ZIP code is accepted | Validation | `test_a_four_digit_zip_code_is_refused` |
| `expired_policy_allowed` | An expired policy can get a certificate | Business rule | `test_an_expired_or_cancelled_policy_cant_get_a_certificate` |
| `date_end_exclusive` | A certificate dated on the policy's expiry date is refused | Boundary (off by one) | `test_a_certificate_can_start_on_the_policys_expiry_date` |
| `phantom_void` | Void shows "voided", but the record keeps it Issued | Write reported, not persisted | `test_voiding_a_certificate` |
| `no_lockout` | Sign-in never locks after 3 wrong passwords | Security | `test_three_wrong_passwords_lock_sign_in` |
| `list_not_refreshed` | The policy list's Certificates column isn't updated after issuing | Stale UI | `test_the_policy_list_counts_the_new_certificate` |
| `csv_unquoted` | Export writes fields with commas unquoted, so rows break | Corrupt output | `test_export_writes_every_certificate_as_valid_csv` |
| `email_label_missing` | The Email address label is created after its box, so the box has no Name | Accessibility and locators | `test_every_field_is_named_by_its_label` |

## The baseline test suite

A pytest suite of 18 tests. It drives the app through native UI Automation with
[pywinauto](https://pywinauto.readthedocs.io/) (backend `uia`), uses the v1 AutomationIds (control IDs) the way a
recorded suite would, and checks the outcome in `certdesk.json`. Each test that targets a planted defect is marked
`@pytest.mark.catches("<defect>")`.

```bat
cd certificate-desk
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-test.txt
.venv\Scripts\python -m pytest                      :: builds the app, then 18 tests
.venv\Scripts\python -m pytest --release v2         :: the same suite against v2: it breaks, by design
.venv\Scripts\python tools\defect_matrix.py         :: clean run, then each defect against its tests
.venv\Scripts\ruff check screens tests tools
```

`tools\defect_matrix.py` takes the defect list from the app (`certdesk-cli.exe`), so a new defect without a test
fails it, and exits 0 only when the clean build passes and every defect makes at least one test fail. The suite
moves the mouse and types: it needs an unlocked desktop, and no other GUI suite running on it.

## UI releases, live drift and the locator map: self-healing

Every control is declared once, in the catalogue in [`app/releases.cpp`](app/releases.cpp), with its authored key
(`txtHolder`), v1 control ID (1202), class, text and position; the windows create their controls from it. The release
rules live only in [`app/releases.json`](app/releases.json). Behaviour and data are identical in every release.

| Locator | v1 Baseline | v2 Redesign | v3 Dynamic | v4 Structural |
|---|---|---|---|---|
| Control ID = AutomationId | `1202` | `6414` (renumbered) | random per launch | random per launch |
| Window titles | Harbor Mutual Certificate Desk 1.0 | Certificate Desk 1.1 - Harbor Mutual | as v2 | Harbor Mutual Certificate Desk 2.0 |
| Button, check box and menu texts | Issue certificate..., Find | New certificate..., Search | as v2 | Certify..., Look up |
| Labels, so field Names | Certificate holder: | stable | stable | reworded: Holder name:, Postal code:, Agent ID:… |
| Layout | as written | City ↔ ZIP, Holder ↔ Address | as v2 | as v2, plus User name ↔ Password |
| Control type | Button | stable | stable | Find, Preview fee and Export log become **SysLink** hyperlinks |

- **Swapped fields trap position-based healing:** a field moves with its label, so a heal by position types the city
  into the ZIP box. The record then shows it, or validation refuses the ZIP.
- **Drift** renumbers every control of every open window, dialogs included, and rewrites the locator map.
- **Scoring heals:** `app\bin\certdesk-cli.exe --locator-map v2` (add `--release-seed N` for v3/v4) gives every
  control of every window, keyed by its authored name: AutomationId, class, UI Automation control type, expected
  Name and `swapped_with`, plus the titles and menu texts. The running app writes this launch's map to
  `data\locator-map.json` and rewrites it after every drift. It is ground truth for scoring; a framework under test
  must not use it to heal.

## Win32 automation traps worth knowing

- **AutomationId is the control ID**, a number. Labels are `IDC_STATIC` (-1): they have no AutomationId at all.
- **A field's Name is the label before it**, in creation (z-) order, with the `&` mnemonic removed. A label created
  after its field doesn't name it (that is the `email_label_missing` defect).
- **Static texts drop `&`:** "Okafor & Sons, LLC" in a static's Name reads "Okafor  Sons, LLC". List view cells keep it.
- **An empty static borrows the Name of the static before it:** the empty error line in the Issue dialog reads
  "Fee: 0.00" until there is an error. Wait for the text you expect.
- **Owned dialogs are children of their owner** in the UI Automation tree: look for "Issue certificate - HMB-3001"
  under the main window, not among the top-level windows. The sign-in dialog, shown before the main window, is top-level.
- **Invoke blocks on modal windows:** invoking a button that opens a dialog or a message box (BM_CLICK) waits until
  it closes. Click with the mouse, or use the accelerator.
- **Drop-down lists:** a selection set through UI Automation sends no `CBN_SELCHANGE`, so the app doesn't see it.
  Choose with the keyboard.
- **Date picker:** a Pane whose Value is the date. Focus it and type year, Right, month, Right, day.
- **List views:** rows are ListItems named by their first column; the cells are the item's children. Select an item
  with the SelectionItem pattern.
- **Status bar:** a StatusBar whose parts are children.
- **SysLink (v4):** a Pane that carries the AutomationId, holding an unnamed-ID Hyperlink child to invoke.
- **Menu:** a classic Win32 menu bar (`MenuBar` "Application"); items' Names leave out the accelerator text.

## Generating tests

[`docs/`](docs) holds the inputs a test-script generator, or a test engineer, starts from: a knowledge base,
requirements with acceptance criteria, and test cases with release-proof locators and record checks. Start with
[`docs/certificate-desk-automation-instructions.md`](docs/certificate-desk-automation-instructions.md).
