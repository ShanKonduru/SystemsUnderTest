# Harbor Mutual Claims Workbench — Instructions for Building Test Automation

As of 2026-12-06 · Shan Konduru

These instructions are for an AI engine, or a test engineer, that writes and runs automated tests against
**Harbor Mutual Claims Workbench**. The Claims Workbench is an Electron desktop app (Chromium windows, a Node main
process) for the fictitious insurer Harbor Mutual. It uses no real data and no LLM.

Read this page first. It says what to read next, how to start the app, how scripts must be written, and when a
script is done.

All links are relative to this file, which lives in `claims-workbench/docs/`.

---

## 1. Your task

Write automated UI tests for the Claims Workbench that:

1. Cover the test cases in [claims-workbench-test-cases.csv](claims-workbench-test-cases.csv). They trace to the
   acceptance criteria in [claims-workbench-requirements.csv](claims-workbench-requirements.csv).
2. Drive the real app with one of three stacks, whichever you are asked for:
   - **Playwright** (TypeScript) through `_electron.launch`;
   - **WebdriverIO** with `@wdio/electron-service` (chromedriver);
   - **native UI Automation** (Python, pytest + pywinauto `uia` backend; FlaUI or WinAppDriver work the same way).
3. Check every outcome in the **system of record** (`data\workbench.json`), not only on screen.
4. Follow the patterns of the existing suite for that stack (section 9) unless you are told otherwise.

---

## 2. Read in this order

| # | File | What it gives you | How to use it |
|---|---|---|---|
| 1 | This file | Rules, setup, done criteria | Follow it throughout |
| 2 | [claims-workbench-knowledge-base.md](claims-workbench-knowledge-base.md) | The full app description: each window and element, exact texts and messages per release, estimate totals with worked examples, fraud and authority rules, validation, seed data, the record format, launch options, releases, and the traps per driver | The source of truth for behaviour and expected values |
| 3 | [claims-workbench-requirements.csv](claims-workbench-requirements.csv) | 32 requirements and 146 acceptance criteria in Given/When/Then form (columns: Requirement ID, Epic, Feature, User Story, Priority, Page / Endpoint, AC ID, Acceptance Criterion) | What must be true; every test traces to an AC ID |
| 4 | [claims-workbench-test-cases.csv](claims-workbench-test-cases.csv) | 176 test cases: preconditions, data, steps, expected result, locators, record check, wait strategy, releases, tags | What to automate, one script per test case or a group per feature |
| 5 | [../README.md](../README.md) | Install and run, business rules, record, releases, and the short list of traps per driver | Setup and a quick reference |
| 6 | The reference suite for your stack: [../tests-playwright/](../tests-playwright), [../tests-wdio/](../tests-wdio) or [../tests-pywinauto/](../tests-pywinauto) | Fixtures and screen objects that already work against this app | Reuse them, or copy their techniques |
| 7 | The 19 tests of that suite | Working tests built on those helpers | The style to follow: fixtures, waits, record checks |

The test-case CSV has these columns:

`Test Case ID, Title, Requirement ID, AC IDs Covered, Test Type, Priority, Automation Level, Preconditions,
Test Data, Test Steps, Expected Result, Locators (release-proof), Backend Verification, Wait / Sync Strategy,
UI Releases, Tags`

Locator notation in the CSV (one notation for all three stacks):

- `textbox 'Quantity' (v4 'Qty or days')` means ARIA role textbox with accessible name "Quantity": Playwright
  `getByRole("textbox", { name: "Quantity" })` (or `getByLabel`), WebdriverIO `$("aria/Quantity")`, UI Automation
  ControlType Edit with Name "Quantity".
- `button /^(Save estimate|Save|Store costs)$/` matches the v1, v2/v3 and v4 wordings.
- `[testid line-qty]` is the `data-testid` (v1 and v2 only). `[id line-qty / hmLineQty]` gives the v1 / v2 HTML ids,
  which are also the UIA AutomationIds. v3/v4 ids are random.
- Role → UIA ControlType: textbox, searchbox, password → Edit; combobox → ComboBox; checkbox → CheckBox;
  button → Button; link → Hyperlink; tab → TabItem; table → Table; row and cell → DataItem; list → List;
  status → StatusBar (text in child Text elements); alert and heading → Text; progressbar → ProgressBar;
  dialog (in-page) → Pane.
- `status #1 of the main window's status bar` counts the status texts in order: 1 message, 2 count, 3 user,
  4 release.
