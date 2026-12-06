# Harbor Mutual Claims Workbench (system under test)

An **Electron** desktop app for showing **desktop test automation, test-script generation and self-healing** on a
Chromium-based thick client. Claims adjusters of the fictitious insurer Harbor Mutual use it to work their inbox,
price damage estimates, run a fraud screen and approve, refer or deny claims. It has no LLM, no server and no image.

It is the Electron counterpart of [Policy Desk](../policy-desk) (WinForms) and the [Automation Lab](../automation-lab)
(web), and it can be driven three ways, each with its own baseline suite:

| Suite | Technology | How it reaches the app | Locators (so it breaks on) |
|---|---|---|---|
| [`tests-playwright`](tests-playwright) | Playwright (TypeScript), `_electron.launch` | The renderer's DOM over CDP, the main process through `electronApp.evaluate` | `data-testid` (passes v1 and v2, breaks on v3 and v4) |
| [`tests-wdio`](tests-wdio) | WebdriverIO + `@wdio/electron-service` (Mocha) | Chromedriver, the main process through `browser.electron.execute` | element ids (passes v1, breaks on v2–v4) |
| [`tests-pywinauto`](tests-pywinauto) | Python, pytest + pywinauto (`uia` backend) | Native Windows UI Automation, as any desktop tool sees it | AutomationIds (passes v1, breaks on v2–v4) |

Everything it does is recorded in a system of record (`data\workbench.json`), so a test can check the outcome in
the record and not only on the screen.

| Window | What it exercises |
|---|---|
| Sign-in (in the main window) | Edits, a password field, an error, lockout after 3 wrong passwords |
| Main window | A **native menu bar** with access keys and accelerators (Ctrl+E, Ctrl+O, Ctrl+F, F5, F1), a toolbar, two tabs, a status bar |
| Inbox tab | Search, a status drop-down, a check box, a sortable table, row double-click and keyboard selection, **CSV export through the native Save dialog** |
| Activity tab | A table of everything recorded, newest first |
| Options (Tools menu) | An in-page modal dialog |
| Claim window (one per claim) | **A second top-level window** per claim, four tabs, read-only fields, an estimate table you add lines to and remove them from, live totals, an **asynchronous fraud screen** with a progress bar, approve, refer, a deny dialog, notes, **document attachment through the native Open dialog**, an "unsaved estimate" prompt |
| About (Help menu) | A **native message box** |

## Install and run

Needs Node 22.12 or later (24 recommended). The first `npm ci` downloads Electron.

```bat
cd claims-workbench
npm ci
start_claims_workbench.bat                           :: launch (release v1, data in claims-workbench\data)
start_claims_workbench.bat --reset                   :: start from the seed data
start_claims_workbench.bat --release v3 --drift 10   :: UI release v3, every element renamed every 10 s
node cli.js --help                                   :: the app's options
```

`./start_claims_workbench.sh` does the same from Git Bash, macOS or Linux. The Playwright and WebdriverIO suites run
anywhere Electron runs; native UI Automation, and so the pywinauto suite, needs Windows.

**Sign in:** the password is `--password`, else `WORKBENCH_PASSWORD`, else `harbor`.

| User | Name | Role | Authority (largest payment they can approve) |
|---|---|---|---|
| `jlee` | Jordan Lee | Adjuster | 5,000.00 |
| `mchen` | Morgan Chen | Senior adjuster | 25,000.00 |
| `spatel` | Sam Patel | Claims supervisor | no limit |

## Test hooks: launch options

Every option also has an environment variable; the command line wins. Options the workbench doesn't know are left to
Electron and Chromium, because drivers add switches of their own: check a typo with `node cli.js --help`.

| Option | Variable | Default | Purpose |
|---|---|---|---|
| `--reset` | | off | Start from the seed data: claims CLM-2001 to CLM-2008, an empty activity log, default options |
| `--today YYYY-MM-DD` | `WORKBENCH_TODAY` | `2026-11-03` | Fixed "today" for the record's timestamps |
| `--data DIR` | `WORKBENCH_DATA` | `claims-workbench\data` | The system of record, the live locator map and Electron's profile |
| `--release v1…v4` | `WORKBENCH_RELEASE` | `v1` | UI release (below) |
| `--release-seed N` | `WORKBENCH_RELEASE_SEED` | random | Makes v3/v4 random ids repeatable |
| `--drift N` | `WORKBENCH_DRIFT_SECONDS` | `0` | Rename every element every N seconds, in every window (0 = off, else 2–300) |
| `--latency-ms N` | `WORKBENCH_LATENCY_MS` | `800` | How long the fraud screen takes (0–30000) |
| `--password TEXT` | `WORKBENCH_PASSWORD` | `harbor` | Sign-in password |
| `--export-dir DIR` | `WORKBENCH_EXPORT_DIR` | Documents | Folder the Save dialog opens in |
| `--attach-dir DIR` | `WORKBENCH_ATTACH_DIR` | Documents | Folder the Open dialog opens in |
| `--defects a,b` | `WORKBENCH_DEFECTS` | (none) | **Test runs only.** A "buggy build": planted defects (below) |
| `--locator-map R [--out F]` | | | Write release R's locator map and exit (use `node cli.js`) |
| `--self-test` | | | Run the built-in checks and exit, 0 = all passed (use `node cli.js`) |

