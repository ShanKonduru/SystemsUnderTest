# Harbor Mutual Fleet Desk — Knowledge Base

As of 2026-12-06 · Shan Konduru · Companion files: [requirements](fleet-desk-requirements.csv), [test cases](fleet-desk-test-cases.csv)

## Overview

The Harbor Mutual Fleet Desk is a Windows desktop application ("thick client") built as a target for desktop test automation: script generation, script execution and self-healing. Commercial lines agents of the fictitious insurer Harbor Mutual use it to manage the vehicles of fleet policies and rate their premium. It uses no real customer data, has no server and no LLM. It lives in the `SystemsUnderTest` repository in `fleet-desk/`, next to Policy Desk (WinForms), Certificate Desk (native Win32) and Claims Workbench (Electron).

Fleet Desk is the **WPF** member of the set: every window is XAML, and UI Automation sees it through WPF's own automation peers. Each window exercises a WPF control a generated script must drive: a PasswordBox, a Menu with input gestures, a ToolBar, a TreeView, a TabControl, a virtualizing DataGrid, a ListBox with an item template, editable and data-bound ComboBoxes, an asynchronous operation with a ProgressBar, native message boxes and the common Save dialog. Every meaningful action is written to a system of record, `data\fleetdesk.json`, so a test run can be checked against the record, not only against what the screen shows.