- `menu File > 'Export inbox…'` is a native menu item (see 4.1). `Window 'Export the inbox'` is a native dialog.

---

## 3. Set up and start the app

**Requirements:**

- Node 22.12 or later (24 recommended). `npm ci` in `claims-workbench` installs Electron, Playwright and WebdriverIO.
- For UI Automation: Windows 10 or 11 with an unlocked, interactive desktop (tests type and focus windows), and
  Python 3.11 or later.
- For Playwright and WebdriverIO: any desktop Electron runs on; no mouse is needed.

```bat
cd claims-workbench
npm ci
node cli.js --self-test                            :: "all 17 checks passed", exit 0
npx playwright test -c tests-playwright            :: Playwright: 19 tests, a fresh app per test (about 1 minute)
npx wdio run tests-wdio/wdio.conf.mjs              :: WebdriverIO: 19 tests, a fresh app per spec file (about 2 minutes)

cd tests-pywinauto
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest                     :: pywinauto: 19 tests, a fresh app per test (about 5 minutes)
```

Each reference suite must pass before you start. Don't run two GUI suites on the same desktop at once.
`node tools\defect_matrix.mjs --suite playwright` (or `--suite wdio`, `--suite pywinauto`) runs a reference suite
the way the repository checks it: a clean run of the whole suite first, then further runs, with one PASS/FAIL line
each. It needs an interactive desktop.

**Start every test from a known state.** Launch a fresh app per test (or per spec file for WebdriverIO):

```bat
node_modules\electron\dist\electron.exe . --reset --data <temp>\data --export-dir <temp>\export --attach-dir <temp>\export --latency-ms 300 --release v1
```

| Option | Why |
|---|---|
| `--reset` | Seed data: claims CLM-2001 to CLM-2008 (four Open, In review, Approved, Denied, Referred), default options, a new activity log |
| `--data DIR` | A separate system of record (and Electron profile) per test, so tests never share state |
| `--release v1` | The UI release under test (v1 is the baseline) |
| `--latency-ms N` | How long the fraud screen takes (default 800 ms; 0 = at once) |
| `--export-dir DIR`, `--attach-dir DIR` | Where the Save dialog of Export and the Open dialog of Attach document… open |
| `--today YYYY-MM-DD` | Fixed "today", default 2026-11-03; record timestamps and the export file name use it |

How each stack launches it:

- **Playwright:** `_electron.launch({ args: [<claims-workbench folder>, "--reset", "--data", ...], cwd: <folder> })`.
- **WebdriverIO:** `appBinaryPath` = `node_modules\electron\dist\electron.exe`, `appArgs` =
  `["--app=<claims-workbench>\src\main\main.js", "--reset", "--data=...", ...]` (see `wdio.conf.mjs`).
- **pywinauto:** `subprocess.Popen([electron.exe, <claims-workbench folder>, "--reset", ...])`, then
  `Application(backend="uia").connect(process=pid)`.

**Sign in:** user `jlee` (Adjuster, authority 5,000.00), `mchen` (Senior adjuster, 25,000.00) or `spatel` (Claims
supervisor, no limit); password `harbor`. End every test by ending the process: Playwright
`app.evaluate(({ app }) => app.exit(0))`, WebdriverIO session end, pywinauto `taskkill /T /F`. Don't rely on
closing windows: a claim window with an unsaved estimate asks first.

---

## 4. Rules for every script

### 4.1 Locating elements

1. **Two kinds of window.** The main window (sign-in, Inbox, Activity, Options) and one top-level window per open
   claim, titled "CLM-2001 - Claim details" in v1. Switch to the claim window after opening a claim, and back to the
   main window for the inbox:
   - Playwright: `Promise.all([app.waitForEvent("window"), row.dblclick()])`.
   - WebdriverIO: compare `browser.getWindowHandles()` before and after, then `switchToWindow`.
   - UI Automation: the window of the process whose title contains the claim number.
2. On v1, use the id (UIA AutomationId) or, with Playwright, the `data-testid`. Each element's v1 id is in the test
   cases (`[id …]`) and in the reference suites.
3. Elements with no id: match them by role + name or by their text.
   - Inbox, estimate, activity and document rows: find the row by a cell's text (the claim number, the description,
     the file name).
   - Status texts in the main window: by position (1 message, 2 count, 3 user, 4 release) or by expected text.
   - The "Remove line N" buttons: by their accessible name.
