# Harbor Mutual Fleet Desk — Instructions for Building Test Automation

As of 2026-12-06 · Shan Konduru

These instructions are for an AI engine, or a test engineer, that writes and runs automated tests against
**Harbor Mutual Fleet Desk**. Fleet Desk is a Windows desktop app (WPF on .NET 10) for the fictitious insurer
Harbor Mutual: commercial lines agents manage the vehicles of fleet policies and rate their premium. It uses no real
data and no LLM.

Read this page first. It says what to read next, how to start the app, how scripts must be written, and when a
script is done.

All links are relative to this file, which lives in `fleet-desk/docs/`.

---

## 1. Your task

Write automated UI tests for Fleet Desk that:

1. Cover the test cases in [fleet-desk-test-cases.csv](fleet-desk-test-cases.csv). They trace to the acceptance
   criteria in [fleet-desk-requirements.csv](fleet-desk-requirements.csv).
2. Drive the real app through **native UI Automation** (WPF's own automation peers).
3. Check every outcome in the **system of record** (`data\fleetdesk.json`), not only on screen.
4. Follow the patterns of the existing suite in [`../screens/`](../screens) and [`../tests/`](../tests) unless you are
   told to use another stack.

---

## 2. Read in this order

| # | File | What it gives you | How to use it |
|---|---|---|---|
| 1 | This file | Rules, setup, done criteria | Follow it throughout |
| 2 | [fleet-desk-knowledge-base.md](fleet-desk-knowledge-base.md) | The full app description: each window and element, exact texts and messages, rating rules with worked examples, validation, seed data, the record format, launch options, releases, and WPF automation traps | The source of truth for behaviour and expected values |
| 3 | [fleet-desk-requirements.csv](fleet-desk-requirements.csv) | 26 requirements and 143 acceptance criteria in Given/When/Then form (columns: Requirement ID, Epic, Feature, User Story, Priority, Page / Endpoint, AC ID, Acceptance Criterion) | What must be true; every test traces to an AC ID |
| 4 | [fleet-desk-test-cases.csv](fleet-desk-test-cases.csv) | 180 test cases: preconditions, data, steps, expected result, locators, record check, wait strategy, releases, tags | What to automate, one script per test case or a group per feature |
| 5 | [../README.md](../README.md) | Build and run, business rules, record, releases, and the short list of WPF traps | Setup and a quick reference |
| 6 | [../screens/](../screens) | Screen objects (Python, pywinauto, `uia` backend) that already work against this app | Reuse them, or copy their techniques into your stack |
| 7 | [../tests/](../tests) | 17 working tests built on those screen objects | The style to follow: fixtures, waits, record checks |

The test-case CSV has these columns:

`Test Case ID, Title, Requirement ID, AC IDs Covered, Test Type, Priority, Automation Level, Preconditions,
Test Data, Test Steps, Expected Result, Locators (release-proof), Backend Verification, Wait / Sync Strategy,
UI Releases, Tags`

Locator notation in the CSV:

- `Edit 'VIN:'` means ControlType Edit with UIA Name "VIN:".
- `[id txtVin / fdTxtVin]` gives the v1 / v2 AutomationIds.
- `Button /^(Add vehicle...|New unit...|Register...)$/` matches the v1, v2/v3 and v4 wordings.
- `v4 Hyperlink 'Quote fleet'` means that in v4 the element is a Hyperlink (inside a Text element) with that Name.

---

## 3. Set up and start the app

**Requirements:**

- Windows 10 or 11 with an unlocked, interactive desktop: tests click and type. Run one GUI suite at a time.
- The .NET 10 SDK to build the app.
- Python 3.11 or later for the reference suite.

```bat
cd fleet-desk
build.bat                                          :: builds bin\FleetDesk.exe and bin\fleetdesk-cli.exe
bin\fleetdesk-cli.exe --self-test                  :: built-in checks: "all 10 checks passed", exit 0
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-test.txt
.venv\Scripts\python -m pytest                     :: the reference suite: builds the app, then 17 tests; all must pass
.venv\Scripts\python -m pytest --no-build          :: the same, with the existing bin\FleetDesk.exe
```

**Start every test from a known state.** Launch a fresh app per test:

```bat
bin\FleetDesk.exe --reset --data <temp folder> --export-dir <temp folder> --latency-ms 300 --release v1
```

| Option | Why |
|---|---|
| `--reset` | Seed data: fleets F-100 (40 vehicles), F-200 (9) and F-300 (260), no ratings, a new activity log |
| `--data DIR` | A separate system of record per test, so tests never share state |
| `--export-dir DIR` | Where the Save dialog of Export opens |
| `--latency-ms N` | How long rating a fleet takes (default 800 ms; 0 = at once) |
| `--release v1` | The UI release under test (v1 is the baseline) |
| `--today YYYY-MM-DD` | Fixed "today", default 2026-11-03; every value in the docs assumes it |
| `--release-seed N` | Repeatable AutomationIds on v3/v4 |

**Sign in:** any user name, password `harbor`. The sign-in window opens first, as a top-level window; the main window
appears only after sign-in. Close the app (or kill the process) at the end of every test.

---

## 4. Rules for every script

### 4.1 Locating controls

1. Find the windows by process. The sign-in window is **top-level**; the vehicle dialog, message boxes and the Save
   dialog are **children of the main window**.
2. On v1, use the AutomationId: in WPF it is the element's x:Name. Each control's v1 id is in the test cases
   (`[id …]`), in the knowledge base ("Element reference") and in [`../screens/`](../screens).
3. Elements with no AutomationId: match them by ControlType + Name inside their parent.
   - Fleet and class items in the tree ("F-200 · Bello Courier", "Heavy (2)").
   - Grid rows: the DataItem whose first cell's Name is the unit (every row's own Name is
     "HarborMutual.FleetDesk.Core.Vehicle").
   - Driver items on the Drivers tab (named after the driver).
   - Message box texts and buttons; the Save dialog's File name box.