| Item | Value |
| --- | --- |
| Executable | `fleet-desk\bin\FleetDesk.exe` (GUI); `fleet-desk\bin\fleetdesk-cli.exe` (console build over the same code, for `--self-test`, `--locator-map` and `--help`) |
| Sign-in | Any user name; password `harbor` (`--password` or `FLEETDESK_PASSWORD` change it) |
| Stack | C#, WPF (XAML), .NET 10; built by `build.bat` with the .NET 10 SDK, warnings as errors |
| Data | `fleet-desk\data\fleetdesk.json` (system of record) and `fleet-desk\data\locator-map.json` (this launch's locators); git-ignored |
| Fixed "today" | 2026-11-03 (`--today`, `FLEETDESK_TODAY`); its year drives the age factor, the year range and the export file name |
| UI Automation | Any native UIA client: pywinauto (`uia` backend, used by the reference suite), FlaUI, WinAppDriver, the Appium "Windows" driver, Inspect.exe |
| Audience | Test engineers, TruAssure pilots, demos of desktop script generation and self-healing |

```mermaid
flowchart LR
    S["Test script<br/>pywinauto, FlaUI, WinAppDriver<br/>or your generator"] -->|"drives the UI<br/>(native UI Automation)"| P["FleetDesk.exe<br/>WPF, .NET 10<br/>UI release v1 v2 v3 v4"]
    S -->|"launch options<br/>--reset --release --today"| P
    P -->|"writes after every change"| D["System of record<br/>data\fleetdesk.json"]
    P -->|"writes at launch and on drift"| M["data\locator-map.json"]
    C["fleetdesk-cli.exe<br/>--locator-map, --self-test"] -->|"ground truth for scoring heals"| M2["locator map JSON"]
    S -->|"verify outcome"| D
```

A script starts the app with launch options (the test hooks), drives it through UI Automation, and checks the outcome in `data\fleetdesk.json`. The console build prints the locator map of any release, which is the ground truth for scoring heals.

### Run it

1. Build: `fleet-desk\build.bat` (needs the .NET 10 SDK). It writes `bin\FleetDesk.exe`, `bin\fleetdesk-cli.exe` and copies `releases.json` to `bin\releases.json` (both exes read it).
2. Launch: `bin\FleetDesk.exe --reset` starts from the seed data. Other options follow, e.g. `bin\FleetDesk.exe --reset --release v3 --latency-ms 300`.
3. The sign-in window opens first, on its own. Sign in with any user name and the password `harbor`; the main window then opens.
4. Close with File > Exit or the main window's close button.
5. Built-in checks: `bin\fleetdesk-cli.exe --self-test` prints one `PASS  <check>` line per check and "all 10 checks passed"; exit code 0 means all passed. The checks cover rating, discount tiers, the seed, validation and its boundaries, the record, CSV quoting, options, every release rule against the real windows (built but not shown) and the locator maps of every release.

## Sign-in

The sign-in window is a top-level window (not owned by the main window), shown before the main window. Its title is "Sign in - Harbor Mutual Fleet Desk" (v2/v3 "Harbor Mutual - Log in", v4 "Fleet Desk 2.0 - Sign in"). Focus starts in User name.

| Element | Control (AutomationId v1) | Behaviour |
| --- | --- | --- |
| User name: | Label, UIA Text (`lblUser`) | Access key Alt+U. v4 "Agent ID:" |
| User name | Edit (`txtUser`), Name "User name:" | Any non-blank text; leading and trailing spaces are trimmed |
| Password: | Label, UIA Text (`lblPassword`) | Access key Alt+P. v4 "Passphrase:" |
| Password | Edit, PasswordBox (`pwdPassword`), Name "Password:" | Must equal the password option exactly (case-sensitive). Takes a value through the Value pattern, never gives one back |
| Error text | Text (`txtSignInError`) | Red. Empty until a message is shown |
| Sign in | Button (`btnSignIn`) | The default button: Enter presses it. v2/v3 "Log in", v4 "Continue" |
| Cancel | Button (`btnCancelSignIn`) | Also Esc. Closes the window and the application |

| Situation | Result |
| --- | --- |
| User name empty or blank | "Enter your user name." Focus to User name. Not counted as an attempt, nothing logged |
| Wrong password (1st or 2nd time) | "Invalid user name or password." Password text selected and focused. Activity `sign_in_failed` "attempt 1 of 3" (then "attempt 2 of 3"), user = the trimmed user name |
| Wrong password the 3rd time | "Too many attempts. Restart Fleet Desk." Sign in and Password are disabled; User name and Cancel still work. Activity `sign_in_failed` "attempt 3 of 3". Only a restart allows another try |
| Correct password | The window closes and the main window opens. Status "Signed in as jdoe.", user text "jdoe". Activity `sign_in` (empty detail). Focus goes to Search. The attempt count returns to 0 |
| Cancel, Esc or the close button | The application exits with code 0. No `sign_in` or `sign_out` is logged (the `launch` row is) |

## Main window

Title "Harbor Mutual Fleet Desk 1.0" (v2/v3 "Fleet Desk 1.1 - Harbor Mutual", v4 "Harbor Mutual Fleet Desk 2.0"). Size 1180 × 740, minimum 900 × 560. From top to bottom: menu bar, toolbar, then the fleet tree (left, 250 px) beside the tab control (right), and the status bar at the bottom.

### Menu bar

The menu bar (`menuMain`) is a WPF Menu. Every menu item has an AutomationId (its x:Name). The shortcut texts are shown in the menu; the shortcuts themselves work anywhere in the main window.

| Menu | Item (v1 Name, AutomationId) | Shortcut | Action |
| --- | --- | --- | --- |
| File (`mnuFile`) | Export schedule... (`mnuExport`) | Ctrl+E | Exports the vehicles shown in the grid (see Export) |
| File | Sign out (`mnuSignOut`) | — | Logs `sign_out`, hides the main window and opens a new sign-in window |
| File | Exit (`mnuExit`) | — | Closes the app at once. No question, no `sign_out` |
| Fleet (`mnuFleet`) | Add vehicle... (`mnuAdd`) | Ctrl+N | Opens the Add vehicle dialog for the fleet shown |
| Fleet | Edit vehicle... (`mnuEdit`) | — | Opens the Edit vehicle dialog for the selected row. Disabled without a selected row |
| Fleet | Remove vehicle (`mnuRemove`) | — | Removes the selected row after a question. Disabled without a selected row |
| Fleet | Rate fleet (`mnuRate`) | F9 | Rates the fleet shown (see Rating). Disabled while a rating runs |
| Help (`mnuHelp`) | About Fleet Desk (`mnuAbout`) | — | Message box titled "About Fleet Desk": "Harbor Mutual Fleet Desk", "Version 1.0, UI release v1", "Today is 2026-11-03" |

The About text names the release in force ("UI release v3") and today; its title "About Fleet Desk" and the line "Version 1.0" are the same in every release. An open WPF menu lists its items twice in UI Automation (under the menu item and in the popup): use the first match.

### Toolbar

The toolbar (`toolMain`) holds five text buttons with AutomationIds, in this order:

| Button (AutomationId v1) | v2/v3 | v4 | Same as |
| --- | --- | --- | --- |
| Add vehicle... (`btnAdd`) | New unit... | Register... | Fleet > Add vehicle... |
| Edit... (`btnEdit`) | Change... | Amend... | Fleet > Edit vehicle... (disabled without a selection) |
| Remove (`btnRemove`) | Delete | Retire | Fleet > Remove vehicle (disabled without a selection) |
| Rate fleet (`btnRate`) | Price fleet | Hyperlink "Quote fleet" | Fleet > Rate fleet |
| Export... (`btnExport`) | Export CSV... | Hyperlink "Download..." | File > Export schedule... |

A separator sits between Remove and Rate fleet.

### Status bar

The status bar holds four TextBlocks, each a Text element with an AutomationId whose Name is its current text.

| AutomationId v1 | Position | Content |
| --- | --- | --- |
| `sbText` | Left | The last status message: "Signed in as agent.", "Added 200-010.", "Rated F-100: 93,133.25 (R-100-001)." |
| `sbFleet` | Right, 1st | The fleet shown: "F-100 Okafor Logistics (HMF-7100)" |
| `sbUser` | Right, 2nd | The signed-in user name: "agent" |
| `sbRelease` | Right, 3rd | "Release v1" (the release in force; it does not mention drift) |

Status messages (exact):

| When | sbText |
| --- | --- |
| Sign-in | Signed in as \<user>. |
| Vehicle added / updated / removed | Added \<unit>. / Updated \<unit>. / Removed \<unit>. |
| Rating starts / ends | Rating \<fleet>... / Rated \<fleet>: \<total> (\<rating id>). |
| Export saved / canceled | Exported \<n> vehicles to \<full path>. / Export canceled. |

### Fleet tree

The tree (`tvFleets`) holds one TreeItem per fleet, named "\<id> · \<name>" with a middle dot (U+00B7): "F-100 · Okafor Logistics", "F-200 · Bello Courier", "F-300 · Novak Construction". Under each, one TreeItem per vehicle class the fleet has, in the order Light, Medium, Heavy, Trailer, named "\<class> (\<count>)".

| Fleet | Class items |
| --- | --- |
| F-100 | Light (15), Medium (10), Heavy (10), Trailer (5) |
| F-200 | Light (3), Medium (3), Heavy (2), Trailer (1) |
| F-300 | Light (99), Medium (65), Heavy (64), Trailer (32) |

- After sign-in F-100 is expanded and selected. F-200 and F-300 are collapsed: their class items exist in UI Automation only after the fleet item has been expanded, and appear a moment later.
- Tree items have no AutomationId in any release; find them by Name.
- Selecting a fleet item shows that fleet everywhere (grid, Drivers, Premium, sbFleet) and clears the class filter. The Search text is kept and applied to the new fleet. No row is selected afterwards.
- Selecting a class item shows the parent fleet with the grid narrowed to that class. sbFleet names the parent fleet; the Premium summary still covers the whole fleet.
- Class counts are updated as soon as a vehicle is added, changes class or is removed.

### Tabs

The tab control (`tabMain`) holds three TabItems with AutomationIds: Vehicles (`tabVehicles`), Drivers (`tabDrivers`), Premium (`tabPremium`). v2/v3: Units, Operators, Pricing; v4: Fleet list, Crew, Quote. Each header has an access key (Alt+V, Alt+D, Alt+P in v1). Vehicles is selected after sign-in.

## Vehicles tab

| Element | Control (AutomationId v1) | Behaviour |
| --- | --- | --- |
| Search: | Label, UIA Text (`lblSearch`) | v4 "Find units:" |
| Search | Edit (`txtSearch`), Name "Search:" | Filters as you type: Unit, VIN, Make or Model contains the trimmed text, ignoring case. Year, Class, Value and Premium are not searched |
| Clear | Button (`btnClearSearch`) | Empties Search. v2/v3 "Reset", v4 Hyperlink "Show all" |
| Count | Text (`txtCount`) | "\<shown> of \<total> vehicles", e.g. "40 of 40 vehicles", "5 of 40 vehicles". Total is the whole fleet |
| Grid | DataGrid (`dgVehicles`) | Read-only, one row selected at a time, column headers only (no row headers), row virtualization |

Grid columns (the same in every release): Unit, VIN, Year, Make, Model, Class, Value (`#,##0`, e.g. 118,000), Hazmat ("True" or "False"), Premium (`#,##0.00`, e.g. 5,540.00). Rows are in record order (new vehicles at the end); clicking a header sorts by that column (the standard grid behaviour, not recorded anywhere).

- **Rows in UI Automation:** each row is a DataItem with no AutomationId whose Name is "HarborMutual.FleetDesk.Core.Vehicle" (the class of the object behind it). Its children are the cells, in column order; a cell's Name is its shown text. Find a row by its first cell (the unit).
- **Virtualization:** the grid creates only the rows on screen plus a few: about 29–30 of F-100's 40 rows exist, and a small part of F-300's 260. A row that has not been created is not in the UI Automation tree. Reach it with Search, by scrolling (Scroll pattern), or through the ItemContainer pattern.
- **Selection:** selecting a row enables Edit... and Remove (toolbar and menu). Choosing another fleet or class item, or removing a vehicle, leaves no row selected and disables them again.
- Double-clicking a row opens the Edit vehicle dialog.

Search facts after a reset:

| Fleet | Search | Count |
| --- | --- | --- |
| F-100 | volvo, VNL, vnl 860 | 5 of 40 vehicles |
| F-100 | ford | 10 of 40 vehicles (Transit Connect and F-650) |
| F-100 | transit, tacoma, champion, great dane | 5 of 40 vehicles |
| F-100 | 100-01 | 10 of 40 vehicles (100-010 to 100-019) |
| F-100 | T2JRPSB7 (part of 100-001's VIN) | 1 of 40 vehicles |
| F-100 | zzz, 2024, Light, 118,000 | 0 of 40 vehicles |
| F-100 > Light (15) | ford | 5 of 40 vehicles |
| F-100 > Heavy (10) | volvo | 5 of 40 vehicles |
| F-200 | volvo | 1 of 9 vehicles |
| F-300 | volvo | 32 of 260 vehicles |
| F-300 | 300-25 / 300-250 | 10 of 260 vehicles / 1 of 260 vehicles |

## Drivers tab

A ListBox (`lbDrivers`) of the fleet's drivers in record order. Each item is a ListItem with no AutomationId, **named after the driver** (the app names the items; a data-bound item would otherwise be named after its class). The item template shows two lines: the name (semi-bold) and "\<license> · \<years> years licensed · \<n> violations", e.g. "A5420799 · 13 years licensed · 0 violations". The list follows the fleet chosen in the tree.

| Fleet | Drivers (in order) |
| --- | --- |
| F-100 | Ben Bello, Chloe Ortega, Dev Whitfield, Elena Okafor, Femi Raman, Grace Becker, Hugo Chen, Iris Novak |
| F-200 | Chloe Novak, Dev Kim, Elena Patel, Femi Bello |
| F-300 | 20 drivers: Dev Raman, Elena Becker, Femi Chen, Grace Novak, Hugo Kim, Iris Patel, Jon Bello, Kemi Ortega, Liam Whitfield, Maya Okafor, Nate Raman, Olu Becker, Priya Chen, Quinn Novak, Rosa Kim, Sam Patel, Tara Bello, Ama Ortega, Ben Whitfield, Chloe Okafor |

## Premium tab

| Label (Text, no AutomationId) | Value (AutomationId v1) | F-100 after a reset |
| --- | --- | --- |
| Vehicles | `valVehicles` | 40 |
| Subtotal | `valSubtotal` | 98,035.00 |
| Fleet discount | `valDiscount` | 5% (4,901.75) |
| Fleet premium (bold) | `valTotal` | 93,133.25 |
| Last rating | `valLastRating` | Not rated yet. |

Below them: **Rate fleet now** (`btnRateNow`; v2/v3 "Price now", v4 "Quote now") and a progress bar (`prgRating`), visible only while a rating runs.

The summary always covers every vehicle of the fleet, whatever the class filter or Search. It is recalculated when a fleet is chosen and after every add, edit and remove. The discount reads "\<rate>% (\<amount>)", e.g. "0% (0.00)", "5% (1,164.25)", "15% (93,393.00)". Last rating reads "Not rated yet." or "\<rating id>: \<total> for \<n> vehicles, \<today> \<hh:mm:ss>", e.g. "R-100-001: 93,133.25 for 40 vehicles, 2026-11-03 14:22:05".

Note the text "Vehicles" appears both as a TabItem (the Vehicles tab) and as a Text label on the Premium tab: match the control type as well as the Name.

## Rating rules

### Vehicle premium

```latex
\text{premium} = \text{round}\Big(\text{round}\big(\text{round}(\text{base} \times \text{age}) + \text{round}(0.35 \times \text{base})_{\text{Heavy hazmat}}\big) + \text{round}(0.015 \times \text{value})\Big)
```

| Factor | Values |
| --- | --- |
| Base premium (a year) | Light 900.00, Medium 1,400.00, Heavy 2,600.00, Trailer 450.00 |
| Age factor (this year − model year; this year = the year of "today", 2026) | Up to 3 years × 1.10 (model years 2023–2027), 4–10 years × 1.00 (2016–2022), over 10 years × 0.85 (2015 and older) |
| Hazardous materials | + 35% of the base (Heavy 910.00), **Heavy only**, added after the age factor. A hazmat flag on another class adds nothing (and the dialog does not allow one) |
| Physical damage | + 1.5% of the vehicle's value |
| Rounding | To cents after every step, half away from zero |

Money is shown as `#,##0.00` (e.g. 5,540.00). The JSON file writes numbers (5540.00) and the CSV export writes `0.00` without a thousands separator.

Worked examples (today 2026-11-03; from the self-test, the seed and the README):

| Vehicle | Calculation | Premium |
| --- | --- | --- |
| 2024 Light, 42,000 | 900.00 × 1.10 = 990.00; + 630.00 | 1,620.00 |
| 2024 Heavy, 120,000, hazmat | 2,600.00 × 1.10 = 2,860.00; + 910.00; + 1,800.00 | 5,570.00 |
| 2024 Heavy, 120,000, no hazmat | 2,860.00 + 1,800.00 | 4,660.00 |
| 2015 Light, 20,000 (11 years) | 900.00 × 0.85 = 765.00; + 300.00 | 1,065.00 |
| 2020 Medium, 50,000, hazmat ticked | 1,400.00 (hazmat ignored); + 750.00 | 2,150.00 |
| 2027 / 2023 Light, 20,000 | 990.00 + 300.00 | 1,290.00 |
| 2022 / 2016 Light, 20,000 | 900.00 + 300.00 | 1,200.00 |
| 2020 Heavy, 100,000 | 2,600.00 + 1,500.00 | 4,100.00 |
| 2020 Trailer, 30,000 | 450.00 + 450.00 | 900.00 |
| 2026 Trailer, 25,000 | 495.00 + 375.00 | 870.00 |
| 2012 Heavy, 90,000, hazmat | 2,210.00 + 910.00 + 1,350.00 | 4,470.00 |
| 2020 Light, 1,001 | 900.00 + 15.015 → 15.02 | 915.02 |
| 2010 Trailer, 1,001 | 382.50 + 15.02 | 397.52 |
| 1990 Trailer, 1,000 (lowest possible) | 382.50 + 15.00 | 397.50 |
| 2027 Heavy, 500,000, hazmat (highest possible) | 2,860.00 + 910.00 + 7,500.00 | 11,270.00 |
| Seed 100-001: 2025 Volvo VNL 860, Heavy, 118,000, hazmat | 2,860.00 + 910.00 + 1,770.00 | 5,540.00 |

Stored premiums are computed when a vehicle is seeded, added or edited, and are not recalculated when the file is loaded.

### Fleet discount and fleet premium

| Vehicles in the fleet | Discount |
| --- | --- |
| 0–9 | 0% |
| 10–49 | 5% |
| 50–99 | 10% |
| 100 or more | 15% |

Subtotal = sum of the vehicle premiums. Discount = round(subtotal × rate). Fleet premium = subtotal − discount. The tier counts every vehicle of the fleet.

| Fleet state | Vehicles | Subtotal | Fleet discount | Fleet premium |
| --- | --- | --- | --- | --- |
| F-100 (seed) | 40 | 98,035.00 | 5% (4,901.75) | 93,133.25 |
| F-200 (seed) | 9 | 21,665.00 | 0% (0.00) | 21,665.00 |
| F-300 (seed) | 260 | 622,620.00 | 15% (93,393.00) | 529,227.00 |
| F-200 + 2024 Light 42,000 (1,620.00): the 10th vehicle | 10 | 23,285.00 | 5% (1,164.25) | 22,120.75 |
| F-200 + 2020 Light 1,001 (915.02) | 10 | 22,580.02 | 5% (1,129.00) | 21,451.02 |
| F-200 − 200-001 (2,390.00) | 8 | 19,275.00 | 0% (0.00) | 19,275.00 |
| F-100 + 2024 Light 42,000 | 41 | 99,655.00 | 5% (4,982.75) | 94,672.25 |
| F-100 + 2024 Heavy 120,000 hazmat (5,570.00) | 41 | 103,605.00 | 5% (5,180.25) | 98,424.75 |
| F-100 with 100-001's hazmat removed (4,630.00) | 40 | 97,125.00 | 5% (4,856.25) | 92,268.75 |
| F-100 − 100-002 (855.00) | 39 | 97,180.00 | 5% (4,859.00) | 92,321.00 |
| F-300 + 2024 Heavy 120,000 hazmat | 261 | 628,190.00 | 15% (94,228.50) | 533,961.50 |
| F-100 with `--today 2027-01-15 --reset` | 40 | 97,320.00 | 5% (4,866.00) | 92,454.00 |

F-200 is one vehicle short of the first tier: adding a 10th vehicle earns 5%, removing it again loses it. The 50 and 100 tiers are checked by the self-test (9, 10, 49, 50, 100 vehicles) and on screen by F-100 (5%) and F-300 (15%).

## Rating a fleet (asynchronous)

**Rate fleet** (toolbar), Fleet > Rate fleet, **F9** and **Rate fleet now** (Premium tab) rate the fleet shown:

1. The status reads "Rating F-100...", the progress bar appears, and Rate fleet (toolbar and menu) and Rate fleet now are disabled. Another rate command while a rating runs does nothing.
2. After `--latency-ms` (default 800 ms; 0 = at once) the rating is stored: `ratings[]` gets `{id, fleet, at, by, vehicles, subtotal, discount_rate, total}` and activity `fleet_rated` "R-100-001: 40 vehicles, 93,133.25" (subject the fleet).
3. The progress bar hides, the buttons are enabled again, the status reads "Rated F-100: 93,133.25 (R-100-001)." and Last rating shows the new rating.

Rating ids are `R-<fleet digits>-<NNN>`, numbered per fleet from 001 (R-100-001, R-100-002, R-200-001, R-300-001). The rating is for the fleet shown when it started: choosing another fleet while it runs does not change that, and the status still names the first fleet. Rating does not depend on the class filter or Search.

## Vehicle dialog (Add and Edit)

An owned modal window, a child of the main window in UI Automation. Titles:

| Mode | v1 | v2/v3 | v4 |
| --- | --- | --- | --- |
| Add | Add vehicle - F-200 | New unit - F-200 | Register unit - F-200 |
| Edit | Edit vehicle 200-001 - F-200 | Change unit 200-001 - F-200 | Amend unit 200-001 - F-200 |

Opened by Ctrl+N, Fleet > Add vehicle... or the toolbar Add vehicle... button (Add), and by Edit..., Fleet > Edit vehicle... or a double-click on a row (Edit). Focus starts in Unit number.

Layout (v1; four columns, label and field pairs):

| Row | Left | Right |
| --- | --- | --- |
| 1 | Unit number | VIN |
| 2 | Year | Class |
| 3 | Make | Model |
| 4 | Value (USD) | Garaging ZIP |
| 5 | Driver | Hazardous materials (check box) |
| 6 | Error text (both columns) | |
| 7 | | Save, Cancel |

In v2–v4 Make ↔ Model and Value (USD) ↔ Garaging ZIP trade places (each Label moves with its field).

| Label (UIA Name of the field) | Field (AutomationId v1) | Values and default |
| --- | --- | --- |
| Unit number: | Edit (`txtUnit`) | Required; at most 10 characters after trimming; unique in the fleet (ignoring case). Empty in Add |
| VIN: | Edit (`txtVin`) | 17 letters and digits without I, O, Q; unique in the fleet. Typed letters are shown in capitals; the VIN is stored in capitals |
| Year: | Edit (`txtYear`) | Whole number, 1990 to this year + 1 (2027) |
| Class: | ComboBox (`cboClass`) | Light, Medium, Heavy, Trailer (items named by the class). Nothing selected in Add |
| Make: | Editable ComboBox (`cboMake`) | List Ford, Freightliner, Great Dane, Isuzu, Kenworth, Peterbilt, Ram, Toyota, Volvo; any typed text is accepted. Set its text through the Value pattern |
| Model: | Edit (`txtModel`) | Required |
| Value (USD): | Edit (`txtValue`) | Whole amount 1,000 to 500,000; thousands commas allowed ("42,000") |
| Garaging ZIP: | Edit (`txtZip`) | Exactly 5 digits |
| Driver: | ComboBox (`cboDriver`) | "(none)" (default), then the fleet's drivers in record order. Shown by name, but every item's UIA Name is "HarborMutual.FleetDesk.Core.Driver": choose by index (0 = (none), 1 = the first driver) or by keyboard |
| Hazardous materials | CheckBox (`chkHazmat`) | Unticked. Enabled only while Class is Heavy; choosing another class unticks and disables it. v2/v3 "Hazmat cargo", v4 "Dangerous goods" |
| Error text | Text (`txtVehicleError`) | Red; the first validation problem |
| Save | Button (`btnSaveVehicle`) | Default button (Enter). v2/v3 "OK", v4 "Apply" |
| Cancel | Button (`btnCancelVehicle`) | Also Esc. Closes without saving |

Each field Label is a Text element with its own AutomationId (`lblUnit`, `lblVin`, `lblYear`, `lblClass`, `lblMake`, `lblModel`, `lblValue`, `lblZip`, `lblDriver`) and an access key (Alt+U, V, Y, C, M, O, A, Z, D).

In Edit mode every field is filled from the vehicle, Driver shows its driver (or "(none)"), and Hazardous materials is ticked for a hazmat vehicle (enabled, since only Heavy vehicles have it).

### Saving

- **Add:** the vehicle is appended to the fleet. Status "Added \<unit>.". Activity `vehicle_added` "\<unit> \<year> \<make> \<model>, premium \<premium>", e.g. "200-010 2024 Ford Transit, premium 1,620.00", subject the fleet id.
- **Edit:** the vehicle is replaced in place (same position). The unit number may change if the new one is not on the fleet. Status "Updated \<unit>." (the new unit). Activity `vehicle_updated` "\<old unit>: \<unit> \<year> \<make> \<model>, premium \<premium>", e.g. "100-001: 100-001 2025 Volvo VNL 860 Sleeper, premium 5,540.00".
- Either way the premium is calculated by the rating rules, the grid, count, tree counts and Premium summary are refreshed, and the saved row is selected and scrolled into view (when it passes the current filter).
- Cancel, Esc or the close button save nothing and log nothing.

### Validation

Validation runs on Save. Only the **first** problem is shown, in the error text; the dialog stays open, nothing is written and nothing is logged. Values are trimmed before they are checked and saved. Order and exact messages:

| # | Field | Rule | Message |
| --- | --- | --- | --- |
| 1 | Unit number | Required | Enter the unit number. |
| 2 | Unit number | At most 10 characters (10 passes, 11 fails) | The unit number is longer than 10 characters. |
| 3 | Unit number | Not already on the fleet (ignoring case; the vehicle's own unit is allowed in Edit) | Unit \<unit> is already on this fleet. |
| 4 | VIN | Exactly 17 of A–Z and 0–9, without I, O, Q (lower case is accepted and capitalised) | The VIN must be 17 letters and digits, without I, O or Q. |
| 5 | VIN | Not already on the same fleet (the vehicle's own VIN is allowed in Edit; another fleet may hold the same VIN) | That VIN is already on this fleet. |
| 6 | Year | Whole number from 1990 to this year + 1 (no sign, no spaces inside) | The year must be from 1990 to 2027. |
| 7 | Make | Required | Enter the make. |
| 8 | Model | Required | Enter the model. |
| 9 | Class | One chosen | Choose a vehicle class. |
| 10 | Value (USD) | Whole number from 1,000 to 500,000; commas are removed first ("500,000" passes; "42000.50", "42k" fail) | The value must be a whole amount from 1,000 to 500,000. |
| 11 | Garaging ZIP | Exactly 5 digits | The garaging ZIP code must be 5 digits. |
| 12 | Hazardous materials | Only on Heavy vehicles | Hazardous materials are for heavy vehicles only. |

The year in message 6 follows `--today`: with `--today 2027-01-15` it reads "The year must be from 1990 to 2028.". Rule 12 cannot be reached through the dialog, which unticks and disables the box for other classes.

Valid VINs for tests (not in the seed): 1FUJGLDR5CLBP8834, 1HGBH41JXMN109186, 2T1BURHE0JC043821, 3AKJHHDR7LSLA1234, 4V4NC9EH5LN223344, 5PVNJ8JV6K4S12345, 1FTBW3XM5HKA12345.

## Remove vehicle

Remove (toolbar) or Fleet > Remove vehicle, with a row selected, shows a native message box titled "Remove vehicle" (every release): "Remove unit 200-001 (2021 Isuzu NPR-HD) from F-200?" with **Yes** and **No**; No is the default (Enter answers No).

- **No:** nothing happens.
- **Yes:** the vehicle leaves the fleet in the record and the grid; status "Removed 200-001."; the count, tree counts and Premium summary are refreshed; activity `vehicle_removed` "200-001" (subject F-200). No row is selected afterwards, so Edit and Remove are disabled.

## Export

Export... (toolbar), File > Export schedule... and **Ctrl+E** export the vehicles **shown in the grid's current view**: the fleet shown, narrowed by the class item and Search if any, in grid order. Rows that the grid has not created (virtualization) are included: F-300 exports all 260 vehicles.

- The Windows common Save dialog (a Win32 `#32770` window, child of the main window) opens, titled "Export the vehicle schedule" in every release, with file types "CSV files (*.csv)" and "All files (*.*)", file name `schedule-<fleet>-<today>.csv` (e.g. `schedule-F-100-2026-11-03.csv`), in the `--export-dir` folder or Documents. Replacing an existing file asks for confirmation (Windows' own prompt).
- **Cancel:** status "Export canceled."; nothing is written or logged.
- **Save:** writes UTF-8 without BOM, CRLF line ends (the last line ends with CRLF too). Header `Unit,VIN,Year,Make,Model,Class,Value,Driver,Hazmat,Premium`, then one line per vehicle: value as a whole number (66000), Driver = the driver's name (empty for none), Hazmat `Yes` or `No`, premium `0.00` without a thousands separator. A cell with a comma, a double quote or a line break is wrapped in double quotes, with quotes doubled: `Smith, "Jo" Trucks` → `"Smith, ""Jo"" Trucks"`.
- Status "Exported 9 vehicles to C:\...\schedule-F-200-2026-11-03.csv." (the full path); activity `schedule_exported` "9 vehicles to \<full path>" (subject the fleet). An empty view writes the header only ("Exported 0 vehicles to ...").

Seed export of F-200 (unfiltered):

```text
Unit,VIN,Year,Make,Model,Class,Value,Driver,Hazmat,Premium
200-001,NG2HEUYPEWTRX4M22,2021,Isuzu,NPR-HD,Medium,66000,Chloe Novak,No,2390.00
200-002,FUMB7YW4ZEPZCX675,2023,Ford,F-650,Medium,61000,Dev Kim,No,2455.00
200-003,Y58MF8SVRGARYRN54,2022,Freightliner,Cascadia,Heavy,101000,Elena Patel,No,4115.00
200-004,8409G3N98P6AH6PLV,2026,Volvo,VNL 860,Heavy,124000,Femi Bello,No,4720.00
200-005,FAPTE8BXHADES7Z4E,2026,Great Dane,Champion,Trailer,31000,,No,960.00
200-006,VTWAL9H2BBK45LL7R,2015,Ram,ProMaster,Light,62000,Dev Kim,No,1695.00
200-007,2218L1ULGWGW4TPZP,2017,Ford,Transit Connect,Light,34000,Elena Patel,No,1410.00
200-008,1KWF0JKEX1P7D7W31,2021,Toyota,Tacoma,Light,55000,Femi Bello,No,1725.00
200-009,S7VR50AM7YUBB1TTG,2020,Isuzu,NPR-HD,Medium,53000,Chloe Novak,No,2195.00
```

## Sign out and exit

- **File > Sign out:** logs `sign_out` (the user, empty detail), hides the main window and opens a new top-level sign-in window (current release texts, User name empty). Signing in shows the main window again as it was (same fleet, filter and tab), with "Signed in as \<user>." and the new user name; activity `sign_in`. Cancel on that window ends the app.
- **File > Exit** or the main window's close button: the app exits at once. No question is asked and no `sign_out` is logged.

```mermaid
stateDiagram-v2
    [*] --> SignIn: launch
    SignIn --> SignIn: wrong password (1st, 2nd)
    SignIn --> Locked: 3rd wrong password
    SignIn --> Main: correct password
    SignIn --> [*]: Cancel / Esc / close
    Locked --> [*]: Cancel / close (restart to retry)
    Main --> SignIn: File > Sign out (sign_out)
    Main --> [*]: File > Exit / close (no sign_out)
```

## Seed data (after `--reset`, today 2026-11-03)

The seed is generated by a deterministic generator (fixed random seeds per fleet), so it is identical after every reset. Premiums are computed with the year of `--today`.

| Fleet | Name | Policy | Vehicles | Units | Drivers | Classes | Hazmat |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F-100 | Okafor Logistics | HMF-7100 | 40 | 100-001 to 100-040 | 8 (F-100-D01 to D08) | Light 15, Medium 10, Heavy 10, Trailer 5 | 100-001, 100-016 |
| F-200 | Bello Courier | HMF-7200 | 9 | 200-001 to 200-009 | 4 (F-200-D01 to D04) | Light 3, Medium 3, Heavy 2, Trailer 1 | none |
| F-300 | Novak Construction | HMF-7300 | 260 | 300-001 to 300-260 | 20 (F-300-D01 to D20) | Light 99, Medium 65, Heavy 64, Trailer 32 | 13 |

The generator cycles through eight models per fleet: Ford Transit Connect (Light), Toyota Tacoma (Light), Isuzu NPR-HD (Medium), Ford F-650 (Medium), Freightliner Cascadia (Heavy), Volvo VNL 860 (Heavy), Great Dane Champion (Trailer), Ram ProMaster (Light). Model years run from 2012 to 2026; values are whole thousands (F-100: 27,000 to 129,000). Trailers have no driver; other vehicles have a driver of their fleet. Only Heavy vehicles can carry hazmat. VINs are unique, 17 characters, and never contain I, O or Q.

F-200 in full (also the seed export above):

| Unit | VIN | Year | Make, model | Class | Value | ZIP | Driver | Premium |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 200-001 | NG2HEUYPEWTRX4M22 | 2021 | Isuzu NPR-HD | Medium | 66,000 | 14752 | F-200-D01 Chloe Novak | 2,390.00 |
| 200-002 | FUMB7YW4ZEPZCX675 | 2023 | Ford F-650 | Medium | 61,000 | 67671 | F-200-D02 Dev Kim | 2,455.00 |
| 200-003 | Y58MF8SVRGARYRN54 | 2022 | Freightliner Cascadia | Heavy | 101,000 | 54254 | F-200-D03 Elena Patel | 4,115.00 |
| 200-004 | 8409G3N98P6AH6PLV | 2026 | Volvo VNL 860 | Heavy | 124,000 | 98120 | F-200-D04 Femi Bello | 4,720.00 |
| 200-005 | FAPTE8BXHADES7Z4E | 2026 | Great Dane Champion | Trailer | 31,000 | 42712 | (none) | 960.00 |
| 200-006 | VTWAL9H2BBK45LL7R | 2015 | Ram ProMaster | Light | 62,000 | 30963 | F-200-D02 Dev Kim | 1,695.00 |
| 200-007 | 2218L1ULGWGW4TPZP | 2017 | Ford Transit Connect | Light | 34,000 | 21933 | F-200-D03 Elena Patel | 1,410.00 |
| 200-008 | 1KWF0JKEX1P7D7W31 | 2021 | Toyota Tacoma | Light | 55,000 | 62276 | F-200-D04 Femi Bello | 1,725.00 |
| 200-009 | S7VR50AM7YUBB1TTG | 2020 | Isuzu NPR-HD | Medium | 53,000 | 16237 | F-200-D01 Chloe Novak | 2,195.00 |

F-100, first rows and anchors:

| Unit | VIN | Year | Make, model | Class | Value | Driver | Hazmat | Premium |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 100-001 | T2JRPSB7U7EZHYLB2 | 2025 | Volvo VNL 860 | Heavy | 118,000 | F-100-D01 Ben Bello | Yes | 5,540.00 |
| 100-002 | 10BAVEHACP5NBULB6 | 2022 | Great Dane Champion | Trailer | 27,000 | (none) | No | 855.00 |
| 100-003 | YPUDUPD9DNS0MF531 | 2015 | Ram ProMaster | Light | 62,000 | F-100-D03 Dev Whitfield | No | 1,695.00 |
| 100-004 | HB4DB1YZLJED5YTLF | 2026 | Ford Transit Connect | Light | 46,000 | F-100-D04 Elena Okafor | No | 1,680.00 |
| 100-005 | BJ7Z8EB6YULY323XV | 2018 | Toyota Tacoma | Light | 30,000 | F-100-D05 Femi Raman | No | 1,350.00 |
| 100-016 | 407TRYM4KXN009AJR | 2020 | Freightliner Cascadia | Heavy | 111,000 | F-100-D08 Iris Novak | Yes | 5,175.00 |
| 100-040 | 4WAKW5TBGEN3LJ2NC | 2025 | Freightliner Cascadia | Heavy | 95,000 | F-100-D08 Iris Novak | No | 4,285.00 |

F-300 anchors: 300-001 2026 Ram ProMaster, Light, 37,000, premium 1,545.00; 300-250 2012 Ford Transit Connect, Light, 61,000, 1,680.00; 300-260 2023 Isuzu NPR-HD, Medium, 84,000, 2,800.00.

Drivers carry `license` (a letter and 7 digits, e.g. A5420799), `years_licensed` and `violations`. F-100: Ben Bello (A5420799, 13 years, 0 violations), Chloe Ortega (B2043074, 22, 1), Dev Whitfield (C2010722, 13, 0), Elena Okafor (D7315205, 9, 0), Femi Raman (E1137646, 18, 0), Grace Becker (F3867725, 17, 0), Hugo Chen (G4800563, 7, 0), Iris Novak (H1552673, 9, 0). F-200: Chloe Novak (A3305410, 4, 2), Dev Kim (B4655372, 4, 0), Elena Patel (C8041844, 26, 1), Femi Bello (D2544693, 14, 0).

Read anything else (other F-100 or F-300 vehicles) from `fleetdesk.json` after a reset rather than hard-coding it.

## System of record: data\fleetdesk.json

The store lives in the `--data` folder (default `fleet-desk\data`). It is written after every change through a temporary file (`fleetdesk.json.tmp`) that replaces the old one, so a reader never sees half a file. It is seeded when the file is missing, is not valid JSON or has no fleets; `--reset` always reseeds and starts a new activity log.

```json
{
  "version": 1,
  "today": "2026-11-03",
  "fleets": [
    {
      "id": "F-200", "name": "Bello Courier", "policy": "HMF-7200",
      "vehicles": [
        {"unit": "200-001", "vin": "NG2HEUYPEWTRX4M22", "year": 2021, "make": "Isuzu", "model": "NPR-HD",
         "class": "Medium", "value": 66000, "garaging_zip": "14752", "driver_id": "F-200-D01",
         "hazmat": false, "premium": 2390.00}
      ],
      "drivers": [
        {"id": "F-200-D01", "name": "Chloe Novak", "license": "A3305410", "years_licensed": 4, "violations": 2}
      ]
    }
  ],
  "ratings": [
    {"id": "R-200-001", "fleet": "F-200", "at": "2026-11-03T14:22:05", "by": "agent", "vehicles": 10,
     "subtotal": 23285.00, "discount_rate": 0.05, "total": 22120.75}
  ],
  "activity": [
    {"seq": 1, "at": "2026-11-03T14:21:40", "user": "system", "kind": "reset", "subject": null,
     "detail": "Seed data: fleets F-100, F-200 and F-300"}
  ]
}
```

- Property names are snake_case; enum values are strings (`"class": "Heavy"`); `driver_id` is null for no driver; `value` and `year` are integers; `premium`, `subtotal`, `total` are numbers with two decimals; `discount_rate` is 0, 0.05, 0.10 or 0.15. The rating stores the discount rate, not the discount amount (amount = round(subtotal × rate)).
- `today` is the day the record was seeded. Every `at` is the fixed today plus the wall-clock time (`2026-11-03T14:22:05`).
- Activity rows: `seq` (1, 2, 3… from a reset, continuing across launches), `at`, `user`, `kind`, `subject` (the fleet id for vehicle, rating and export rows, else null), `detail`.

| Kind | User | Subject | Detail (example) | Written when |
| --- | --- | --- | --- | --- |
| `reset` | system | null | Seed data: fleets F-100, F-200 and F-300 | `--reset`, or a launch with no usable file |
| `launch` | system | null | release v1, seed 1, drift 0 s | Every launch (the seed is the one in use, random when `--release-seed` is not given) |
| `drift` | system | null | generation 1 | Each live-drift rename |
| `sign_in_failed` | the trimmed user name | null | attempt 1 of 3 | Wrong password |
| `sign_in` | user | null | (empty) | Successful sign-in |
| `sign_out` | user | null | (empty) | File > Sign out (not Exit or close) |
| `vehicle_added` | user | fleet | 200-010 2024 Ford Transit, premium 1,620.00 | Add saved |
| `vehicle_updated` | user | fleet | 100-001: 100-001 2025 Volvo VNL 860 Sleeper, premium 5,540.00 | Edit saved |
| `vehicle_removed` | user | fleet | 200-001 | Remove confirmed |
| `fleet_rated` | user | fleet | R-100-001: 40 vehicles, 93,133.25 | A rating finished |
| `schedule_exported` | user | fleet | 9 vehicles to C:\temp\f200.csv | Export saved |

After `--reset` and a sign-in the log holds exactly: 1 `reset`, 2 `launch`, 3 `sign_in` (plus `drift` rows when drift is on).

### Verifying a run

| To prove | Check in fleetdesk.json |
| --- | --- |
| A vehicle was added | The fleet's `vehicles[]` ends with the unit, every field and the premium; activity `vehicle_added` |
| A vehicle was edited | Same position, new fields and premium (and unit, if renamed); activity `vehicle_updated` with the old unit first |
| A vehicle was removed | The unit is gone from `vehicles[]`; activity `vehicle_removed` |
| A fleet was rated | `ratings[]` has the id with vehicles, subtotal, discount_rate and total; activity `fleet_rated` |
| A schedule was exported | The CSV file itself, and activity `schedule_exported` with the count and path |
| Sign-in attempts | `sign_in_failed` rows with "attempt N of 3", then `sign_in` |

## Test hooks: launch options

Every option has an environment variable; the command line wins. An empty variable is ignored. Options also take the form `--name=value`.

| Option | Variable | Default | Purpose |
| --- | --- | --- | --- |
| `--reset` | — | off | Start from the seed (fleets F-100, F-200, F-300, no ratings) and a new activity log |
| `--today YYYY-MM-DD` | `FLEETDESK_TODAY` | 2026-11-03 | Fixed "today": its year drives the age factor and the year range; record dates and the export file name |
| `--data DIR` | `FLEETDESK_DATA` | `fleet-desk\data` | Folder for fleetdesk.json and locator-map.json (created if missing; a relative path is taken from the current folder) |
| `--release v1…v4` | `FLEETDESK_RELEASE` | v1 | UI release (lower case, exactly `v1`, `v2`, `v3` or `v4`) |
| `--release-seed N` | `FLEETDESK_RELEASE_SEED` | random | 0 or more: makes v3/v4 (and drift) AutomationIds repeatable |
| `--drift N` | `FLEETDESK_DRIFT_SECONDS` | 0 | New AutomationIds every N seconds from launch, the sign-in window included (0 = off, else 2–300) |
| `--latency-ms N` | `FLEETDESK_LATENCY_MS` | 800 | Duration of a rating (0–30000) |
| `--password TEXT` | `FLEETDESK_PASSWORD` | harbor | Sign-in password; must not be empty |
| `--export-dir DIR` | `FLEETDESK_EXPORT_DIR` | Documents | Folder the Save dialog opens in |
| `--locator-map R` | — | — | `fleetdesk-cli.exe` only: write release R's locator map as JSON and exit (to the console, or to `--out FILE`) |
| `--out FILE` | — | — | Output file for `--locator-map` |
| `--self-test` | — | — | `fleetdesk-cli.exe`: run the built-in checks and exit (0 = all passed, 1 = a failure) |
| `--help` | — | — | Print the options and exit 0 (`FleetDesk.exe` shows them in a message box) |

Invalid options stop the app with exit code 2. `fleetdesk-cli.exe` prints the message to stderr; `FleetDesk.exe` shows it in a message box titled "Harbor Mutual Fleet Desk" and exits 2 after OK, before any window or record is created. An invalid environment variable gives the message of its option. Messages:

| Input | Message |
| --- | --- |
| `--bogus` | Unknown option --bogus. See --help. |
| `--latency-ms` (no value) | --latency-ms needs a value. |
| `--release v9`, `--release V2` | --release must be one of v1, v2, v3, v4. |
| `--locator-map v9` | --locator-map must be one of v1, v2, v3, v4. |
| `--today 03/11/2026`, `--today 2026-02-30` | --today must be a date like 2026-11-03. |
| `--drift 1` | --drift must be 0 (off) or from 2 to 300. |
| `--drift 301`, `--drift -1` | --drift must be a whole number from 0 to 300. |
| `--latency-ms 30001` | --latency-ms must be a whole number from 0 to 30000. |
| `--release-seed -1` | --release-seed must be a whole number from 0 to 2147483647. |
| `--password=` (empty) | --password must not be empty. |

`fleetdesk-cli.exe` never opens the GUI: with none of `--self-test`, `--locator-map` or `--help` it prints "Nothing to do here: launch FleetDesk.exe (see --help)." and exits 2.

## UI releases, live drift and the locator map (self-healing)

The desk does not heal anything itself: it is the application whose locators break, so a framework's healing can be shown and scored. Every window is written once, in XAML, as v1; every element a test can reach has an `x:Name`, its authored key. When a window is built, the release in force rewrites it. The rules live only in `releases.json` (copied to `bin`). Behaviour, data, messages, message boxes, the Save dialog and status texts never change.

| Locator | v1 Baseline | v2 Redesign | v3 Dynamic | v4 Structural |
| --- | --- | --- | --- | --- |
| AutomationId | The x:Name, e.g. `txtVin` | "fd" + the x:Name with a capital first letter: `fdTxtVin` | "_" + 7 lower-case letters or digits, new on every launch (repeatable with `--release-seed`) | As v3 (the same ids for the same seed) |
| Window titles | Harbor Mutual Fleet Desk 1.0; Sign in - Harbor Mutual Fleet Desk; Add vehicle - F-200 | Fleet Desk 1.1 - Harbor Mutual; Harbor Mutual - Log in; New unit - F-200 | As v2 | Harbor Mutual Fleet Desk 2.0; Fleet Desk 2.0 - Sign in; Register unit - F-200 |
| Button, menu, tab and check box texts | As authored | Reworded (list 1) | As v2 | Reworded differently (list 2) |
| Labels, so the Names of the fields they label | As authored | Unchanged | Unchanged | Reworded (list 3) |
| Layout | As authored | Two pairs swapped: Make ↔ Model, Value (USD) ↔ Garaging ZIP | As v2 | As v2, plus User name ↔ Password |
| Element types | As authored | Unchanged | Unchanged | Rate fleet, Export... and Clear become Hyperlinks |
| Messages, status texts, message boxes, grid columns, data | Stable | Stable | Stable | Stable |

1. **v2/v3 texts:** Sign in → Log in; Add vehicle... (toolbar and menu) → New unit...; Edit... → Change...; Edit vehicle... → Change unit...; Remove → Delete; Remove vehicle → Delete unit; Rate fleet (toolbar and menu) → Price fleet; Rate fleet now → Price now; Export... → Export CSV...; Export schedule... → Export units...; Clear → Reset; Save → OK; tabs Vehicles → Units, Drivers → Operators, Premium → Pricing; Hazardous materials → Hazmat cargo; dialog titles Add vehicle → New unit, Edit vehicle → Change unit. Unchanged: File, Fleet, Help, Sign out, Exit, About Fleet Desk, Cancel, grid columns.
2. **v4 texts:** Sign in → Continue; Add vehicle... → Register...; Edit... → Amend...; Edit vehicle... → Amend unit...; Remove → Retire; Remove vehicle → Retire unit; Rate fleet → Quote fleet; Rate fleet now → Quote now; Export... → Download...; Export schedule... → Download schedule...; Clear → Show all; Save → Apply; tabs Fleet list, Crew, Quote; Hazardous materials → Dangerous goods; titles Register unit, Amend unit.
3. **v4 labels:** User name: → Agent ID:; Password: → Passphrase:; Search: → Find units:; Unit number: → Fleet no.:; VIN: → Chassis no.:; Year: → Model year:; Class: → Weight class:; Make: → Manufacturer:; Model: → Model line:; Value (USD): → Insured value:; Garaging ZIP: → Garage postcode:; Driver: → Operator:.

**v4 hyperlinks:** Rate fleet (toolbar), Export... (toolbar) and Clear (Vehicles tab) are replaced by a TextBlock holding a Hyperlink: "Quote fleet", "Download...", "Show all". UI Automation shows a Text element (no AutomationId) with a Hyperlink child that **carries the AutomationId** and supports Invoke; the original button is collapsed and not to be used. The Hyperlink is enabled and disabled with the button it replaces (Quote fleet is disabled while a rating runs).

**Swaps move controls only:** each Label moves with its field, so the Names (from `LabeledBy`) and the order of the elements in the tree stay right, while position-based healing picks the wrong box. In v2–v4, typing into the box where Value (USD) was in v1 puts the value into Garaging ZIP. Both often pass validation (60601 is a valid value, 42000 a valid ZIP), so the mistake is silent on screen and visible only in `fleetdesk.json` (value 60601, garaging_zip "42000", premium 1,899.02).

### Which release for which kind of healing

| Kind of healing | Use | Why |
| --- | --- | --- |
| Design-time: the tool repairs the saved script once | v2 | Renames are fixed, so a repaired locator keeps working on every later launch |
| Run-time: the tool finds the element live, script unchanged | v3 | AutomationIds change on every launch; `--release-seed` makes a failing run repeatable |
| Run-time, hardest | v4 | Labels, texts, positions and element types change too |
| Run-time, mid-session | `--drift N` | Every AutomationId changes again every N seconds while the script runs, from launch (sign-in included) |

### Choosing a release

1. `--release v2` (or `FLEETDESK_RELEASE=v2`) when launching. There is no switch inside the app.
2. sbRelease shows "Release v2"; the `launch` row names the release and the seed; the About box says "UI release v2".
3. `--release-seed N` fixes v3/v4 random AutomationIds: the same seed gives the same ids on every launch and in `--locator-map`. A launch without a seed logs the seed it drew in its `launch` row, so a failing run can be repeated.

### Live drift

- `--drift N` (2–300 s) starts a timer when the main window is created, before the sign-in window is shown, so the sign-in window is renamed too and `drift` rows can appear before `sign_in`.
- Every N seconds every named element of every open window (sign-in, main, vehicle dialog) gets a new random AutomationId ("_" + 7 characters), on v1 and v2 too. Texts and layout do not change. Tree items, grid rows and driver items never have AutomationIds.
- Each drift logs `drift` "generation N" (user system) and rewrites `data\locator-map.json` with `"generation": N` and `"scheme": "random"`. A window opened later gets the current generation's ids.

### Locator map (scoring heals)

- `bin\fleetdesk-cli.exe --locator-map v2 [--out map.json]` writes release v2's map and exits 0; add `--release-seed N` for v3/v4 to get the ids a launch with the same seed will use.
- The running app writes this launch's map to `data\locator-map.json` at launch (before the sign-in window opens) and after every drift. For v3/v4 without a seed it is the only place the ids are written down.
- Top level: `release`, `scheme` (authored, renamed, random), `seed`, `generation`, `description`, `windows`, `notes`.
- `windows`: `signin` (7 elements), `main` (40) and `vehicle` (22, the Add vehicle dialog for F-100), each with `title` and `controls`, keyed by x:Name, each with `automation_id`, `control_type`, `class_name` (WPF class, or "Hyperlink"), `name` and `swapped_with`.
- The map is ground truth for scoring. A framework under test must not read it to heal.

### Element reference

Every reachable element, by window. v2 AutomationId = "fd" + key with a capital first letter (`btnAdd` → `fdBtnAdd`). "=" means as in the column before.

Sign-in window:

| Key = v1 AutomationId | Control type | Name v1 | Name v2/v3 | Name v4 | Swapped in v4 with |
| --- | --- | --- | --- | --- | --- |
| `lblUser` | Text | User name: | = | Agent ID: | |
| `txtUser` | Edit | User name: | = | Agent ID: | `pwdPassword` |
| `lblPassword` | Text | Password: | = | Passphrase: | |
| `pwdPassword` | Edit | Password: | = | Passphrase: | `txtUser` |
| `txtSignInError` | Text | (the message) | = | = | |
| `btnSignIn` | Button | Sign in | Log in | Continue | |
| `btnCancelSignIn` | Button | Cancel | = | = | |

Main window:

| Key = v1 AutomationId | Control type | Name v1 | Name v2/v3 | Name v4 |
| --- | --- | --- | --- | --- |
| `menuMain` | Menu | | | |
| `mnuFile`, `mnuFleet`, `mnuHelp` | MenuItem | File, Fleet, Help | = | = |
| `mnuExport` | MenuItem | Export schedule... | Export units... | Download schedule... |
| `mnuSignOut`, `mnuExit` | MenuItem | Sign out, Exit | = | = |
| `mnuAdd` | MenuItem | Add vehicle... | New unit... | Register... |
| `mnuEdit` | MenuItem | Edit vehicle... | Change unit... | Amend unit... |
| `mnuRemove` | MenuItem | Remove vehicle | Delete unit | Retire unit |
| `mnuRate` | MenuItem | Rate fleet | Price fleet | Quote fleet |
| `mnuAbout` | MenuItem | About Fleet Desk | = | = |
| `toolMain` | ToolBar | | | |
| `btnAdd` | Button | Add vehicle... | New unit... | Register... |
| `btnEdit` | Button | Edit... | Change... | Amend... |
| `btnRemove` | Button | Remove | Delete | Retire |
| `btnRate` | Button (v4 Hyperlink) | Rate fleet | Price fleet | Quote fleet |
| `btnExport` | Button (v4 Hyperlink) | Export... | Export CSV... | Download... |
| `tvFleets` | Tree | | | |
| `tabMain` | Tab | | | |
| `tabVehicles`, `tabDrivers`, `tabPremium` | TabItem | Vehicles, Drivers, Premium | Units, Operators, Pricing | Fleet list, Crew, Quote |
| `lblSearch` | Text | Search: | = | Find units: |
| `txtSearch` | Edit | Search: | = | Find units: |
| `btnClearSearch` | Button (v4 Hyperlink) | Clear | Reset | Show all |
| `txtCount` | Text | 40 of 40 vehicles | = | = |
| `dgVehicles` | DataGrid | | | |
| `lbDrivers` | List | | | |
| `valVehicles`, `valSubtotal`, `valDiscount`, `valTotal`, `valLastRating` | Text | (the values) | = | = |
| `btnRateNow` | Button | Rate fleet now | Price now | Quote now |
| `prgRating` | ProgressBar | | | |
| `sbText`, `sbFleet`, `sbUser`, `sbRelease` | Text | (the status texts) | = | = |

Vehicle dialog:

| Key = v1 AutomationId | Control type | Name v1 | Name v2/v3 | Name v4 | Swapped (v2–v4) with |
| --- | --- | --- | --- | --- | --- |
| `lblUnit` / `txtUnit` | Text / Edit | Unit number: | = | Fleet no.: | |
| `lblVin` / `txtVin` | Text / Edit | VIN: | = | Chassis no.: | |
| `lblYear` / `txtYear` | Text / Edit | Year: | = | Model year: | |
| `lblClass` / `cboClass` | Text / ComboBox | Class: | = | Weight class: | |
| `lblMake` / `cboMake` | Text / ComboBox (editable) | Make: | = | Manufacturer: | `txtModel` |
| `lblModel` / `txtModel` | Text / Edit | Model: | = | Model line: | `cboMake` |
| `lblValue` / `txtValue` | Text / Edit | Value (USD): | = | Insured value: | `txtZip` |
| `lblZip` / `txtZip` | Text / Edit | Garaging ZIP: | = | Garage postcode: | `txtValue` |
| `lblDriver` / `cboDriver` | Text / ComboBox | Driver: | = | Operator: | |
| `chkHazmat` | CheckBox | Hazardous materials | Hazmat cargo | Dangerous goods | |
| `txtVehicleError` | Text | (the message) | = | = | |
| `btnSaveVehicle` | Button | Save | OK | Apply | |
| `btnCancelVehicle` | Button | Cancel | = | = | |

Windows, tree items, grid rows and cells, driver items, the Premium tab's label texts and the dialogs that are not WPF (message boxes, the Save dialog) have no AutomationId.

### Locators that survive

| Strategy | v1 | v2 | v3 | v4 | Live drift |
| --- | --- | --- | --- | --- | --- |
| AutomationId, absolute path | Yes | No | No | No | No |
| ControlType + Name of a field (from its label) | Yes | Yes | Yes | No: needs synonym or semantic matching | Yes |
| ControlType + Name of a button, menu item, tab or check box | Yes | With v2 wording | With v2 wording | No: wording, and for three buttons the type, change | Yes, at that release's wording |
| Position in the window | Yes | No for swapped fields | No for swapped fields | No | Yes |
| Tree items, rows and driver items by text | Yes | Yes | Yes | Yes | Yes |
| Messages, status texts, message boxes, Save dialog | Yes | Yes | Yes | Yes | Yes |

## WPF automation notes and traps

- **AutomationId = x:Name** on v1 (WPF uses `AutomationProperties.AutomationId`, else the element's Name). Labels are elements too: each Label shows as a **Text** element with its own AutomationId (`lblVin`), and TextBlocks with an x:Name (status texts, Premium values, error texts, the count) are Text elements with AutomationIds whose Name is their text.
- **Field Names come from `LabeledBy`.** The app sets each field's `AutomationProperties.LabeledBy` from the Label that targets it, so a field's Name is its label text without the access-key underscore ("VIN:", "Value (USD):"). A field's Name changes in v4 with its label.
- **Data-bound items are named by `ToString()`** unless the app names them. Grid rows read "HarborMutual.FleetDesk.Core.Vehicle": read the row's cells (its children) instead. Driver ComboBox items in the vehicle dialog all read "HarborMutual.FleetDesk.Core.Driver": choose by index. Driver ListBox items on the Drivers tab are named after the driver by the app.
- **Virtualization:** the DataGrid creates only the rows on screen plus a few (about 29–30 of F-100's 40). A row that does not exist is not in the tree: use Search (the fastest way), scroll, or the ItemContainer pattern. Anything that reads only the created rows sees only those.
- **Tree items appear on expand:** a collapsed fleet item has no children in UI Automation; expand it, then wait for its class items.
- **PasswordBox** is an Edit (IsPassword true) that takes a value through the Value pattern but never reports one back.
- **Owned windows are children of the main window** in the UI Automation tree: the vehicle dialog, message boxes and the Save dialog. The **sign-in window is top-level** (it is shown before the main window, and again after Sign out while the main window is hidden).
- **ComboBoxes** select through UI Automation (SelectionItem pattern; WPF raises SelectionChanged, so Hazardous materials reacts to Class). The editable Make box takes its text through the Value pattern.
- **Menus:** an open WPF menu lists its items twice (under the menu item and in the popup); click the top item first, wait for the item, and use the first match.
- **Message boxes and the Save dialog** are Win32 windows, class `#32770`, not WPF: "Remove vehicle" (Yes / No), "About Fleet Desk" (OK), "Harbor Mutual Fleet Desk" (option errors, OK) and "Export the vehicle schedule" (the common dialog: type the full path into the Edit whose Name starts with "File name", then Enter or Save).
- **Modal windows:** open the vehicle dialog, message boxes and the Save dialog with a mouse click or a keyboard shortcut (Ctrl+N, Ctrl+E), then wait for the window. The reference suite clicks with the mouse for every button that opens one.
- **v4 hyperlinks:** look for a Hyperlink element (inside a Text element) carrying the AutomationId and Name; Invoke it or click it.
- **Tabs:** select a TabItem through SelectionItem (or click it). Only the selected tab's content is shown.
- **Waits:** wait for states, never fixed time. A rating takes `--latency-ms` (800 ms by default, up to 30 s): wait until sbText starts with "Rated \<fleet>", or until Rate fleet is enabled again. After Save in the vehicle dialog, wait for the dialog to close and sbText to read "Added \<unit>.". After choosing a fleet, wait for sbFleet to start with its id. The record is written before the status text changes.

### Recommended locator per element kind

| Element kind | Locator | Notes |
| --- | --- | --- |
| Main window | Top-level window of process FleetDesk.exe whose title matches the release | /^(Harbor Mutual Fleet Desk 1.0\|Fleet Desk 1.1 - Harbor Mutual\|Harbor Mutual Fleet Desk 2.0)$/ |
| Sign-in window | Top-level window of the process | /Sign in\|Log in/ |
| Vehicle dialog | Window under the main window | /^(Add vehicle\|New unit\|Register unit) - F-\d00$/, /^(Edit vehicle\|Change unit\|Amend unit) \S+ - F-\d00$/ |
| Message boxes, Save dialog | Window (#32770) under the main window by title | "Remove vehicle", "About Fleet Desk", "Export the vehicle schedule" |
| Edits, ComboBoxes | ControlType + Name (label text with colon) inside the window | v4 needs list 3; v1/v2 also by AutomationId |
| Check box | CheckBox + Name (own text) | v2 and v4 rewordings |
| Buttons | Button + Name (regex over the release wordings) | In v4 three are Hyperlinks |
| Menu items | MenuItem + Name under the menu bar (first match), or the shortcut | They have AutomationIds too |
| Tabs | TabItem + Name | |
| Fleet and class items | TreeItem + Name ("F-200 · Bello Courier", "Heavy (2)") | Expand first |
| Grid rows | DataItem whose first cell's Name is the unit | Search first in large fleets |
| Driver items | ListItem + Name (the driver's name) | |
| Status and values | AutomationId on v1/v2; on v3/v4 the Text whose Name matches ("Signed in as", "of", "Rated") | Never a fixed position |

## Automation guidance and companion files

Two CSV files turn this knowledge base into a requirements baseline and an automation-ready test suite; every acceptance criterion is covered by at least one test case.

| File (in `fleet-desk/docs/`) | Content | Size |
| --- | --- | --- |
| `fleet-desk-requirements.csv` | 26 user stories (REQ-01 to REQ-26) in 10 epics, one row per acceptance criterion in Given/When/Then form | 143 acceptance criteria |
| `fleet-desk-test-cases.csv` | Test cases traced to requirement and AC ids, with type, priority, level (UI, UI+Data, Data, CLI, UI+CLI), preconditions, data, steps, expected result, UI Automation locators, the fleetdesk.json check, wait strategy, releases and tags | 180 test cases: 102 happy path, 31 negative, 30 edge, 17 boundary |

Locator notation in the test cases: `Edit 'VIN:'` means ControlType Edit with UIA Name "VIN:"; `[id txtVin / fdTxtVin]` gives the v1 / v2 AutomationIds; `Button /^(Rate fleet|Price fleet)$/; v4 Hyperlink 'Quote fleet'` matches the v1, v2/v3 and v4 forms.

### Writing scripts that survive every release

1. Start each test from a known state: launch with `--reset` and an explicit `--release`, `--today` if dates matter, and `--latency-ms` set for the test (300 for speed, 3000 to watch the progress bar). Use `--data` and `--export-dir` with temporary folders to keep runs apart.
2. Find the main window by process, the sign-in window as a top-level window of the process, dialogs under the main window by title pattern, and controls by ControlType + Name inside their window.
3. Use AutomationIds only for v1 and v2. For v3 use Names; for v4 add the v4 wordings or semantic matching, and use the Hyperlinks.
4. Open modal windows with a mouse click or a shortcut, then wait for the window.
5. Reach grid rows through Search or scrolling, never by index; reach class items after expanding their fleet.
6. Wait for states: a status text, an enabled button, a window that appears or closes.
7. Verify outcomes in `data\fleetdesk.json` (fleets, ratings, activity), not only on screen.
8. Score heals against `--locator-map` (with the same `--release-seed`) or `data\locator-map.json`; never let the framework read them.