A bad value of a known option, and an unknown defect, are refused with a message and exit code 2.

## Business rules

| Rule | Value |
|---|---|
| Estimate line | Category (Parts, Labour, Rental, Other), description (1–60 characters), quantity (whole, 1–999), unit cost (0.01–100,000.00, at most 2 decimals). Amount = quantity × unit cost |
| Rental | Auto claims only; at most **30 days** at **40.00 a day** |
| Depreciation | The claim's parts depreciation % of the Parts lines only |
| Payable | gross − depreciation − deductible, never below 0, never above the coverage limit; every step rounded to cents, half away from zero |
| Saving | An estimate needs a line; saving an Open claim makes it In review |
| Fraud screen | **Flagged** when the loss is less than 30 days after the policy start, the loss was reported more than 60 days after it happened, or the net estimate is over 80% of the coverage limit; otherwise **Clear**. A screen applies to the estimate it ran on; changing the estimate needs a new one |
| Approve | Needs a saved estimate and a current screen that is Clear (a supervisor may approve a Flagged one), and a payable within the user's authority. Payment reference `PAY-<claim number>` |
| Refer | Adjusters only, with a saved estimate: the claim goes to the supervisor (Referred, assigned to `spatel`) |
| Deny | A reason; "Other" needs a note (at most 500 characters) |
| Who can change what | Open and In review claims: anyone. Referred: supervisors. Approved and Denied: nobody. Notes and documents: anyone, any status |

Example (CLM-2001, Auto, deductible 500.00, 20% parts depreciation): Parts 1 × 1,200.00, Labour 6 × 85.00 and Rental
5 × 40.00 give gross 1,910.00, depreciation 240.00, net 1,670.00 and **payable 1,170.00**. The self-test lists more.

Seed claims (a contract: suites and documents use them):

| Claim | Policyholder | Product | Status | Notes |
|---|---|---|---|---|
| CLM-2001 | Dana Whitfield | Auto | Open (jlee) | A clean claim |
| CLM-2002 | Okafor & Sons, LLC | Home | Open (mchen) | A comma in the name (CSV quoting) |
| CLM-2003 | Priya Raman | Auto | Open (jlee) | Loss 24 days after the policy start: Flagged |
| CLM-2004 | Luis Ortega | Renters | Open (jlee) | Reported 76 days after the loss: Flagged |
| CLM-2005 | Grace Kim | Home | In review (mchen) | A saved estimate (payable 3,890.00), not screened |
| CLM-2006 | Tom Becker | Auto | Approved | PAY-2006, 340.00 |
| CLM-2007 | Aisha Bello | Auto | Denied | Not covered |
| CLM-2008 | Marta Novak | Home | Referred (spatel) | 18,100.00, over jlee's authority |

## The system of record

`data\workbench.json` is written atomically after every change: `claims` (with their lines, payable, screen,
decision, notes and documents), `settings` and `activity`. Activity kinds:

| Group | Kinds |
|---|---|
| Lifecycle | `reset`, `launch`, `drift` |
| Sign-in | `sign_in`, `sign_in_failed`, `sign_out` |
| Claims | `claim_opened`, `estimate_saved`, `fraud_screened`, `claim_approved`, `claim_referred`, `claim_denied`, `note_added`, `document_attached` |
| Inbox and options | `inbox_exported`, `settings_saved` |

Check outcomes there, for example "CLM-2001 is Approved with PAY-2001 and payable 970.00". Don't stop at the screen.

## Planted defects

`--defects a,b` or `WORKBENCH_DEFECTS=a,b` turns on deliberate bugs, so a suite can show it catches them. They are off
by default, and an unknown name is refused. The app never reveals which defects are on: not on screen, not in the
record, not in the locator map. They live in [`src/core/defects.js`](src/core/defects.js) and the places it lists.