4. **Native UI is outside the page:**
   - The menu bar. Playwright/WebdriverIO: click the item in the main process
     (`Menu.getApplicationMenu().items` → find by label → `item.click(undefined, BrowserWindow.getAllWindows()[0])`).
     UI Automation: press the access key (Alt+F, Alt+C, Alt+T, Alt+H), then invoke the MenuItem whose Name starts
     with the label (Names include the accelerator, e.g. "Export inbox… Ctrl+E").
   - The Save dialog ("Export the inbox") and the Open dialog ("Attach a document"). Playwright/WebdriverIO: replace
     `dialog.showSaveDialog` / `dialog.showOpenDialog` in the main process before the click (the suites' `answerDialogs`).
     UI Automation: type the full path in "File name", check it, press Enter, wait for the dialog to close.
   - The About box (a native message box). UI Automation only, or check `dialog.showMessageBox`'s arguments in the
     main process.
5. In-page dialogs (Options, Deny claim, Unsaved estimate) are ordinary page elements with ids.
6. Scope to the visible tab. A hidden tab's elements are not in the accessibility tree; Playwright and WebdriverIO
   see them in the DOM but not as visible.

### 4.2 Acting on elements

| Element | Do | Don't |
|---|---|---|
| Text box | Playwright `fill`; WebdriverIO `setValue`; UIA Value pattern (SetValue) | WebdriverIO `clearValue()` to clear Search: it fires no `input` event, so the inbox doesn't refilter. Select all and press Backspace |
| Drop-down (`<select>`) | Playwright `selectOption`; WebdriverIO `selectByVisibleText`; UIA: focus the ComboBox and type the option's text, then check its Value | Look for the options in the UIA tree: they are not there while the list is closed |
| Check box | Playwright `check`; WebdriverIO `click`; UIA Toggle pattern | — |
| Tab | Click; UIA SelectionItem `Select()` | — |
| Button in the page | Click; UIA Invoke | — |
| Export… (opens the native Save dialog) | UIA: click it with the mouse (`click_input`), as the pywinauto suite does | Wait on a synchronous Invoke |
| v4 links and `<div role="button">` | Click (Enter also works; Space for the div) | Trust WebdriverIO `isEnabled()`: read `aria-disabled` |
| Inbox row | Double-click it, or select it (click, or focus in UIA) and press Open claim | Rely on row index (filters and sorting move rows) |
| Native menu item | See 4.1 | — |

### 4.3 Waiting

Never use fixed sleeps. Wait for a state, with a timeout:

- **Fraud screen:** the result reads "Clear" or "Flagged". With `--latency-ms 300`, treat more than 8 s as a failure.
- **Totals:** they are recalculated asynchronously after each line change; wait for the expected Payable text.
- **Claim window:** wait for the new window, then for its heading to contain the claim number.
- **Buttons:** wait for a button to become enabled (Approve payment only after a current Clear screen within
  authority).
- **Dialogs:** wait for a native dialog to exist before answering it, and for it to close afterwards.
- **Status texts:** wait for the exact text, for example "Estimate saved.", "Opened CLM-2001.",
  "Exported 8 claims to C:\…\inbox.csv."
- **Record:** after an action, poll `workbench.json` until the expected row or value is there.

The one exception, used by the reference suites: proving that a second claim window does *not* appear, after the
expected `claim_opened` row is recorded, allows one second before counting windows.

### 4.4 Checking outcomes

Every test that changes data must check `data\workbench.json` as well as the screen:

- **`claims`:** id, status, lines, payable, screen (result, reasons), decision (payment_ref, reason, note), notes,
  documents, assigned_to, referred_to.
- **`settings`:** default_status, mine_only, confirm_close.
- **`activity`:** check the kinds, in order (each row has seq, at, user, kind, claim, detail).
  - Lifecycle: `reset`, `launch`, `drift`
  - Sign-in: `sign_in_failed`, `sign_in`, `sign_out`
  - Claims: `claim_opened`, `estimate_saved`, `fraud_screened`, `claim_approved`, `claim_referred`, `claim_denied`,
    `note_added`, `document_attached`
  - Inbox and options: `inbox_exported`, `settings_saved`

The app replaces the file atomically. If a read fails mid-swap, retry it. Money in the record is a plain number
(`970`, `1234.5`); on screen it is `#,##0.00`.

### 4.5 Known Electron and Chromium quirks

Expect these; they are not bugs:

- **UIA ids only for semantic elements:** a `div` or `span` without a role has no AutomationId and is folded into its
  parent. The field wrappers can't be found; the fields can.
- **Status elements are StatusBars:** their Name is their label (Gross, Payable) or empty; read the child Text.
- **Menu buttons have no Invoke:** File, Claims, Tools and Help in the menu bar are opened with the access key. A newly
  focused window can miss the first Alt key: retry once.
- **Exit and the main window's close button** quit without a `sign_out` row; only Sign out logs it.
- **Sign out closes claim windows without asking**, even with an unsaved estimate.
- **The attempt count belongs to the launch:** in a shared WebdriverIO app, wrong passwords in one test count towards
  the lock in the next. Keep lockout tests in a spec file (an app) of their own.
- **WebdriverIO `reloadSession()`** relaunches the app but the main-process bridge (`browser.electron.execute`) does
  not reconnect: use one app per spec file and sign out between tests.

---

## 5. Expected values to rely on

Take expected values from the [knowledge base](claims-workbench-knowledge-base.md). Some anchors:

| Input | Expected |
|---|---|
| jlee / harbor after `--reset` | "Signed in as Jordan Lee.", "8 claims", "Jordan Lee (Adjuster)", "Release v1" |
| CLM-2001: Parts 1 × 1,200.00, Labour 6 × 85.00, Rental 5 × 40.00 | Gross 1,910.00, Depreciation 240.00, Net 1,670.00, Deductible 500.00, Payable 1,170.00 |
| CLM-2001: Parts 1 × 1,200.00, Labour 6 × 85.00; save, screen, approve as jlee | "Approved: payment PAY-2001."; record payable 970, decision.payment_ref PAY-2001 |
| CLM-2001: Other 1 × 6,000.00 as jlee | Payable 5,500.00; "Over your authority of 5,000.00: refer to a supervisor."; Refer → Referred, assigned to spatel |
| CLM-2003 (any estimate) | Screen "Flagged", "Loss within 30 days of the policy start" |
| CLM-2004 (any estimate) | Screen "Flagged", "Reported more than 60 days after the loss" |
| Rental 31 × 40.00 / 30 × 40.00 on an Auto claim | "Rental is covered for at most 30 days." / accepted, amount 1,200.00 |
| Quantity 0 / Unit cost 10.005 | "The quantity must be a whole number from 1 to 999." / "The unit cost must be from 0.01 to 100,000.00." |
| Deny with Other and no note | "Explain the reason in the note." |
| Three wrong passwords | "Too many attempts. Restart the Claims Workbench."; Sign in disabled |
| Export with no filter | "Exported 8 claims to \<path>."; 9 lines of 9 fields; `"Okafor & Sons, LLC"` quoted |
| Inbox Search "okafor" / Status Open + Assigned to me (jlee) | "1 claim" / "3 claims" |

---

## 6. UI releases (for self-healing work)

The app can present four UI releases with identical behaviour; see the knowledge base, "UI releases".

| Release | What changes |
|---|---|
| v1 | The baseline |
| v2 | Every id is renamed (`hm` + PascalCase), texts change, two field pairs swap places; `data-testid` and labels stay |
| v3 | Ids are random on every launch and `data-testid` is gone |
| v4 | Labels, texts, positions and element types change too (three links, three `<div role="button">`) |
| `--drift N` | Every id changes again every N seconds, in every window, and `data-testid` disappears |

The reference suites break where expected: Playwright (`data-testid`) passes v1 and v2 and stops on v3/v4;
WebdriverIO (ids) and pywinauto (AutomationIds) pass v1 and stop on v2–v4. That failure is the starting point
self-healing is measured from.

- **Writing scripts:** write them for v1. Use the v2–v4 wordings in the test cases only when you are asked to make
  scripts release-proof.
- **Healing a broken locator:** do it from what the screen shows (role, accessible name, label, text, position in the
  window).
- **Swapped fields:** Quantity ↔ Unit cost and Search ↔ Status swap places in v2–v4, and User name ↔ Password in v4.
  A "heal" by position fills the wrong field; Quantity × Unit cost even gives the same amount. Check the record.

---

## 7. What not to use (when your output is being evaluated)

Don't read or use these. They are the answer keys used to score generated scripts and self-healing:

| Don't use | Why |
|---|---|
| `node cli.js --locator-map …` and `data\locator-map.json` | Ground truth for scoring heals |
| [`../releases.json`](../releases.json) | The rename rules, the same answer key |
| The app's source in [`../src/`](../src) | Black-box testing: work from the docs and the screen |

A good test fails with a message that names the symptom (for example `expected Approved, got In review`). It must
never pass by accident, and it must not fail for an unrelated reason such as a timeout caused by a fixed sleep.

---

## 8. Done criteria

A delivered set of tests is done when:

1. **Clean run:** every test passes on a clean build (`--release v1`), run one after another from a fresh `--reset`
   each time (or per spec file for WebdriverIO).
2. **Traceability:** each test names its Test Case ID and AC IDs (in its name, docstring, tag or a marker).
3. **Record checks:** each test that changes data checks `workbench.json`.
4. **Hygiene:**
   - No fixed sleeps (except the one-second window count of 4.3).
   - No clicks by screen coordinates.
   - No use of the files in section 7.
5. **Failure messages:** a failing test says what was expected and what was seen.
6. **Clean-up:** a test that fails to launch or sign in still ends the app's process.
7. **Coverage report:** every test case in the CSV is either automated or listed with the reason it isn't
   (for example "the About box needs UI Automation").

---

## 9. Reference: what already exists

| Path | What it is |
|---|---|
| [../README.md](../README.md) | App overview, options, rules, record, releases, traps |
| [claims-workbench-knowledge-base.md](claims-workbench-knowledge-base.md) | Full behaviour reference |
| [claims-workbench-requirements.csv](claims-workbench-requirements.csv) | Requirements and acceptance criteria |
| [claims-workbench-test-cases.csv](claims-workbench-test-cases.csv) | Test cases to automate |
| [../tests-playwright/workbench.ts](../tests-playwright/workbench.ts) | Playwright fixture (`test` with a fresh app per test in its own folder, ended with `app.exit`) and screen objects: `Workbench` (record, sign-in, rows, `openClaim`, `menu()` for native menus, `answerDialogs()` for Save/Open) and `ClaimWindow` (tabs, `addLine`, `saveEstimate`, `runScreen`, totals) |
| [../tests-playwright/specs/](../tests-playwright/specs) | 19 tests: `sign-in` (3), `inbox` (3), `estimate` (3), `decision` (5), `windows` (5) |
| [../tests-playwright/playwright.config.ts](../tests-playwright/playwright.config.ts) | Timeouts, workers, retries in CI |
| [../tests-wdio/wdio.conf.mjs](../tests-wdio/wdio.conf.mjs) | Electron service options: `appBinaryPath`, `--app=`, the launch options |
| [../tests-wdio/workbench.mjs](../tests-wdio/workbench.mjs) | Helpers: `startClean` (sign out, one window), `signIn`, `row` (XPath by claim number), `openClaim` (window handles), `addLine`, `saveEstimate`, `runScreen`, `answerDialogs`, `menu` (through `browser.electron.execute`), record reads |
| [../tests-wdio/specs/](../tests-wdio/specs) | 19 tests: `sign-in` (2), `lockout` (1), `inbox` (3), `estimate` (3), `decision` (5), `windows` (5) |
| [../tests-pywinauto/screens/base.py](../tests-pywinauto/screens/base.py) | Find by AutomationId, `until` / `eventually` waits, read StatusBar text, choose a drop-down by typing, Invoke, select tabs, toggle, answer a native file dialog |
| [../tests-pywinauto/screens/workbench.py](../tests-pywinauto/screens/workbench.py) | Launch and stop, windows by process, record, sign-in, inbox rows (DataItem), open a claim, native menu by access key, Save dialog |
| [../tests-pywinauto/screens/claim.py](../tests-pywinauto/screens/claim.py) | Claim window: lines, save, screen, deny, status, attach through the Open dialog |
| [../tests-pywinauto/tests/](../tests-pywinauto/tests) | `conftest.py` (fresh launch per test, `--release` option) and 19 tests: `test_sign_in` (3), `test_inbox` (3), `test_estimate` (3), `test_decision` (5), `test_windows` (5) |
| [../tools/defect_matrix.mjs](../tools/defect_matrix.mjs) | The repository's runner for the reference suites: `node tools\defect_matrix.mjs --suite playwright`, `--suite wdio` or `--suite pywinauto` |
| `node cli.js --self-test` | The built-in checks of the rules and the record (no display needed) |