4. **Virtualized rows:** the vehicle grid creates only the rows on screen. Type the unit in Search to reach a row,
   or scroll; never count on a row index.
5. **Collapsed tree items** have no children: expand the fleet item, then wait for its class items.
6. **Menus:** click the top menu item, wait for the item, and take the first match (an open WPF menu lists its items
   twice).

### 4.2 Acting on controls

| Control | Do | Don't |
|---|---|---|
| Button that opens a modal window (Add vehicle..., Edit..., Remove, Export..., Help > About) | Click with the mouse, or use the shortcut (Ctrl+N, Ctrl+E), then wait for the window | Rely on UIA Invoke returning only after the window is ready |
| Other buttons (Sign in, Save, Rate fleet now, Clear) and check boxes | UIA Invoke / Toggle, after waiting for the element to be enabled | — |
| Text box | UIA Value pattern (SetValue) | — |
| Password box | UIA Value pattern (SetValue) | Read it back: it never reports its value |
| Class ComboBox | Select the item through UIA (SelectionItem); wait for the selection | — |
| Make (editable ComboBox) | Value pattern SetValue with the make's text | — |
| Driver ComboBox | Expand it and select the item **by index** (0 = "(none)", 1 = the fleet's first driver) | Select by Name: every item is named "HarborMutual.FleetDesk.Core.Driver" |
| Tree item | Select it (SelectionItem) or click it; expand a fleet item before looking for its classes | Look for class items under a collapsed fleet |
| Tab | Select the TabItem | — |
| Grid row | Search for the unit, then select the DataItem whose first cell is the unit; double-click it to edit | Rely on row index or on a row Name |
| v4 Hyperlink (Quote fleet, Download..., Show all) | Invoke or click the Hyperlink element | Look for the hidden button |
| Message box | Click "Yes", "No" or "OK" inside the `#32770` window, then wait for it to close | — |
| Save dialog | Type the full path into the Edit whose Name starts with "File name", then Enter | — |

### 4.3 Waiting

Never use fixed sleeps. Wait for a state, with a timeout:

- **Rating:** sbText starts with "Rated \<fleet>" (or Rate fleet is enabled again). With `--latency-ms 300`, treat
  more than 6 s as a failure.
- **Sign-in:** after Sign in, wait for sbText "Signed in as \<user>.".
- **Fleet change:** wait for sbFleet to start with the fleet id ("F-200 ").
- **Vehicle saved or removed:** wait for the dialog (or message box) to close, then for sbText "Added \<unit>.",
  "Updated \<unit>." or "Removed \<unit>.".
- **Search:** wait for the count text ("1 of 260 vehicles").
- **Tree:** after expanding a fleet item, wait for its TreeItem children.
- **Windows:** wait for a window to exist before using it, and for it to disappear after closing it (a closed window's
  UIA element may raise; ask Win32 `IsWindow` as the suite does).

### 4.4 Checking outcomes

Every test that changes data must check `data\fleetdesk.json` as well as the screen:

- **`fleets`:** each fleet's `vehicles` (unit, vin, year, make, model, class, value, garaging_zip, driver_id, hazmat,
  premium) and `drivers`.