| Defect | What goes wrong | Kind of bug | Caught by (same name in every suite) |
|---|---|---|---|
| `deductible_twice` | The screen is right, but the saved payable takes the deductible off twice | Screen and record disagree | the saved payable is the payable on screen |
| `rental_cap_off_by_one` | A 30-day rental is refused | Boundary | a 30-day rental at 40.00 a day is covered |
| `authority_ignored` | An adjuster can approve above their authority | Business rule, security | over the adjuster's authority the claim can only be referred |
| `phantom_approve` | Approve shows Approved and a payment reference, but nothing is written | Write reported, not persisted | approving a clear claim within authority pays it |
| `inbox_stale` | A decision in a claim window does not reach the inbox until Refresh | Stale UI across windows | a decision shows in the inbox without a refresh |
| `export_unquoted` | CSV fields with commas are written unquoted, so rows break | Corrupt output | export writes every visible claim as valid CSV |
| `no_lockout` | Sign-in never locks after 3 wrong passwords | Security | three wrong passwords lock sign-in |
| `slow_screen` | The fraud screen takes 12 seconds, whatever `--latency-ms` says | Performance and timing | approving a clear claim… (every test that waits for a screen) |
| `note_unlabeled` | The New note box loses its label, so it has no accessible name | Accessibility and locators | the new note box is labelled |
| `duplicate_window` | Opening a claim that is already open opens a second window | Multi-window | opening a claim that is already open brings its window back |

## The baseline suites

Each suite has the same 19 tests: sign-in and lockout, inbox filters, export through the Save dialog and through the
native menu, estimate totals and their boundaries, the fraud screen, approve, refer, deny, cross-window refresh,
duplicate windows, notes and their label, attaching through the Open dialog, sign-out, and the unsaved-estimate
prompt. Each test that targets a planted defect is tagged with it, and each checks the record as well as the screen.

```bat
cd claims-workbench
npm ci
npm test                                       :: unit tests of the core, 95% coverage gate
node cli.js --self-test                        :: the built-in checks

npx playwright test -c tests-playwright        :: Playwright: 19 tests, a fresh app per test (about 1 minute)
npx wdio run tests-wdio/wdio.conf.mjs          :: WebdriverIO: 19 tests, a fresh app per spec file (about 2 minutes)

cd tests-pywinauto
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest                 :: pywinauto: 19 tests, a fresh app per test (about 5 minutes)
.venv\Scripts\python -m pytest --release v2    :: the same suite against v2: it breaks, by design
cd ..

node tools/defect_matrix.mjs                   :: clean run, then each defect against its tests (Playwright)
node tools/defect_matrix.mjs --suite wdio
node tools/defect_matrix.mjs --suite pywinauto
```

`WORKBENCH_RELEASE=v2` runs the Playwright or WebdriverIO suite against another release. The matrix takes the defect
list from the app (`node cli.js`), so a new defect without a test fails it, and exits 0 only when the clean build
passes and every defect makes at least one test fail. `--full` runs the whole suite against each defect.

