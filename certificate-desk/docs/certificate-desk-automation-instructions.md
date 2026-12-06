# Harbor Mutual Certificate Desk — Instructions for Building Test Automation

As of 2026-12-06 · Shan Konduru

These instructions are for an AI engine, or a test engineer, that writes and runs automated tests against
**Harbor Mutual Certificate Desk**. Certificate Desk is a native Win32 desktop app (C++ on the raw Win32 API, no
framework) for the fictitious insurer Harbor Mutual: agents issue and void certificates of insurance for business
policies. It uses no real data and no LLM.

Read this page first. It says what to read next, how to start the app, how scripts must be written, and when a
script is done.

All links are relative to this file, which lives in `certificate-desk/docs/`.

---

## 1. Your task

Write automated UI tests for Certificate Desk that:

1. Cover the test cases in [certificate-desk-test-cases.csv](certificate-desk-test-cases.csv). They trace to the
   acceptance criteria in [certificate-desk-requirements.csv](certificate-desk-requirements.csv).
2. Drive the real app through **native UI Automation (UIA3)**.
3. Check every outcome in the **system of record** (`data\certdesk.json`), not only on screen.
4. Follow the patterns of the existing suite in [`../screens/`](../screens) and [`../tests/`](../tests) unless you are
   told to use another stack.

---

## 2. Read in this order

| # | File | What it gives you | How to use it |
|---|---|---|---|
| 1 | This file | Rules, setup, done criteria | Follow it throughout |
| 2 | [certificate-desk-knowledge-base.md](certificate-desk-knowledge-base.md) | The full app description: each window and control, exact texts and messages, fees and dates with worked examples, validation, seed data, the record format, launch options, releases, and Win32 automation traps | The source of truth for behaviour and expected values |
| 3 | [certificate-desk-requirements.csv](certificate-desk-requirements.csv) | 26 requirements and 139 acceptance criteria in Given/When/Then form (columns: Requirement ID, Epic, Feature, User Story, Priority, Page / Endpoint, AC ID, Acceptance Criterion) | What must be true; every test traces to an AC ID |
| 4 | [certificate-desk-test-cases.csv](certificate-desk-test-cases.csv) | 174 test cases: preconditions, data, steps, expected result, locators, record check, wait strategy, releases, tags | What to automate, one script per test case or a group per feature |
| 5 | [../README.md](../README.md) | Build and run, business rules, seed policies, releases, and the short list of Win32 traps | Setup and a quick reference |
| 6 | [../screens/](../screens) | Screen objects (Python, pywinauto, `uia` backend) that already work against this app | Reuse them, or copy their techniques into your stack |
| 7 | [../tests/](../tests) | 18 working tests built on those screen objects | The style to follow: fixtures, waits, record checks |

The test-case CSV has these columns:

`Test Case ID, Title, Requirement ID, AC IDs Covered, Test Type, Priority, Automation Level, Preconditions,
Test Data, Test Steps, Expected Result, Locators (release-proof), Backend Verification, Wait / Sync Strategy,
UI Releases, Tags`

Locator notation in the CSV:

- `Edit 'Certificate holder:'` means ControlType Edit with UIA Name "Certificate holder:".
- `[id 1202 / 6414]` gives the v1 / v2 AutomationIds. On a Win32 control the AutomationId is its control ID, a
  number.
- `Button /^(Issue certificate...|New certificate...|Certify...)$/` matches the v1, v2/v3 and v4 wordings.
- `v4 Pane 'Look up' > Hyperlink` means that in v4 the button is a SysLink: click the Hyperlink inside the Pane.

---

## 3. Set up and start the app

**Requirements:**

- Windows 10 or 11 with an unlocked, interactive desktop: tests click and type. Run one GUI suite at a time.
- Python 3.11 or later for the reference suite.
- The Visual Studio C++ build tools (x64 compiler and Windows SDK) to build the app; a Visual Studio Developer prompt
  works too.