- **`ratings`:** id, fleet, at, by, vehicles, subtotal, discount_rate, total.
- **`activity`:** check the kinds, in order, and their `subject` (the fleet id) and `detail`.
  - Lifecycle: `reset`, `launch`, `drift`
  - Sign-in: `sign_in_failed`, `sign_in`, `sign_out`
  - Vehicles: `vehicle_added`, `vehicle_updated`, `vehicle_removed`
  - Rating and export: `fleet_rated`, `schedule_exported`

The app replaces the file atomically and writes it before it changes the status text. If a read fails mid-swap,
retry it.

### 4.5 Known WPF quirks

Expect these; they are not bugs:

- **Row and item Names:** grid rows are named after their class ("HarborMutual.FleetDesk.Core.Vehicle") and so are the
  Driver ComboBox items ("HarborMutual.FleetDesk.Core.Driver"). Read cells, or pick by index.
- **Labels are Text elements with AutomationIds** (`lblVin`); the field they label carries the same text as its Name.
  Don't type into the Label.
- **The text "Vehicles"** is both a TabItem and a Text label on the Premium tab; match the control type too.
- **Sign out** hides the main window and opens a new top-level sign-in window; File > Exit and the close button end
  the app at once without a `sign_out` row.
- **The Save dialog and message boxes** are Win32 `#32770` windows, not WPF.

---

## 5. Expected values to rely on

Take expected values from the [knowledge base](fleet-desk-knowledge-base.md). Some anchors:

| Input | Expected |
|---|---|
| Sign in as agent after `--reset` | sbText "Signed in as agent.", sbFleet "F-100 Okafor Logistics (HMF-7100)", count "40 of 40 vehicles" |
| Premium tab, F-100 | "40", "98,035.00", "5% (4,901.75)", "93,133.25" |
| Premium tab, F-200 / F-300 | "21,665.00", "0% (0.00)" / "622,620.00", "15% (93,393.00)", "529,227.00" |
| Add 2024 Light worth 42,000 | Premium 1,620.00 (990.00 + 630.00) |
| Add 2024 Heavy worth 120,000 with hazmat | Premium 5,570.00 (2,860.00 + 910.00 + 1,800.00) |
| Add 200-010 to F-200 (the 10th vehicle) | "Added 200-010."; "10 of 10 vehicles"; "5% (1,164.25)", "22,120.75" |
| Rate F-100 first time | "Rated F-100: 93,133.25 (R-100-001)."; rating discount_rate 0.05 |
| Search "300-250" on F-300 | "1 of 260 vehicles" |
| Export F-300 | 261 CSV lines (header + 260); "Exported 260 vehicles to \<path>." |
| VIN 1FUJGLDR5CLBP883Q | "The VIN must be 17 letters and digits, without I, O or Q." |
| Three wrong passwords | "Too many attempts. Restart Fleet Desk."; Sign in disabled |
| Remove 200-001 | Message box "Remove vehicle": "Remove unit 200-001 (2021 Isuzu NPR-HD) from F-200?"; then "Removed 200-001." |

---

## 6. UI releases (for self-healing work)

The app can present four UI releases with identical behaviour; see the knowledge base, "UI releases".

| Release | What changes |
|---|---|
| v1 | The baseline: AutomationIds are the x:Names |
| v2 | Every AutomationId is renamed (`fd` + x:Name), button, menu, tab, check box and title texts change, and two field pairs swap places |
| v3 | As v2, with AutomationIds random on every launch ("_" + 7 characters; fixed by `--release-seed`) |
| v4 | Labels (so field Names), texts and positions change too, and three buttons become Hyperlinks |
| `--drift N` | Every AutomationId changes again every N seconds |

