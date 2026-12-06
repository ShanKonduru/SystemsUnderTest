# Harbor Mutual Fleet Desk (system under test)

A **WPF** desktop app (.NET 10, XAML) for showing **desktop test automation, test-script generation and self-healing**
on WPF's own UI Automation provider. Commercial lines agents of the fictitious insurer Harbor Mutual use it to manage
the vehicles of fleet policies and rate their premium. It has no LLM, no server and no image.

It completes the Windows set: [Policy Desk](../policy-desk) (WinForms), [Certificate Desk](../certificate-desk)
(native Win32) and [Claims Workbench](../claims-workbench) (Electron). Everything it does is recorded in a system of
record (`data\fleetdesk.json`), so a test can check the outcome in the record and not only on the screen.

| Window | What it exercises |
|---|---|
| Sign-in | A TextBox, a **PasswordBox**, Labels with access keys, an error TextBlock, default and cancel buttons, lockout |
| Main window | A WPF **Menu** with input gestures (Ctrl+N, Ctrl+E, F9), a **ToolBar**, a **TreeView** of fleets and vehicle classes, a **TabControl**, a status bar |
| Vehicles tab | A search box and a read-only **DataGrid** with **row virtualization**: fleet F-300 has 260 vehicles, and only the rows on screen exist |
| Drivers tab | A **ListBox with an ItemTemplate** (data-bound items) |
| Premium tab | Bound summary TextBlocks and an **asynchronous rating** with a ProgressBar |
| Add / Edit vehicle (owned modal window) | TextBoxes, an **editable ComboBox**, a ComboBox of enum values, a ComboBox of drivers, a CheckBox enabled by another field, a validation message |
| Remove vehicle, About | Native message boxes (`MessageBox.Show`) |
| Export | The common **Save dialog** (`Microsoft.Win32.SaveFileDialog`) |

## Build and run

Needs the .NET 10 SDK.

```bat
cd fleet-desk
build.bat                                   :: bin\FleetDesk.exe and bin\fleetdesk-cli.exe
bin\FleetDesk.exe --reset                   :: start from the seed data
bin\FleetDesk.exe --release v3 --drift 10   :: UI release v3, every AutomationId renamed every 10 s
bin\fleetdesk-cli.exe --help                :: the options
```

The projects build with warnings as errors: `src\FleetDesk` (the WPF app) and `src\FleetDesk.Cli`
(`fleetdesk-cli.exe`: `--self-test` and `--locator-map`). The console build references the app and builds its windows,
without showing them, to check the release rules and read the locator map from the real elements.

**Sign in:** any user name. The password is `--password`, else `FLEETDESK_PASSWORD`, else `harbor`.

## Test hooks: launch options

Every option also has an environment variable; the command line wins. An unknown option or a bad value is refused
with a message and exit code 2.

| Option | Variable | Default | Purpose |
|---|---|---|---|
| `--reset` | | off | Start from the seed data: fleets F-100, F-200 and F-300, no ratings |
| `--today YYYY-MM-DD` | `FLEETDESK_TODAY` | `2026-11-03` | Fixed "today" (the year drives the age factor) |
| `--data DIR` | `FLEETDESK_DATA` | `fleet-desk\data` | The system of record and the live locator map |
| `--release v1…v4` | `FLEETDESK_RELEASE` | `v1` | UI release (below) |
| `--release-seed N` | `FLEETDESK_RELEASE_SEED` | random | Makes v3/v4 AutomationIds repeatable |
| `--drift N` | `FLEETDESK_DRIFT_SECONDS` | `0` | New AutomationIds every N seconds (0 = off, else 2–300) |
| `--latency-ms N` | `FLEETDESK_LATENCY_MS` | `800` | How long rating a fleet takes (0–30000) |
| `--password TEXT` | `FLEETDESK_PASSWORD` | `harbor` | Sign-in password |
| `--export-dir DIR` | `FLEETDESK_EXPORT_DIR` | Documents | Folder the Save dialog opens in |
| `--defects a,b` | `FLEETDESK_DEFECTS` | (none) | **Test runs only.** A "buggy build": planted defects (below) |
| `--locator-map R [--out F]` | | | Write release R's locator map and exit (`fleetdesk-cli.exe`) |
| `--self-test` | | | Run the built-in checks and exit, 0 = all passed (`fleetdesk-cli.exe`) |

## Business rules