The Playwright and WebdriverIO suites drive the app without the mouse. **The pywinauto suite types and focuses
windows**, and a native Save or Open dialog takes the keyboard: give it an unlocked desktop, and don't run two GUI
suites (or another app's) on the same desktop at once.

## UI releases, live drift and the locator map: self-healing

Each window is written once, as v1, and rewritten when it loads for the selected release. The rules live only in
[`releases.json`](releases.json), read by the windows ([`src/renderer/hm.js`](src/renderer/hm.js)), the native menu
and the locator map, through one naming function ([`src/core/release-core.js`](src/core/release-core.js)).
Behaviour and data are identical in every release; only what a driver sees changes.

| Locator | v1 Baseline | v2 Redesign | v3 Dynamic | v4 Structural |
|---|---|---|---|---|
| id = UIA AutomationId | `line-qty` | `hmLineQty` | random per launch | random per launch |
| `data-testid` | `line-qty` | `line-qty` | none | none |
| Window titles | Harbor Mutual Claims Workbench 1.0, `CLM-2001 - Claim details` | Claims Workbench 1.1 - Harbor Mutual, `Claim CLM-2001 - Harbor Mutual` | as v2 | Harbor Mutual Claims Workbench 2.0, `Claim CLM-2001 - Workbench 2.0` |
| Button, tab and menu texts | Save estimate, Inbox, Export inbox… | Save, Work queue, Export queue… | as v2 | Store costs, Claims, Download claims… |
| Labels, so accessible names | Quantity | stable | stable | reworded: Qty or days, Adjuster ID… |
| Layout | as written | Quantity ↔ Unit cost, Search ↔ Status | as v2 | as v2, plus User name ↔ Password |
| Element type | button | stable | stable | 6 buttons become links (UIA Hyperlink) or `<div role="button">` |

- **Swapped fields trap position-based healing.** Quantity and Unit cost trade places, and their product is the
  same, so a wrong heal can still show the right amount. The record then has the values in the wrong fields, and the
  30-day rental rule refuses what should pass.
- **Drift** renames every id again in every open window (and drops `data-testid`), the sign-in view included.
- **Scoring heals:** `node cli.js --locator-map v2` (add `--release-seed N` for v3/v4) gives every authored element of
  both windows, keyed by its v1 id: its id, test id, tag, role, UI Automation control type, expected accessible name,
  text and `swapped_with`, plus the window titles and the native menu's labels. The running app writes this launch's
  map to `data\locator-map.json` and rewrites it after every drift. It is ground truth for scoring; a framework under
  test must not use it to heal.

## Traps worth knowing

**All drivers**
- **Two kinds of window.** Each claim opens in its own top-level window titled `<claim> - Claim details`; switch to
  it, and back to the main window for the inbox.
- **Native menus and dialogs are outside the page.** The menu bar, the Save and Open dialogs and the About box are
  Windows UI, not DOM. In-page dialogs (Options, Deny, the unsaved-estimate prompt) are DOM with ids.
- **The fraud screen is asynchronous** (`--latency-ms`): wait for its result, never sleep.
- **Rows have no ids.** Find an inbox, estimate or activity row by its cells' text.

**Playwright**
- Click native menu items and answer native dialogs in the main process: `electronApp.evaluate(({ Menu }) => ...)`
  and replace `dialog.showSaveDialog` / `showOpenDialog`. The suite's `menu()` and `answerDialogs()` do this.
- `electronApp.close()` waits for windows to close; a claim window with an unsaved estimate asks first, so end a test
  run with `app.exit()`, as the suite's fixture does.

**WebdriverIO**
- Point `appBinaryPath` at `node_modules\electron\dist\electron.exe` and pass the app as `--app=<main.js>`:
  chromedriver can't follow the `electron.cmd` shim, and it puts its start URL where Electron looks for the app.
- `browser.reloadSession()` relaunches the app, but the service's main-process bridge (`browser.electron.execute`)
  doesn't reconnect; the suite uses one app per spec file and signs out between tests.
- `clearValue()` fires no `input` event, so the inbox doesn't refilter: type the change.

**UI Automation (pywinauto, FlaUI, WinAppDriver, Inspect)**
- The app turns on Chromium's accessibility tree (`force-renderer-accessibility`), and an element's HTML id is its
  AutomationId. Only elements with a semantic role carry it: the app gives its status texts `role="status"`.
- A status element (status bar texts, totals, results) is a **StatusBar** whose Name is its label; its text is in
  child Text elements.
- **Drop-downs:** the options are not in the tree while the list is closed. Focus the ComboBox and type the option's
  text.
- **The menu bar** is Chromium's own: File/Claims/Tools/Help are Buttons without an Invoke pattern. Open a menu with
  its access key (Alt+F), then invoke the item; item Names include the accelerator ("Export inbox… Ctrl+E").
- **Save and Open** are the real Windows file dialogs: type the full path in the "File name" box and press Enter.
- **Tabs** are TabItems: select them (SelectionItem pattern). A hidden tab's elements are not in the tree.

## Code

| Path | What |
|---|---|
| `src/main/main.js` | Electron main process: options, windows, native menu and dialogs, drift, IPC |
| `src/main/preload.js` | The only bridge between a sandboxed window and the main process (`window.wb`) |
| `src/core/` | No Electron: rules (`domain.js`), seed, record (`store.js`), operations (`service.js`), options, defects, release naming, locator map, CLI and self-test. `npm test` covers it at 95%+ |
| `src/renderer/` | The two windows (`workbench.html`, `claim.html`), the release layer (`hm.js`) and styles |

Renderer code reaches elements only through `HM.$(authoredId)` and creates them with `HM.h()`; CSS never selects by
id or `data-testid`, otherwise v2–v4 break. Release rules live only in `releases.json`, and the self-test fails if a
rule names an element, text or label that doesn't exist.

## Generating tests

[`docs/`](docs) holds the documentation set an AI engine or a test engineer works from to generate and run tests
against the workbench, in the same form as [Policy Desk's](../policy-desk/docs):

| File | What it is |
|---|---|
| [`claims-workbench-automation-instructions.md`](docs/claims-workbench-automation-instructions.md) | Read first: what to read next, how to launch, the rules for scripts in each of the three stacks, done criteria |
| [`claims-workbench-knowledge-base.md`](docs/claims-workbench-knowledge-base.md) | The full app description: windows and elements per release, exact texts and messages, rules with worked examples, seed data, the record, launch options, releases and drift, traps per driver |
| [`claims-workbench-requirements.csv`](docs/claims-workbench-requirements.csv) | 32 requirements, 146 acceptance criteria (Given/When/Then) |
| [`claims-workbench-test-cases.csv`](docs/claims-workbench-test-cases.csv) | 176 test cases traced to the acceptance criteria, with release-proof locators for Playwright, WebdriverIO and UI Automation and the `workbench.json` check for each |