```bat
cd certificate-desk
app\build.bat                                      :: builds app\bin\CertificateDesk.exe and app\bin\certdesk-cli.exe
app\bin\certdesk-cli.exe --self-test               :: "all 11 checks passed", exit 0 (no desktop needed)
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-test.txt
.venv\Scripts\python -m pytest                     :: the reference suite: 18 tests, all must pass
```

**Start every test from a known state.** Launch a fresh app per test:

```bat
app\bin\CertificateDesk.exe --reset --data <temp folder> --export-dir <temp folder> --release v1
```

| Option | Why |
|---|---|
| `--reset` | Seed data: policies HMB-3001 to HMB-3008 and certificates COI-3001-001 (Issued) and COI-3002-001 (Voided) |
| `--data DIR` | A separate system of record per test, so tests never share state |
| `--export-dir DIR` | Where the Save dialog of Export log opens |
| `--release v1` | The UI release under test (v1 is the baseline) |
| `--today YYYY-MM-DD` | Fixed "today", default 2026-11-03; every date in the docs assumes it |
| `--password TEXT` | Only when a test needs another password; default `harbor` |

**Sign in:** any user name, password `harbor`. The sign-in dialog appears first, as a top-level window; the main
window is shown only after a successful sign-in. Close the app (or kill the process) at the end of every test.

---

## 4. Rules for every script

### 4.1 Locating controls

1. Find the sign-in dialog among the process's top-level windows, and the main window by process and title. The
   Issue certificate and Certificates dialogs, the Save dialog and message boxes are **child windows of their owner**
   in the UI Automation tree: search under the main window (and the "Void certificate" box under the Certificates
   dialog), not among the top-level windows.
2. On v1, use the AutomationId (the control ID). Each control's v1 ID is in the test cases (`[id …]`) and in
   [`../screens/`](../screens).
3. Elements with no AutomationId: match them by ControlType + Name inside their parent.
   - Labels (they are `IDC_STATIC`).
   - Menu items (in the open popup, a Menu element named after its menu, e.g. "File").
   - Status bar parts (children of the StatusBar, by position 1–4).
   - List rows (ListItems named by the policy or certificate number; the cells are their children).
   - Message box texts and buttons ("Yes", "No", "OK").
4. Find a list row by its Name, never by its index: filters hide rows.

### 4.2 Acting on controls

| Control | Do | Don't |
|---|---|---|
| Button that opens a modal window (Issue certificate..., View certificates..., Export log..., Void certificate) | Click with the mouse, or use the accelerator (Ctrl+I, Ctrl+L, Ctrl+E) | Use the UIA Invoke pattern: it blocks until the window closes |
| Other buttons (Find, Preview fee, Issue, Cancel, Close, Sign in) | UIA Invoke | — |
| Check boxes, radio buttons | Click (or Toggle / SelectionItem), then wait for the new state | — |
| Drop-down list (Line, State) | Focus it and use the keyboard (Home, then Down until the Value matches) | Select through UI Automation: the app sees no change |
| Text box | UIA Value pattern (SetValue) | — |
| Effective date (date picker) | Focus, press Left 3 times, then type the year, Right, the month, Right, the day; wait for the Value | Expect the Name to be the date: the Value is the date, the Name is the label |
| List row | Select the ListItem by Name (SelectionItem), wait until it is selected | Rely on row index |
| Save dialog | Type the full path in the "File name:" Edit (AutomationId 1001), then press Enter or "Save" | — |
| v4 SysLink (Look up, Quote fee, Download log...) | Click or invoke the Hyperlink child of the Pane; click Download log... with the mouse | Invoke the Pane |

### 4.3 Waiting

Never use fixed sleeps. Wait for a state, with a timeout:

- **Buttons:** Issue certificate... and View certificates... enable only once a row is selected; wait for that.
- **Dialogs:** wait for a window to exist before using it, and for it to disappear after closing it.
- **Status bar:** wait for the exact text of part 1, for example "Issued COI-3001-002." or "Exported 2 certificates
  to C:\temp\certificates.csv.".
- **Error lines:** wait for the exact message. An empty static borrows the Name of the static before it, so the empty
  Issue error line reads "Fee: 0.00": never treat that as an error.
- **Record:** poll `certdesk.json` for the expected row.

### 4.4 Checking outcomes

Every test that changes data must check `data\certdesk.json` as well as the screen:

- **`certificates`:** number, policy, holder, address, city, state, zip, operations, effective, additional_insured,
  waiver, delivery, email, fee, status, issued_by, issued_at, voided_by, voided_at.
- **`activity`:** check the kinds, in order (each row has seq, at, user, kind, subject, detail).
  - Lifecycle: `reset`, `launch`, `drift`
  - Sign-in: `sign_in_failed`, `sign_in`, `sign_out`
  - Certificates: `certificate_issued`, `certificate_voided`, `certificates_exported`
- A refused action (a validation error, a No in the void box, a canceled export) must leave `certificates` and
  `activity` unchanged.

The app replaces the file atomically. If a read fails mid-swap, retry it.

### 4.5 Known Win32 quirks

Expect these; they are not bugs:

- **Static texts drop "&" in their Name:** the policy line and the Certificates header read "Okafor  Sons, LLC" (two
  spaces). List view cells keep "Okafor & Sons, LLC". Compare static texts with the "&" removed.
- **Empty statics borrow a Name:** see 4.3.
- **Menu item Names** leave out the accelerator text: "Export log...", not "Export log...\tCtrl+E".
- **Message boxes:** "Void certificate" (Yes/No, No is the default, or OK) and "About Certificate Desk" (OK).
- **Swapped fields (v2–v4):** a field moves with its label, but the tab order does not change.

---

## 5. Expected values to rely on

Take expected values from the [knowledge base](certificate-desk-knowledge-base.md). Some anchors:

| Input | Expected |
|---|---|
| Sign in as agent / harbor after `--reset` | Status "Signed in as agent.", "8 policies", "agent", "Release v1" |
| Search "okafor", Find | Only HMB-3001; "1 policy" |
| Line Commercial Auto + Active policies only | HMB-3002, HMB-3008; "2 policies" |
| Preview fee with Additional insured + Waiver (Email) | "Fee: 75.00" |
| Additional insured + Waiver + Mail | "Fee: 85.00" |
| First certificate issued on HMB-3001 after `--reset` | "Issued COI-3001-002."; record fee 75 for the line above |
| First certificate on HMB-3002 (its COI-3002-001 is voided) | COI-3002-002 |
| ZIP code 6270 | "The ZIP code must be 5 digits." |
| HMB-3008, effective 2026-11-30 / 2026-12-01 | Issued / "The certificate can't start after the policy expires (2026-11-30)." |
| Effective 2026-11-02 | "The certificate can't start before today." |
| Workers Comp (HMB-3003) or Property (HMB-3004) | Additional insured (50.00) disabled |
| Void COI-3001-001, Yes | "Certificate COI-3001-001 voided."; record status Voided; HMB-3001 Certificates 0 |
| Export after `--reset` | "Exported 2 certificates to <path>."; the insured of HMB-3001 is quoted in the CSV |

---

## 6. UI releases (for self-healing work)

The app can present four UI releases with identical behaviour; see the knowledge base, "UI releases".

| Release | What changes |
|---|---|
| v1 | The baseline: control IDs as authored (1101, 1202, …) |
| v2 | Every control ID is renumbered (1202 → 6414), titles and button, check box and menu texts change, and two field pairs swap places |
| v3 | As v2, with random control IDs on every launch (repeatable with `--release-seed`) |
| v4 | Labels change too, one more pair swaps, and Find, Preview fee and Export log become SysLink hyperlinks |
| `--drift N` | Every control ID changes again every N seconds, from launch |