| Rule | Value |
|---|---|
| Base premium | Light 900.00, Medium 1,400.00, Heavy 2,600.00, Trailer 450.00 a year |
| Age factor (this year − model year) | up to 3 years ×1.10, 4–10 years ×1.00, over 10 years ×0.85 |
| Hazardous materials | **Heavy vehicles only** (the check box is disabled otherwise): +35% of the base |
| Physical damage | 1.5% of the vehicle's value |
| Vehicle premium | base × age, + hazmat, + physical damage; rounded to cents after every step, half away from zero |
| Fleet discount | **10 or more** vehicles 5%, 50 or more 10%, 100 or more 15% |
| Fleet premium | sum of the vehicle premiums, less the discount |
| Vehicle | Unit number (required, at most 10 characters, unique in the fleet); **VIN of 17 letters and digits without I, O or Q**, unique; year 1990 to next year; make and model required; a class; value 1,000–500,000; a 5-digit garaging ZIP |
| Rating | Rate fleet records a rating `R-<fleet digits>-<NNN>` with the vehicles, subtotal, discount and total |

Examples: a 2024 Light vehicle worth 42,000 costs 990.00 + 630.00 = 1,620.00. A 2024 Heavy hazmat vehicle worth
120,000 costs 2,860.00 + 910.00 + 1,800.00 = 5,570.00. The self-test lists more.

Seed fleets (generated deterministically; a contract: the suite and documents use them):

| Fleet | Name | Policy | Vehicles | Drivers | Notes |
|---|---|---|---|---|---|
| F-100 | Okafor Logistics | HMF-7100 | 40 (units 100-001 to 100-040) | 8 | 5% discount |
| F-200 | Bello Courier | HMF-7200 | 9 (200-001 to 200-009) | 4 | **One short of the discount**: the 10th vehicle earns it |
| F-300 | Novak Construction | HMF-7300 | 260 (300-001 to 300-260) | 20 | 15% discount; the grid virtualizes |

## The system of record

`data\fleetdesk.json` is written atomically after every change: `fleets` (vehicles with their premium, drivers),
`ratings` and `activity`. Activity kinds: `reset`, `launch`, `drift`, `sign_in`, `sign_in_failed`, `sign_out`,
`vehicle_added`, `vehicle_updated`, `vehicle_removed`, `fleet_rated`, `schedule_exported`.

## Planted defects

`--defects a,b` or `FLEETDESK_DEFECTS=a,b` turns on deliberate bugs, so a suite can show it catches them. They are
off by default, and an unknown name is refused. The app never reveals which defects are on: not on screen, not in the
record, not in the locator map. They live in [`src/FleetDesk/Core/Defects.cs`](src/FleetDesk/Core/Defects.cs) and the
places it lists.

| Defect | What goes wrong | Kind of bug | Caught by |
|---|---|---|---|
| `discount_tier_off_by_one` | A fleet of exactly 10 vehicles gets no discount | Boundary | `test_ten_vehicles_earn_the_fleet_discount` |
| `vin_allows_q` | A VIN with I, O or Q is accepted | Validation | `test_a_vin_with_q_is_refused` |
| `hazmat_not_saved` | The Hazmat box was checked, but the record keeps false | Screen and record disagree | `test_a_heavy_vehicle_keeps_its_hazmat_flag` |
| `phantom_remove` | The vehicle leaves the grid, but not the record | Write reported, not persisted | `test_removing_a_vehicle` |
| `stale_total` | The premium summary isn't refreshed after a change | Stale UI | `test_the_premium_summary_follows_the_vehicles` |
| `export_realized_only` | Export writes only the grid rows WPF has created (the ones on screen) | Virtualization | `test_export_writes_every_vehicle_of_a_large_fleet` |
| `slow_rating` | Rating takes 12 seconds, whatever `--latency-ms` says | Performance and timing | `test_rating_a_fleet` |
| `driver_items_unnamed` | Driver list items lose their names, so UI Automation shows the class name | Accessibility and locators | `test_driver_items_are_named_after_the_driver` |
| `no_lockout` | Sign-in never locks after 3 wrong passwords | Security | `test_three_wrong_passwords_lock_sign_in` |

## The baseline test suite