- **Writing scripts:** write them for v1. Use the v2–v4 wordings in the test cases only when you are asked to make
  scripts release-proof.
- **Healing a broken locator:** do it from what the screen shows (Name, ControlType, label, position in the
  window).
- **Swapped fields:** Make ↔ Model and Value (USD) ↔ Garaging ZIP swap places in v2–v4 (User name ↔ Password too in
  v4). A "heal" by position fills the wrong field, and a value typed into ZIP (or a ZIP into Value) can pass
  validation. Check the record.
- **The baseline suite** in [`../tests/`](../tests) uses the v1 AutomationIds the way a recorded suite would: it
  passes on v1 and breaks at its first locator on v2–v4 (`pytest --release v2`). That break is where self-healing
  is measured from.

---

## 7. What not to use (when your output is being evaluated)

Don't read or use these. They are the answer keys used to score generated scripts and self-healing, or the
maintainers' own tooling:

| Don't use | Why |
|---|---|
| `fleetdesk-cli.exe --locator-map …` and `data\locator-map.json` | Ground truth for scoring heals |
| [`../releases.json`](../releases.json) (and `bin\releases.json`) | The rename rules, the same answer key |
| [`../tools/defect_matrix.py`](../tools/defect_matrix.py) and the markers on the reference tests | Maintainers' tooling for evaluating test suites |
| The app's C# and XAML source in [`../src/`](../src) | Black-box testing: work from the docs and the screen |

A good test fails with a message that names the symptom (for example `expected '10 of 10 vehicles', got
'9 of 9 vehicles'`). It must never pass by accident, and it must not fail for an unrelated reason such as a timeout
caused by a fixed sleep.

---

## 8. Done criteria

A delivered set of tests is done when:

1. **Clean run:** every test passes on a clean build (`--release v1`), run one after another from a fresh `--reset`
   each time.
2. **Traceability:** each test names its Test Case ID and AC IDs (in its name, docstring or a marker).
3. **Record checks:** each test that changes data checks `fleetdesk.json`.
4. **Hygiene:**
   - No fixed sleeps.
   - No clicks by screen coordinates.
   - No grid rows by index; no class items looked up under a collapsed fleet.
   - No use of the files in section 7.
5. **Failure messages:** a failing test says what was expected and what was seen.
6. **Clean-up:** a test that fails to launch or sign in still closes the app.
7. **Coverage report:** every test case in the CSV is either automated or listed with the reason it isn't
   (for example "needs a second launch with an environment variable").

---

## 9. Reference: what already exists

| Path | What it is |
|---|---|
| [../README.md](../README.md) | App overview, options, rules, releases, traps |
| [fleet-desk-knowledge-base.md](fleet-desk-knowledge-base.md) | Full behaviour reference |
| [fleet-desk-requirements.csv](fleet-desk-requirements.csv) | Requirements and acceptance criteria |
| [fleet-desk-test-cases.csv](fleet-desk-test-cases.csv) | Test cases to automate |
| [../screens/base.py](../screens/base.py) | Find by AutomationId, wait (`until`), Win32 window-closed check (`gone`), set text, Invoke (`press`), mouse click (`click`), check box, ComboBox selection (`choose`), editable ComboBox text (`set_value`) |
| [../screens/fleetdesk.py](../screens/fleetdesk.py) | Launch and stop, the record, sign-in, fleets in the tree, tree items after expanding, grid rows and `find_row`, Search, the vehicle dialog, tabs, message boxes, the Save dialog |
| [../tests/conftest.py](../tests/conftest.py) | Build once, fresh launch per test in temp folders, `--release` and `--no-build` options |
| [../tests/](../tests) | 17 example tests: sign-in and lockout, add, edit, remove, hazmat, Search on a virtualized grid, Premium summary, discount tier, rating, export of a large fleet, driver names, tree counts, About box |
| [../tools/defect_matrix.py](../tools/defect_matrix.py) | Maintainers' matrix runner for the reference suite (section 7: not an input for your tests) |
| `bin\fleetdesk-cli.exe --self-test` | The built-in checks: rating, discount tiers, seed, validation, record, CSV, options, release rules |