- **Writing scripts:** write them for v1. Use the v2–v4 wordings in the test cases only when you are asked to make
  scripts release-proof.
- **Healing a broken locator:** do it from what the screen shows (Name, ControlType, label, position in the
  window).
- **Swapped fields:** City ↔ ZIP code and Certificate holder ↔ Address swap places in v2–v4 (and User name ↔ Password
  in v4). A "heal" by position fills the wrong field. Check the record.
- **The reference suite** uses v1 IDs on purpose: `pytest --release v2` fails at the first locator. That failure is
  the starting point self-healing is measured from.

---

## 7. What not to use (when your output is being evaluated)

Don't read or use these. They are answer keys and scoring tools:

| Don't use | Why |
|---|---|
| `certdesk-cli.exe --locator-map …` and `data\locator-map.json` | Ground truth for scoring heals |
| [`../app/releases.json`](../app/releases.json) and the control catalogue in [`../app/releases.cpp`](../app/releases.cpp) | The rename rules, the same answer key |
| `--defects` / `CERTDESK_DEFECTS`, [`../tools/defect_matrix.py`](../tools/defect_matrix.py) and the README section that describes them | Test-run switches and the tool that scores a suite against them |
| The app's C++ source in [`../app/`](../app) | Black-box testing: work from the docs and the screen |

Your tests may be run against a "buggy build" without warning. A good test fails there with a message that names
the symptom (for example `expected Voided, got Issued`). It must never pass by accident, and it must not fail
for an unrelated reason such as a timeout caused by a fixed sleep.

---

## 8. Done criteria

A delivered set of tests is done when:

1. **Clean run:** every test passes on a clean build (`--release v1`, nothing else set), run one after another from a
   fresh `--reset` each time.
2. **Traceability:** each test names its Test Case ID and AC IDs (in its name, docstring or a marker).
3. **Record checks:** each test that changes data checks `certdesk.json`.
4. **Hygiene:**
   - No fixed sleeps.
   - No clicks by screen coordinates (except the position-based anti-pattern test, if you automate it).
   - No use of the files in section 7.
5. **Failure messages:** a failing test says what was expected and what was seen.
6. **Clean-up:** a test that fails to launch or sign in still closes the app.
7. **Coverage report:** every test case in the CSV is either automated or listed with the reason it isn't
   (for example "needs the GUI's own error message box").

---

## 9. Reference: what already exists

| Path | What it is |
|---|---|
| [../README.md](../README.md) | App overview, options, rules, seed policies, releases, traps |
| [certificate-desk-knowledge-base.md](certificate-desk-knowledge-base.md) | Full behaviour reference |
| [certificate-desk-requirements.csv](certificate-desk-requirements.csv) | Requirements and acceptance criteria |
| [certificate-desk-test-cases.csv](certificate-desk-test-cases.csv) | Test cases to automate |
| [../screens/base.py](../screens/base.py) | Find by AutomationId, wait (`until`), set text, press (Invoke), click (mouse), check, choose (keyboard), set a date |
| [../screens/certdesk.py](../screens/certdesk.py) | Launch, record reading, sign-in, status bar, policy list rows and selection, menu, Save dialog, message boxes |
| [../screens/dialogs.py](../screens/dialogs.py) | Issue certificate dialog (fill, fee, issue, error) and Certificates dialog (rows, select, close) |
| [../tests/conftest.py](../tests/conftest.py) | Build once, fresh launch per test, temp folders, `--release` and `--no-build` options |
| [../tests/](../tests) | 18 example tests: sign-in and lockout, filters, issuing and validation, voiding, export, About |
| [../tools/defect_matrix.py](../tools/defect_matrix.py) | Runs the reference suite on the clean build and on the test-run builds (see section 7) |