A pytest suite of 17 tests. It drives the app through native UI Automation with
[pywinauto](https://pywinauto.readthedocs.io/) (backend `uia`), uses the v1 AutomationIds (the x:Names) the way a
recorded suite would, and checks the outcome in `fleetdesk.json`. Each test that targets a planted defect is marked
`@pytest.mark.catches("<defect>")`.

```bat
cd fleet-desk
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-test.txt
.venv\Scripts\python -m pytest                      :: builds the app, then 17 tests
.venv\Scripts\python -m pytest --release v2         :: the same suite against v2: it breaks, by design
.venv\Scripts\python tools\defect_matrix.py         :: clean run, then each defect against its tests
.venv\Scripts\ruff check screens tests tools
```

`tools\defect_matrix.py` takes the defect list from the app (`fleetdesk-cli.exe`), so a new defect without a test
fails it, and exits 0 only when the clean build passes and every defect makes at least one test fail. The suite
moves the mouse and types: it needs an unlocked desktop, and no other GUI suite running on it.

## UI releases, live drift and the locator map: self-healing

Each window is written once, in XAML, as v1. Every element a test can reach has an `x:Name`, its authored key.
[`Ui/ReleaseUi.cs`](src/FleetDesk/Ui/ReleaseUi.cs) applies the release in force when a window is built; the rules live
only in [`releases.json`](releases.json). Behaviour and data are identical in every release.

| Locator | v1 Baseline | v2 Redesign | v3 Dynamic | v4 Structural |
|---|---|---|---|---|
| AutomationId | `txtVin` (the x:Name) | `fdTxtVin` | random per launch | random per launch |
| Window titles | Harbor Mutual Fleet Desk 1.0, Add vehicle - F-200 | Fleet Desk 1.1 - Harbor Mutual, New unit - F-200 | as v2 | Harbor Mutual Fleet Desk 2.0, Register unit - F-200 |
| Button, menu, tab and check box texts | Add vehicle..., Vehicles, Save | New unit..., Units, OK | as v2 | Register..., Fleet list, Apply |
| Labels, so field Names | VIN: | stable | stable | reworded: Chassis no.:, Garage postcode:, Agent ID:… |
| Layout | as written | Make ↔ Model, Value ↔ ZIP | as v2 | as v2, plus User name ↔ Password |
| Element type | Button | stable | stable | Rate fleet, Export and Clear become **Hyperlinks** in a TextBlock |

- **Swapped fields trap position-based healing:** a field moves with its Label, so a heal by position types the
  value into the ZIP box; validation or the record shows it.
- **Drift** renames every AutomationId of every open window and rewrites the locator map.
- **Scoring heals:** `bin\fleetdesk-cli.exe --locator-map v2` (add `--release-seed N` for v3/v4) gives every named
  element of every window, keyed by its x:Name: AutomationId, UI Automation control type, class and Name (read from the
  element's own automation peer) and `swapped_with`. The running app writes this launch's map to
  `data\locator-map.json`. It is ground truth for scoring; a framework under test must not use it to heal.

## WPF automation traps worth knowing

- **AutomationId** is `AutomationProperties.AutomationId`, or the `x:Name` when that isn't set. Labels are elements
  too: a Label has an AutomationId and shows as Text.
- **A field's Name comes from `AutomationProperties.LabeledBy`.** The app sets it from each Label's Target. A
  `Target="{Binding ElementName=…}"` isn't resolved until the window loads, so code that reads `Label.Target` while
  building the window finds nothing.
- **Data-bound items are named by `ToString()`** unless the app names them: grid rows read
  "HarborMutual.FleetDesk.Core.Vehicle". Read a row's cells (its children) instead. (Driver list items are named by
  the app, through `ItemContainerStyle`; `driver_items_unnamed` takes that away.)
- **Virtualization:** the DataGrid creates only the rows on screen (about 30 of 260). Rows that don't exist aren't in
  the UI Automation tree: search, scroll, or use the ItemContainer pattern. Anything that reads the visible rows,
  an export included, sees only those.
- **PasswordBox** takes a value through UI Automation (ValuePattern), but never gives one back.
- **Owned windows are children of their owner** in the UI Automation tree: look for "Add vehicle - F-200" under the
  main window. The sign-in window, shown before the main window, is top-level.
- **ComboBoxes** select through UI Automation (WPF raises SelectionChanged); an editable ComboBox takes its text
  through the ValuePattern. A ComboBox of objects shown with `DisplayMemberPath` names its items by `ToString()` too.
- **Message boxes and the Save dialog** are Win32 windows, not WPF: `#32770` dialogs with Yes/No/OK buttons and a
  "File name" box.
- **Hyperlinks (v4)** are content elements inside a TextBlock; the AutomationId is on the Hyperlink.

## Generating tests

[`docs/`](docs) holds the test-generation set, modelled on Policy Desk's:

| File | What it is |
|---|---|
| [`docs/fleet-desk-automation-instructions.md`](docs/fleet-desk-automation-instructions.md) | Start here: setup, rules for scripts (locating, acting, waiting, record checks), done criteria |
| [`docs/fleet-desk-knowledge-base.md`](docs/fleet-desk-knowledge-base.md) | The full behaviour reference: every window and element, exact texts, rating rules with worked examples, validation, seed data, the record, options, releases and WPF traps |
| [`docs/fleet-desk-requirements.csv`](docs/fleet-desk-requirements.csv) | 26 requirements, 143 acceptance criteria (Given / When / Then) |
| [`docs/fleet-desk-test-cases.csv`](docs/fleet-desk-test-cases.csv) | 180 test cases traced to the acceptance criteria, with release-proof locators, the `fleetdesk.json` check and the wait strategy |
