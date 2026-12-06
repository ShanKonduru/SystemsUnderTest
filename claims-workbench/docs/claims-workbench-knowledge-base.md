# Harbor Mutual Claims Workbench — Knowledge Base

As of 2026-12-06 · Shan Konduru · Companion files: [requirements](claims-workbench-requirements.csv), [test cases](claims-workbench-test-cases.csv), [automation instructions](claims-workbench-automation-instructions.md)

## Overview

The Harbor Mutual Claims Workbench is an Electron desktop application ("thick client") built as a target for desktop test automation: script generation, script execution and self-healing. Claims adjusters of the fictitious insurer Harbor Mutual use it to work their inbox, price damage estimates, run a fraud screen and approve, refer or deny claims. It uses no real customer data, has no server, no image and no LLM. It lives in the `SystemsUnderTest` repository in `claims-workbench/`, next to Policy Desk (its WinForms counterpart) and the Automation Lab (its web counterpart).

It is a Chromium-based app, so it can be driven three ways: through Playwright's Electron API, through WebdriverIO with the Electron service (chromedriver), and through native Windows UI Automation (pywinauto, FlaUI, WinAppDriver, Inspect). Every meaningful action is written to a system of record, `data\workbench.json`, so a test run can be checked against the record, not only against what the screen shows.

| Item | Value |
| --- | --- |
| Program | `claims-workbench\node_modules\electron\dist\electron.exe .` (the app is the `claims-workbench` folder; `src\main\main.js` is its main process) |
| Launcher | `claims-workbench\start_claims_workbench.bat` (runs `npm ci` once if Electron is missing, then starts the app with the same options); `start_claims_workbench.sh` from Git Bash, macOS or Linux |
| Console | `node cli.js` in `claims-workbench` for `--help`, `--self-test` and `--locator-map` (no window) |
| Sign-in | Users `jlee`, `mchen`, `spatel`; password `harbor` (`--password` or `WORKBENCH_PASSWORD` change it) |
| Stack | Electron 45 (Chromium), plain HTML/CSS/JavaScript windows, Node 22.12 or later (24 recommended) |
| Windows | The main window (sign-in, Inbox, Activity, Options) and one top-level window per open claim |
| Data | `claims-workbench\data\workbench.json` (system of record), `data\locator-map.json` (this launch's locators) and `data\electron\` (Electron's profile); git-ignored |
| Fixed "today" | 2026-11-03 (`--today`, `WORKBENCH_TODAY`): the date of every record timestamp and of the export file name |
| Drivers | Playwright (`_electron.launch`), WebdriverIO + `@wdio/electron-service`, native UI Automation (pywinauto `uia` backend, FlaUI, WinAppDriver, Inspect.exe) |
| Audience | Test engineers, TruAssure pilots, demos of desktop script generation and self-healing on Electron |

```mermaid
flowchart LR
    PW["Playwright<br/>_electron.launch"] -->|"DOM over CDP"| WIN
    PW -->|"electronApp.evaluate:<br/>menus, dialogs"| MP
    WD["WebdriverIO<br/>@wdio/electron-service"] -->|"chromedriver"| WIN
    WD -->|"browser.electron.execute:<br/>menus, dialogs"| MP
    UA["pywinauto, FlaUI,<br/>WinAppDriver, Inspect"] -->|"native UI Automation<br/>(Chromium accessibility tree)"| WIN
    UA -->|"native menu bar,<br/>Save, Open, About"| MP
    MP["Electron main process<br/>launch options, native menu,<br/>Save/Open dialogs, About box,<br/>drift, IPC"] --> WIN["Main window<br/>sign-in, Inbox, Activity, Options<br/>+ one claim window per claim<br/>UI release v1 v2 v3 v4"]
    MP -->|"writes after every change"| D["System of record<br/>data\workbench.json"]
    MP -->|"writes at launch and on drift"| M["data\locator-map.json"]
    C["node cli.js<br/>--locator-map, --self-test"] -->|"ground truth for scoring heals"| M2["locator map JSON"]
```

A script starts the app with launch options (the test hooks), drives the windows, and checks the outcome in `data\workbench.json`. The page content of every window is DOM, which Playwright and WebdriverIO reach directly and UI Automation reaches through Chromium's accessibility tree. The menu bar, the Save and Open dialogs and the About box are native: UI Automation sees them as Windows UI, while Playwright and WebdriverIO can reach them only through the main process. The console prints the locator map of any release, which is the ground truth for scoring heals.

### Run it

1. Install once: `cd claims-workbench` then `npm ci` (downloads Electron and the test tools).
2. Launch: `start_claims_workbench.bat --reset`. Every option goes to the app, so `start_claims_workbench.bat --reset --release v3 --latency-ms 800` works. Starting `node_modules\electron\dist\electron.exe .` from `claims-workbench` takes the same options.
3. The main window opens on the sign-in view. Sign in as `jlee`, `mchen` or `spatel` with the password `harbor`.
4. Close with File > Exit or the main window's close button; both quit the app.
5. Built-in checks: `node cli.js --self-test` prints one `PASS` line per check and "all 17 checks passed"; exit code 0 means all passed. `npm test` runs the unit tests of `src\core` with a 95% coverage gate. Neither needs a display.

## Users and sign-in

The sign-in view fills the main window until someone signs in. Heading "Harbor Mutual Claims Workbench", text "Sign in with your adjuster ID." (both the same in every release).

| User ID | Name | Role | Authority (largest payable they may approve) |
| --- | --- | --- | --- |
| `jlee` | Jordan Lee | Adjuster | 5,000.00 |
| `mchen` | Morgan Chen | Senior adjuster | 25,000.00 |
| `spatel` | Sam Patel | Claims supervisor | no limit |

| Element | Authored id = AutomationId v1 (`data-testid`) | Control (UIA) and Name | Behaviour |
| --- | --- | --- | --- |
| User name | `signin-user` | Edit "User name" (v4 "Adjuster ID") | Trimmed and compared ignoring case: `  JLee ` signs in as `jlee` |
| Password | `signin-password` | Edit, password "Password" (v4 "Passphrase") | Must equal the password option exactly (case-sensitive). Default `harbor` |
| Error | `signin-error` | Text (`role="alert"`) | Empty until a message is shown |
| Sign in | `btn-sign-in` | Button "Sign in" (v2/v3 "Log in", v4 "Continue") | The form's submit button: Enter in either box presses it |

There is no Cancel button: close the window to quit.

| Situation | Result |
| --- | --- |
| User name empty or blank | "Enter your user name." Not counted as an attempt, nothing logged |
| Unknown user name, or wrong password (1st or 2nd time) | "Invalid user name or password." The password text is selected and focused. Activity `sign_in_failed` "attempt 1 of 3" (then "attempt 2 of 3"), user = the typed user name, trimmed and in lower case |
| A wrong attempt the 3rd time | "Too many attempts. Restart the Claims Workbench." Sign in and Password are disabled; User name stays enabled. Activity `sign_in_failed` "attempt 3 of 3". Only a restart allows another try |
| Correct user and password | The main view replaces the sign-in view. Status texts "Signed in as Jordan Lee.", "8 claims", "Jordan Lee (Adjuster)", "Release v1". Activity `sign_in` "Jordan Lee, Adjuster". Focus goes to Search. The Inbox status filter and "Assigned to me" take their values from Options |

The attempt count belongs to the launch: a successful sign-in resets it, signing out does not, and a restart starts at zero.

### Signing out and quitting

- **Sign out** (toolbar button `btn-sign-out`, or File > Sign out) closes every claim window at once (an unsaved estimate is lost without a question), logs `sign_out` (empty detail), disables the signed-in menu items and shows the sign-in view again with the password and the error cleared and the user name kept.
- **File > Exit** and the main window's close button quit the app. They do not log `sign_out`. A claim window that holds an unsaved estimate shows the unsaved-estimate prompt first (see "Unsaved-estimate prompt").

## Main window

Title "Harbor Mutual Claims Workbench 1.0" (v2/v3 "Claims Workbench 1.1 - Harbor Mutual", v4 "Harbor Mutual Claims Workbench 2.0"). Size 1180 × 760, minimum 900 × 600. From top to bottom once signed in: native menu bar, toolbar, two tabs, status bar.

### Menu bar (native)

The menu bar belongs to Electron/Chromium, not to the page: it is not in the DOM. In UI Automation, File, Claims, Tools and Help are Buttons without an Invoke pattern: open a menu with its access key (Alt+F, Alt+C, Alt+T, Alt+H), then invoke the MenuItem. A MenuItem's Name includes its accelerator, e.g. "Export inbox… Ctrl+E". Menu items have no AutomationId in any release. Claim windows have no menu bar, so the shortcuts work in the main window only.

| Menu | Item (v1) | Shortcut | Enabled | Action |
| --- | --- | --- | --- | --- |
| File | Export inbox… | Ctrl+E | Signed in | Same as the Export… button (see Export) |
| File | Sign out | — | Signed in | Same as the Sign out button |
| File | Exit | — | Always | Quits the app |
| Claims | Open selected claim | Ctrl+O | Signed in | Same as Open claim |
| Claims | Find | Ctrl+F | Signed in | Selects the Inbox tab, focuses Search and selects its text |
| Claims | Refresh | F5 | Signed in | Reloads the inbox with the current filters; status "Inbox refreshed." |
| Tools | Options… | — | Signed in | Opens the Options dialog |
| Help | About Claims Workbench | F1 | Always | Native message box (see About box) |

Item wording per release: list 1 and list 2 under "UI releases". "Exit" and "Find" never change.

### Toolbar

A ToolBar named "Claims" (`toolbar`, `role="toolbar"`) with four buttons:

| Button (v1) | Authored id (`data-testid`) | v2/v3 | v4 | Action |
| --- | --- | --- | --- | --- |
| Open claim | `btn-open-claim` | View claim | Details | Opens the selected inbox row; with no selection the status reads "Select a claim first." |
| Refresh | `btn-refresh` | Reload | Sync (a `<div role="button">`) | Reloads the inbox; status "Inbox refreshed." |
| Export… | `btn-export` | Export to CSV… | Download… | Export (opens the native Save dialog) |
| Sign out | `btn-sign-out` | Log out | End session | Signs out |

### Tabs

Two tabs in a Tab named "Views" (`main-tabs`): **Inbox** (`tab-inbox`; v2/v3 "Work queue", v4 "Claims") and **Activity** (`tab-activity`; v2/v3 "Audit trail", v4 "History"). In UI Automation each is a TabItem (select it with the SelectionItem pattern); its panel (`panel-inbox`, `panel-activity`) is a Pane. A hidden panel's elements are not in the accessibility tree. Left and Right arrows on a focused tab move to the other tab. Signing in always selects Inbox.

### Status bar

Four status texts (`role="status"`), in this order. In UI Automation each is a StatusBar; they have no label, so their Name tells them apart poorly; the text is in child Text elements. With Playwright or WebdriverIO read the element's text.

| Position | Authored id (`data-testid`) | Content |
| --- | --- | --- |
| 1 | `status-text` | The last status message, e.g. "Signed in as Jordan Lee.", "Opened CLM-2001.", "Exported 8 claims to C:\temp\inbox.csv." |
| 2 | `status-count` | The number of rows the inbox shows now (after filters): "8 claims", "1 claim", "0 claims" |
| 3 | `status-user` | "Jordan Lee (Adjuster)", "Morgan Chen (Senior adjuster)", "Sam Patel (Claims supervisor)" |
| 4 | `status-release` | "Release v1" (the release only; live drift is not shown) |

Main-window status messages: "Signed in as \<name>.", "Select a claim first.", "Opened \<claim>.", "Inbox refreshed.", "Exported \<n> claim(s) to \<full path>." ("1 claim", otherwise "claims"), "Export canceled.", "Options saved.".

## Inbox tab

| Element | Authored id (`data-testid`) | Control (UIA) and Name | Behaviour |
| --- | --- | --- | --- |
| Search | `filter-text` | Edit "Search" (v4 "Find claims"); placeholder "Claim, policy or policyholder" | Case-insensitive substring of the claim number, policy number or policyholder, after trimming. Filters as you type (the `input` event) |
| Status | `filter-status` | ComboBox "Status" (v4 "Claim status") | All, Open, In review, Referred, Approved, Denied. Filters at once (the `change` event) |
| Assigned to me | `filter-mine` | CheckBox "Assigned to me" (v4 "My claims only") | Only claims whose Assigned to is the signed-in user. Filters at once |
| Table | `inbox-table` (rows in `inbox-rows`) | Table "Claims" | Rows and cells are DataItem elements without ids |

All three filters apply together (AND). The table refreshes by itself when a claim window saves an estimate, approves, refers or denies, keeping the filters. Notes, documents and fraud screens do not change inbox columns.

Columns (the same in every release): Claim, Policyholder, Product, Loss date, Loss type, Status, Assigned to (a user ID), Payable (right-aligned, `#,##0.00`, empty when no estimate was saved).

- **Sorting:** rows start sorted by Claim, ascending. Clicking a column header sorts by it ascending; clicking the same header again reverses it. Rows without a payable always come last. Text is compared character by character (ISO dates sort correctly). Sorting is not recorded.
- **Selecting:** clicking a row or focusing it (Tab into the table) selects it; Arrow Down and Arrow Up move the selection. The selection is cleared at sign-in and when a filter hides the selected row.
- **Opening:** double-click a row, press Enter on a focused row, or select one and press Open claim (or Ctrl+O). The status reads "Opened CLM-2001." and activity `claim_opened` (claim CLM-2001, empty detail) is logged, also when the claim's window was already open.

### Seed data (after `--reset`)

| Claim | Policy | Policyholder | Product | Policy start | Loss date | Reported | Loss type | Deductible | Coverage limit | Parts depreciation | Status | Assigned to | Payable |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CLM-2001 | HMP-1001 | Dana Whitfield | Auto | 2025-06-01 | 2026-10-20 | 2026-10-21 | Collision | 500.00 | 25,000.00 | 20% | Open | jlee | |
| CLM-2002 | HMP-1002 | Okafor & Sons, LLC | Home | 2024-02-15 | 2026-10-12 | 2026-10-14 | Water damage | 1,000.00 | 150,000.00 | 10% | Open | mchen | |
| CLM-2003 | HMP-1003 | Priya Raman | Auto | 2026-10-01 | 2026-10-25 | 2026-10-26 | Theft | 250.00 | 18,000.00 | 0% | Open | jlee | |
| CLM-2004 | HMP-1004 | Luis Ortega | Renters | 2025-01-10 | 2026-08-15 | 2026-10-30 | Theft | 250.00 | 30,000.00 | 15% | Open | jlee | |
| CLM-2005 | HMP-1005 | Grace Kim | Home | 2023-05-20 | 2026-09-28 | 2026-09-29 | Storm | 1,000.00 | 300,000.00 | 10% | In review | mchen | 3,890.00 |
| CLM-2006 | HMP-1006 | Tom Becker | Auto | 2024-11-11 | 2026-10-02 | 2026-10-02 | Glass | 100.00 | 20,000.00 | 0% | Approved | mchen | 340.00 |
| CLM-2007 | HMP-1007 | Aisha Bello | Auto | 2022-03-03 | 2026-09-14 | 2026-09-15 | Collision | 500.00 | 22,000.00 | 10% | Denied | spatel | |
| CLM-2008 | HMP-1008 | Marta Novak | Home | 2025-12-01 | 2026-10-30 | 2026-10-31 | Fire | 2,500.00 | 400,000.00 | 10% | Referred | spatel | 18,100.00 |

What happened (the Summary's description): 2001 "Rear-ended at a junction; bumper, tailgate and lights damaged."; 2002 "Burst pipe in the office kitchen; flooring and cabinets soaked."; 2003 "Vehicle stolen from a station car park; recovered with the stereo and wheels missing."; 2004 "Laptop and camera taken during a break-in while away."; 2005 "Storm tore shingles off the roof; debris in the garden."; 2006 "Stone chip spread across the windshield."; 2007 "Damage from a track day at a racing circuit."; 2008 "Kitchen fire from a pan; cabinets destroyed, smoke through the ground floor."

Saved estimates in the seed:

| Claim | Lines (category, description, quantity × unit cost) | Gross | Depreciation | Net | Deductible | Payable | Screen | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CLM-2005 | Parts "Roof shingles" 1 × 3,200.00; Labour "Roofer" 24 × 65.00; Other "Debris removal" 1 × 450.00 | 5,210.00 | 320.00 | 4,890.00 | 1,000.00 | 3,890.00 | none | — |
| CLM-2006 | Parts "Windshield" 1 × 380.00; Labour "Fitting" 1 × 60.00 | 440.00 | 0.00 | 440.00 | 100.00 | 340.00 | Clear (mchen) | Approved by mchen, PAY-2006 |
| CLM-2007 | none | | | | | | none | Denied by spatel: "Not covered", note "Motorsport use is excluded." |
| CLM-2008 | Parts "Kitchen cabinets" 1 × 14,000.00; Labour "Carpentry" 80 × 70.00; Other "Smoke cleaning" 1 × 2,400.00 | 22,000.00 | 1,400.00 | 20,600.00 | 2,500.00 | 18,100.00 | Clear (jlee), current | Referred to spatel; note by jlee "Over my authority; referred for supervisor approval." |

Seed dates are fixed: they do not move with `--today`.

Useful filter facts (signed in as `jlee`): Search "okafor" → 1 (CLM-2002); "HMP-100" → 8; "clm-2001" → 1; "  kim " → 1 (CLM-2005); "ra" → 2 (CLM-2003, CLM-2005); "e" → 5 (CLM-2001, 2004, 2005, 2006, 2007); "theft" → 0 (loss type is not searched); "zzz" → 0 ("0 claims"). Status Open → 4 (2001–2004); Open + Assigned to me → 3 (2001, 2003, 2004); In review → 1. Assigned to me: jlee 3 (2001, 2003, 2004), mchen 3 (2002, 2005, 2006), spatel 2 (2007, 2008).

Sorting facts: Payable ascending → CLM-2006 (340.00), CLM-2005 (3,890.00), CLM-2008 (18,100.00), then 2001, 2002, 2003, 2004, 2007 (no payable); descending → 2008, 2005, 2006, then the same five. Policyholder ascending → Aisha Bello, Dana Whitfield, Grace Kim, Luis Ortega, Marta Novak, Okafor & Sons, LLC, Priya Raman, Tom Becker.

### Export

Export (the Export… button, File > Export inbox… or Ctrl+E) writes the claims the inbox shows now, that is the ones that pass the three filters.

- The native Windows Save dialog opens, titled "Export the inbox", file type "CSV files (*.csv)", file name `claims-2026-11-03.csv` (from today), in the `--export-dir` folder (else Documents).
- Cancel writes nothing, logs nothing, and the status reads "Export canceled."
- Save writes UTF-8 (no BOM) with CRLF line ends: the header `Claim,Policy,Policyholder,Product,Loss date,Loss type,Status,Assigned to,Payable`, then one line per claim in claim-number order (the record's order, whatever the table's sort). Payable is written as `3890.00` (two decimals, no thousands separator), empty when there is none. A field with a comma, a quote or a line break is wrapped in quotes, with quotes doubled: `Okafor & Sons, LLC` → `"Okafor & Sons, LLC"`.
- Activity `inbox_exported` "8 claims to \<full path>"; status "Exported 8 claims to \<full path>." (one row: "Exported 1 claim to …").

Seed export (no filter):

```text
Claim,Policy,Policyholder,Product,Loss date,Loss type,Status,Assigned to,Payable
CLM-2001,HMP-1001,Dana Whitfield,Auto,2026-10-20,Collision,Open,jlee,
CLM-2002,HMP-1002,"Okafor & Sons, LLC",Home,2026-10-12,Water damage,Open,mchen,
CLM-2003,HMP-1003,Priya Raman,Auto,2026-10-25,Theft,Open,jlee,
CLM-2004,HMP-1004,Luis Ortega,Renters,2026-08-15,Theft,Open,jlee,
CLM-2005,HMP-1005,Grace Kim,Home,2026-09-28,Storm,In review,mchen,3890.00
CLM-2006,HMP-1006,Tom Becker,Auto,2026-10-02,Glass,Approved,mchen,340.00
CLM-2007,HMP-1007,Aisha Bello,Auto,2026-09-14,Collision,Denied,spatel,
CLM-2008,HMP-1008,Marta Novak,Home,2026-10-30,Fire,Referred,spatel,18100.00
```

## Activity tab

The Activity tab (v2/v3 "Audit trail", v4 "History") shows the activity log in a table named "Activity" (`activity-table`, rows in `activity-rows`) with columns When, User, What, Claim, Details, **newest first**. When is the record's timestamp with a space instead of the "T" (`2026-11-03 09:41:07`); What is the activity kind. The table loads when the tab is selected and when **Refresh** (`btn-refresh-activity`; v2/v3 "Reload", v4 "Sync") is pressed; it does not update by itself while it is open.

## Options dialog

Tools > Options… opens an in-page modal dialog (`options-dialog`, a Pane in UI Automation) headed "Options" (the same in every release).

| Element | Authored id (`data-testid`) | Control (UIA) and Name | Default | Effect |
| --- | --- | --- | --- | --- |
| Inbox status at sign-in | `opt-default-status` | ComboBox | All | The Status filter chosen at the next sign-in |
| Show only claims assigned to me | `opt-mine` | CheckBox | Unticked | "Assigned to me" ticked at the next sign-in |
| Ask before closing a claim with an unsaved estimate | `opt-confirm-close` | CheckBox | Ticked | Turns the unsaved-estimate prompt on or off, at once |
| Save | `btn-options-save` | Button "Save" (every release) | — | Saves to `settings` in workbench.json, logs `settings_saved` with the settings as JSON (even when nothing changed), closes, status "Options saved.", focus to Search |
| Cancel | `btn-options-cancel` | Button "Cancel" (also Esc) | — | Closes without saving or logging |

The current inbox filters do not change when Options are saved; the new defaults apply at the next sign-in. The dialog's labels are not reworded in any release.

## About box (native)

Help > About Claims Workbench (F1) shows a native Windows message box (class `#32770`) titled "About Claims Workbench" (v2/v3 "About", v4 "About Workbench 2.0"). Message: the release's main window title ("Harbor Mutual Claims Workbench 1.0"); detail on three lines: "Version 1.0.0, UI release v1", "Today is 2026-11-03", "Electron \<version>". One button, "OK".

## Claim window

Opening a claim opens it in its own top-level window, 980 × 720 (minimum 760 × 560), titled "CLM-2001 - Claim details" (v2/v3 "Claim CLM-2001 - Harbor Mutual", v4 "Claim CLM-2001 - Workbench 2.0"). It has no menu bar. Opening a claim whose window is already open brings that window back (restored if minimized, focused) instead of opening a second one. Several claims can be open at once. Signing out closes them all.

Header: a heading (`claim-heading`, Text) "CLM-2001 · Dana Whitfield"; the status badge (`claim-status`, StatusBar) "Open"; and **Close** (`btn-close-claim`; v2/v3 "Done", v4 "Close claim").

Four tabs in a Tab named "Claim": **Summary** (`tab-summary`; v2/v3 "Overview", v4 "Claim info"), **Estimate** (`tab-estimate`; "Damages", "Costs"), **Decision** (`tab-decision`; "Outcome", "Settle"), **Notes** (`tab-notes`; "Notes & files", "Notes & documents"). Summary is selected when the window opens. A hidden tab's elements are not in the accessibility tree.

The window shows the claim as it was when it opened and after its own actions; it is not refreshed by changes made elsewhere.

### Summary tab

Thirteen read-only Edit boxes, named by their labels:

| Label (UIA Name) | Authored id (`data-testid`) | Example (CLM-2001) |
| --- | --- | --- |
| Policy | `sum-policy` | HMP-1001 |
| Policyholder (v4 "Insured") | `sum-policyholder` | Dana Whitfield |
| Product | `sum-product` | Auto |
| Policy start | `sum-policy-start` | 2025-06-01 |
| Loss date | `sum-loss-date` | 2026-10-20 |
| Reported | `sum-reported` | 2026-10-21 |
| Loss type | `sum-loss-type` | Collision |
| Assigned to | `sum-assigned` | jlee |
| Deductible | `sum-deductible` | 500.00 |
| Coverage limit | `sum-limit` | 25,000.00 |
| Parts depreciation | `sum-depreciation` | 20% |
| Payment reference | `sum-payment-ref` | (empty; PAY-2001 once approved) |
| What happened | `sum-description` (multi-line) | Rear-ended at a junction; bumper, tailgate and lights damaged. |

### Estimate tab

A "New line" group (`line-form`, Group) to add lines, the lines table, the totals and the buttons.

| Element | Authored id (`data-testid`) | Control (UIA) and Name | Behaviour |
| --- | --- | --- | --- |
| Category | `line-category` | ComboBox "Category" (v4 "Type") | Parts (default), Labour, Rental, Other. The Rental option is disabled on claims that are not Auto. The chosen category stays after a line is added |
| Description | `line-description` | Edit "Description" (v4 "Item") | Required, at most 60 characters after trimming (the box accepts up to 80) |
| Quantity | `line-qty` | Edit "Quantity" (v4 "Qty or days") | A whole number from 1 to 999 (days for Rental) |
| Unit cost | `line-unit` | Edit "Unit cost" (v4 "Price each") | 0.01 to 100,000.00, at most 2 decimals; commas are ignored (`1,000.00` = 1000) |
| Add line | `btn-add-line` | Button "Add line" (v2/v3 "Add item"; v4 Hyperlink "Insert item") | Validates the line and adds it |
| Line error | `line-error` | Text (`role="alert"`) | One message at a time |
| Lines | `estimate-table` (rows in `estimate-rows`) | Table "Estimate lines" | Columns Category, Description, Quantity, Unit cost, Amount and a Remove button per row (Button "Remove line 1", "Remove line 2", … ; its text is "Remove") |
| Gross, Depreciation, Net, Deductible, Payable | `est-gross`, `est-depreciation`, `est-net`, `est-deductible`, `est-payable` | StatusBar named by its label (v4 Payable → "Amount payable"); text in a child Text | Live totals of the lines on screen, `#,##0.00` |
| Save estimate | `btn-save-estimate` | Button "Save estimate" (v2/v3 "Save"; v4 `<div role="button">` "Store costs") | Enabled only when the claim may be changed, there are unsaved changes and at least one line |
| Discard changes | `btn-discard` | Button "Discard changes" (v2/v3 "Undo changes", v4 "Revert") | Enabled only when there are unsaved changes |
| Estimate message | `estimate-message` | StatusBar (no label) | "Estimate saved.", "Changes discarded.", or a refusal |

When the claim may not be changed (Approved, Denied, or Referred for anyone but a supervisor), the New line fields, Add line, the Remove buttons and Save estimate are disabled.

#### Adding a line

Add line checks the line; on the first failing rule it shows the message in `line-error` and focuses the field named below. On success the line is appended, Description, Quantity and Unit cost are emptied (Category stays), the line error and the estimate message are cleared, focus returns to Description, the totals are recalculated and the estimate has unsaved changes.

| Order | Rule | Message | Focus |
| --- | --- | --- | --- |
| 1 | Rental on a claim that is not Auto (the option is disabled, so this is only reachable when the category is set some other way) | Rental is only covered on Auto claims. | Category |
| 2 | Description empty after trimming | Enter a description. | Description |
| 3 | Description longer than 60 characters after trimming (60 passes, 61 fails) | The description is longer than 60 characters. | Description |
| 4 | Quantity not a whole number from 1 to 999 (0, 1000, 1.5, blank fail; " 2 " passes) | The quantity must be a whole number from 1 to 999. | Quantity |
| 5 | Unit cost not 0.01–100,000.00 with at most 2 decimals (0, 100000.01, 10.005, abc fail; 0.01 and 100000 pass) | The unit cost must be from 0.01 to 100,000.00. | Unit cost |
| 6 | Rental for more than 30 days (30 passes, 31 fails) | Rental is covered for at most 30 days. | Quantity |
| 7 | Rental above 40.00 a day (40.00 passes, 40.01 fails) | Rental is covered up to 40.00 a day. | Unit cost |

Removing a line (its Remove button) also leaves unsaved changes.

#### Totals

```latex
\begin{aligned}
\text{amount} &= \text{round}(\text{quantity} \times \text{unit cost}) \\
\text{gross} &= \textstyle\sum \text{amount} \\
\text{depreciation} &= \text{round}(\textstyle\sum \text{amount}_{\text{Parts}} \times \text{depreciation\%} / 100) \\
\text{net} &= \text{gross} - \text{depreciation} \\
\text{payable} &= \min(\text{coverage limit}, \max(0, \text{net} - \text{deductible}))
\end{aligned}
```

Every step is rounded to cents, half away from zero. Depreciation applies to Parts lines only. The deductible is the claim's, also when there are no lines (an empty estimate shows 0.00, 0.00, 0.00, the deductible, 0.00). Money is shown as `#,##0.00`; the record stores plain numbers (1170, 1234.5).

Worked examples (from the self-test, the seed and the suites):

| Claim | Lines | Gross | Depreciation | Net | Deductible | Payable | Fraud screen |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CLM-2001 | Parts 1 × 1,200.00; Labour 6 × 85.00; Rental 5 × 40.00 | 1,910.00 | 240.00 | 1,670.00 | 500.00 | **1,170.00** | Clear |
| CLM-2001 | Parts 1 × 1,200.00; Labour 6 × 85.00 | 1,710.00 | 240.00 | 1,470.00 | 500.00 | 970.00 | Clear |
| CLM-2001 | Rental 30 × 40.00 | 1,200.00 | 0.00 | 1,200.00 | 500.00 | 700.00 | Clear |
| CLM-2001 | Other 1 × 5,500.00 | 5,500.00 | 0.00 | 5,500.00 | 500.00 | 5,000.00 (exactly jlee's authority) | Clear |
| CLM-2001 | Other 1 × 5,500.01 | 5,500.01 | 0.00 | 5,500.01 | 500.00 | 5,000.01 (over jlee's authority) | Clear |
| CLM-2001 | Other 1 × 6,000.00 | 6,000.00 | 0.00 | 6,000.00 | 500.00 | 5,500.00 | Clear |
| CLM-2001 | Labour 1 × 100.00 | 100.00 | 0.00 | 100.00 | 500.00 | 0.00 (never below zero) | Clear |
| CLM-2001 | Other 3 × 33.33 | 99.99 | 0.00 | 99.99 | 500.00 | 0.00 | Clear |
| CLM-2001 | Parts 999 × 0.01 | 9.99 | 2.00 (1.998 rounded) | 7.99 | 500.00 | 0.00 | Clear |
| CLM-2001 | Other 1 × 20,000.00 | 20,000.00 | 0.00 | 20,000.00 | 500.00 | 19,500.00 | Clear (net equals 80% of the limit) |
| CLM-2001 | Other 1 × 20,000.01 | 20,000.01 | 0.00 | 20,000.01 | 500.00 | 19,500.01 | Flagged: over 80% |
| CLM-2001 | Parts 1 × 25,000.00 | 25,000.00 | 5,000.00 | 20,000.00 | 500.00 | 19,500.00 | Clear (the rule looks at the net, not the gross) |
| CLM-2001 | Parts 1 × 100,000.00 | 100,000.00 | 20,000.00 | 80,000.00 | 500.00 | 25,000.00 (the coverage limit) | Flagged: over 80% |
| CLM-2002 | Parts 40 × 45.50; Labour 16 × 55.00 | 2,700.00 | 182.00 | 2,518.00 | 1,000.00 | 1,518.00 | Clear |
| CLM-2002 | Other 1 × 26,000.00 | 26,000.00 | 0.00 | 26,000.00 | 1,000.00 | 25,000.00 (exactly mchen's authority) | Clear |
| CLM-2002 | Other 1 × 26,000.01 | 26,000.01 | 0.00 | 26,000.01 | 1,000.00 | 25,000.01 (over mchen's authority) | Clear |
| CLM-2003 | Parts 1 × 800.00 | 800.00 | 0.00 | 800.00 | 250.00 | 550.00 | Flagged: loss within 30 days |
| CLM-2003 | Other 1 × 15,000.00 | 15,000.00 | 0.00 | 15,000.00 | 250.00 | 14,750.00 | Flagged: both reasons below |
| CLM-2003 | Other 1 × 99,000.00 | 99,000.00 | 0.00 | 99,000.00 | 250.00 | 18,000.00 (the coverage limit) | Flagged: both reasons |
| CLM-2004 | Parts 1 × 1,234.50 | 1,234.50 | 185.18 (185.175 rounded up) | 1,049.32 | 250.00 | 799.32 | Flagged: reported late |
| CLM-2004 | Parts 1 × 1,899.00; Parts 1 × 649.99 | 2,548.99 | 382.35 | 2,166.64 | 250.00 | 1,916.64 | Flagged: reported late |

Step by step for CLM-2001's first row: amounts 1,200.00 + 510.00 + 200.00 = gross **1,910.00**; Parts 1,200.00 × 20% = depreciation **240.00**; net 1,910.00 − 240.00 = **1,670.00**; 1,670.00 − 500.00 = **1,170.00**, which is under the 25,000.00 limit.

#### Saving and discarding

- **Save estimate** sends the lines on screen. The claim's lines and payable are replaced; an **Open** claim becomes **In review** (other statuses stay). The estimate message reads "Estimate saved.", the status badge and the Summary refresh, the inbox row updates by itself, and activity `estimate_saved` "3 lines, payable 1,170.00" is logged (the word is always "lines", money as shown on screen).
- A saved estimate that differs from the one the last fraud screen ran on makes that screen out of date: the Decision tab shows "Out of date: the estimate changed." and a new screen is needed. Re-saving identical lines keeps the screen current.
- **Discard changes** puts back the saved lines and totals, reads "Changes discarded." and records nothing.

#### Unsaved-estimate prompt

While the estimate has unsaved changes and Options > "Ask before closing a claim with an unsaved estimate" is ticked (the default), closing the claim window — its Close button, the window's close button, or File > Exit — first shows an in-page modal dialog (`discard-dialog`, a Pane), so every driver can answer it:

| Element | Authored id (`data-testid`) | Text (v1; v2/v3; v4) |
| --- | --- | --- |
| Heading | `discard-heading` | "Unsaved estimate" (every release) |
| Message | — | "Discard the unsaved estimate and close the claim?" (every release) |
| Discard and close | `btn-confirm-discard` | "Discard and close"; "Close without saving"; "Throw away and close" |
| Keep editing | `btn-keep-editing` (focused; also Esc) | "Keep editing"; "Go back"; "Continue editing" |

Discard and close closes the window; the unsaved lines are lost and nothing is recorded. Keep editing closes the dialog and selects the Estimate tab with the lines still there. With the option unticked, or without unsaved changes, the window closes at once. Signing out never asks.

### Decision tab

Two sections.

**Fraud screen:** **Run fraud screen** (`btn-run-screen`; v2/v3 "Run SIU check", v4 Hyperlink "Check for fraud"), a progress bar (`screen-progress`, ProgressBar "Fraud screen progress", visible only while a screen runs), the result (`screen-result`, StatusBar) and the findings (`screen-reasons`, List "Screen findings", one ListItem per reason).

**Decision** (heading "Decision"; v2/v3 "Outcome", v4 "Settle"): the line "Payable \<amount>" (`decision-payable`, StatusBar: the saved payable, or "–" when none) · "Your authority: 5,000.00" (`decision-authority`, StatusBar; "Your authority: no limit" for the supervisor); **Approve payment** (`btn-approve`; v2/v3 "Approve", v4 "Pay claim"), **Refer to supervisor** (`btn-refer`; v2/v3 "Escalate", v4 Hyperlink "Send for approval"), **Deny claim…** (`btn-deny`; v2/v3 "Decline…", v4 "Reject…"); and the decision message (`decision-message`, StatusBar).

#### Fraud screen (asynchronous)

1. **Run fraud screen** is enabled when the claim may be changed, has a saved estimate, and the estimate has no unsaved changes.
2. Pressing it disables it and Approve payment, shows the progress bar, sets the result to "Screening…" and empties the findings.
3. After `--latency-ms` (default 800 ms; 0 = at once) the progress bar hides and the result reads **Clear** or **Flagged**, with one finding per reason. The screen is stored on the claim with the estimate it ran on, and activity `fraud_screened` "Clear" or "Flagged: \<reason>; \<reason>" is logged.

Result texts: "Not screened." (never screened), "Screening…", "Clear", "Flagged", "Out of date: the estimate changed." (the saved estimate changed since the screen).

Fraud rules (all that apply are listed, in this order):

| Rule | Finding |
| --- | --- |
| Loss date less than 30 days after the policy start | Loss within 30 days of the policy start |
| Reported more than 60 days after the loss date | Reported more than 60 days after the loss |
| Net estimate over 80% of the coverage limit (equal passes) | Estimate over 80% of the coverage limit |

No finding: **Clear**; one or more: **Flagged**. From the seed: CLM-2003 (loss 24 days after the policy start) and CLM-2004 (reported 76 days after the loss) are Flagged whatever the estimate; the others are Clear while the net stays at or under 80% of their limit (CLM-2001: 20,000.00; CLM-2002: 120,000.00; CLM-2005: 240,000.00).

#### Approve, refer, deny: when each is allowed

| Situation (checked in this order) | Decision message | Run screen | Approve | Refer | Deny |
| --- | --- | --- | --- | --- | --- |
| The estimate has unsaved changes | Save the estimate first. | Off | Off | Off | as below |
| Approved | Approved: payment PAY-2006. | Off | Off | Off | Off |
| Denied | Denied: Not covered. | Off | Off | Off | Off |
| Referred, user not a supervisor | Referred to a claims supervisor. | Off | Off | Off | Off |
| No saved estimate | Save an estimate first. | Off | Off | Off | On |
| No screen for the saved estimate (none, or out of date) | Run the fraud screen for this estimate. | On | Off | On (not for the supervisor) | On |
| Flagged, user not a supervisor | Flagged by the fraud screen: refer or deny. | On | Off | On | On |
| Payable over the user's authority | Over your authority of 5,000.00: refer to a supervisor. (25,000.00 for mchen) | On | Off | On | On |
| Otherwise | Ready to approve. | On | On | On (not for the supervisor) | On |

Who may change a claim: Open and In review claims, anyone; Referred claims, only the supervisor (`spatel`); Approved and Denied, nobody. The supervisor may approve a Flagged claim and has no authority limit, but cannot refer. Notes and documents can be added by anyone, in any status. Authority boundary: a payable equal to the authority is within it (5,000.00 for jlee, 25,000.00 for mchen).

#### Approve payment

Status **Approved**, decision `{action: "approved", by, at, payment_ref: "PAY-2001"}` (PAY- and the claim's digits), `referred_to` cleared. The badge reads "Approved", the decision message "Approved: payment PAY-2001.", the Summary's Payment reference "PAY-2001"; every decision button is disabled; the inbox row updates by itself. Activity `claim_approved` "payable 970.00, PAY-2001".

#### Refer to supervisor

For adjusters (jlee, mchen) with a saved estimate; it does not need a fraud screen. Status **Referred**, `referred_to` and `assigned_to` = `spatel`. The decision message reads "Referred to a claims supervisor.", Assigned to "spatel", and the adjuster can no longer change the claim. Activity `claim_referred` "to Sam Patel".

#### Deny dialog (in-page)

**Deny claim…** opens an in-page modal dialog (`deny-dialog`, a Pane) headed "Deny claim" (v2/v3 "Decline claim", v4 "Reject claim"). It needs no estimate and is allowed while the estimate has unsaved changes.

| Element | Authored id (`data-testid`) | Control (UIA) and Name | Behaviour |
| --- | --- | --- | --- |
| Reason | `deny-reason` | ComboBox "Reason" (v4 "Denial reason") | Choose… (empty, the default each time the dialog opens), Not covered, Policy lapsed, Fraud suspected, Duplicate claim, Other |
| Note | `deny-note` | Edit, multi-line "Note" (v4 "Explanation") | Optional except for Other; at most 500 characters after trimming (the box accepts 600) |
| Error | `deny-error` | Text (`role="alert"`) | The refusal; the dialog stays open |
| Deny claim | `btn-confirm-deny` | Button "Deny claim" (v2/v3 "Decline claim", v4 "Reject claim") | Submits the dialog |
| Cancel | `btn-cancel-deny` | Button "Cancel" (also Esc) | Closes, focus back on Deny claim…, nothing changes |

| Input | Message |
| --- | --- |
| Reason left at Choose… | Choose a reason. |
| Other with a blank note | Explain the reason in the note. |
| A note of 501 characters or more | The note is longer than 500 characters. |

On success the dialog closes; status **Denied**, decision `{action: "denied", by, at, reason, note}` (note trimmed, "" when none). The decision message reads "Denied: Other." (the reason), every decision button is disabled, the inbox row updates by itself. Activity `claim_denied` "Policy lapsed", or "\<reason>: \<note>" when a note is given, e.g. "Other: Wear and tear, not a sudden escape of water."

Status changes:

```mermaid
stateDiagram-v2
    [*] --> Open: seed
    Open --> In_review: Save estimate
    Open --> Denied: Deny
    In_review --> Referred: Refer (adjuster)
    In_review --> Approved: Approve
    In_review --> Denied: Deny
    Referred --> Approved: Approve (supervisor)
    Referred --> Denied: Deny (supervisor)
    Approved --> [*]
    Denied --> [*]
```

Refer and Approve need a saved estimate, and saving turns an Open claim into In review, so an Open claim is never referred or approved directly. A Referred claim stays Referred when the supervisor saves a new estimate.

### Notes tab

Two sections: Notes and Documents (headings "Notes" — v2/v3 "Notes & files", v4 "Notes & documents" — and "Documents").

| Element | Authored id (`data-testid`) | Control (UIA) and Name | Behaviour |
| --- | --- | --- | --- |
| New note | `note-text` | Edit, multi-line "New note" (v4 "Add a note") | 1–500 characters after trimming (the box accepts 600) |
| Add note | `btn-add-note` | Button "Add note" (v2/v3 "Save note"; v4 `<div role="button">` "Post note") | Saves the note, empties the box |
| Note error | `note-error` | Text (`role="alert"`) | "Write the note first." or "The note is longer than 500 characters." |
| Notes | `notes-list` | List "Notes" | Newest first; each item "2026-11-03 09:41:07 · jlee" and the text |
| Attach document… | `btn-attach` | Button "Attach document…" (v2/v3 "Add file…", v4 "Upload…") | Opens the native Open dialog |
| Documents | `docs-table` (rows in `docs-rows`) | Table "Documents" | Columns File, Size (bytes), Added by; oldest first |

- A note is stored as `{at, by, text}` (text trimmed); activity `note_added` with the first 80 characters of the note.
- **Attach document…** opens the native Windows Open dialog titled "Attach a document", in the `--attach-dir` folder (else Documents), one file. Cancel adds nothing. Open stores `{name, size, at, by}` (the file's name without its folder and its size in bytes; the file itself is not copied) and logs `document_attached` "police-report.pdf (22 bytes)".

## System of record: data\workbench.json

The store lives in the `--data` folder (default `claims-workbench\data`). It is written after every change through a temporary file that replaces the old one, so a reader never sees half a file. It is created with the seed when it is missing or unreadable; `--reset` overwrites it with the seed.

```json
{
  "version": 1,
  "claims": [ { "id": "CLM-2001", "status": "Open", "lines": [], "payable": null, "...": "..." } ],
  "settings": { "default_status": "All", "mine_only": false, "confirm_close": true },
  "activity": [ { "seq": 1, "at": "2026-11-03T09:40:58", "user": "system", "kind": "reset", "claim": null,
                  "detail": "Seed data: claims CLM-2001 to CLM-2008" } ]
}
```

Claim fields: `id`, `policy`, `policyholder`, `product`, `policy_start`, `loss_date`, `reported_date`, `loss_type`, `description`, `deductible`, `limit`, `depreciation_pct`, `status` (Open, In review, Referred, Approved, Denied), `assigned_to`, `lines` (each `{category, description, qty, unit, amount}`), `payable` (number or null), `screen` (`{result, reasons, signature, checked_by, checked_at}` or null), `decision` (`{action: "approved", by, at, payment_ref}` or `{action: "denied", by, at, reason, note}` or null), `notes` (`{at, by, text}`), `documents` (`{name, size, at, by}`), `referred_to` (a user ID or null). Money is a plain JSON number (970, 1234.5); dates are `yyyy-MM-dd`.

Timestamps (`at`, `checked_at`) are the fixed today plus the machine's clock time: `2026-11-03T09:41:07`.

Activity rows have `seq` (1, 2, 3… from a reset), `at`, `user`, `kind`, `claim` (the claim ID or null) and `detail`.

| Kind | User | Claim | Detail (example) | Written when |
| --- | --- | --- | --- | --- |
| `reset` | system | — | Seed data: claims CLM-2001 to CLM-2008 | `--reset`, or no readable record |
| `launch` | system | — | version 1.0.0, release v1, seed 1234567, drift 0 s | Every launch (the seed is the release seed, given or random) |
| `drift` | system | — | generation 1 | Each live-drift rename |
| `sign_in_failed` | the typed user name, trimmed, lower case | — | attempt 1 of 3 | Unknown user or wrong password |
| `sign_in` | user | — | Jordan Lee, Adjuster | Successful sign-in |
| `sign_out` | user | — | (empty) | Sign out (button or menu) |
| `claim_opened` | user | CLM-2001 | (empty) | Every open, also of an already open claim |
| `estimate_saved` | user | CLM-2001 | 3 lines, payable 1,170.00 | Save estimate |
| `fraud_screened` | user | CLM-2003 | Flagged: Loss within 30 days of the policy start | A screen finishes |
| `claim_approved` | user | CLM-2001 | payable 970.00, PAY-2001 | Approve payment |
| `claim_referred` | user | CLM-2001 | to Sam Patel | Refer to supervisor |
| `claim_denied` | user | CLM-2004 | Policy lapsed (or "Other: \<note>") | Deny confirmed |
| `note_added` | user | CLM-2005 | the first 80 characters of the note | Add note |
| `document_attached` | user | CLM-2003 | police-report.pdf (22 bytes) | A file chosen in the Open dialog |
| `inbox_exported` | user | — | 8 claims to C:\temp\export\inbox.csv | Export saved |
| `settings_saved` | user | — | {"default_status":"Open","mine_only":true,"confirm_close":true} | Options saved |

After `--reset` and a sign-in the log holds exactly: 1 `reset`, 2 `launch`, 3 `sign_in`.

### Verifying a run

| To prove | Check in workbench.json |
| --- | --- |
| An estimate was saved | `claims[id].lines` with every line and amount, `payable` = the payable on screen, `status` In review (if it was Open); activity `estimate_saved` |
| A fraud screen ran | `claims[id].screen.result` and `reasons`; activity `fraud_screened` |
| A claim was approved | `status` Approved, `decision.payment_ref` PAY-\<digits>, `payable`; activity `claim_approved` |
| A claim was referred | `status` Referred, `referred_to` and `assigned_to` spatel; activity `claim_referred` |
| A claim was denied | `status` Denied, `decision.reason` and `note`; activity `claim_denied` |
| A note or document was added | `notes[-1]`, `documents[-1]`; activity `note_added`, `document_attached` |
| Options were saved | `settings.*`; activity `settings_saved` |
| An export ran | The CSV file itself, and activity `inbox_exported` |
| A claim was opened | activity `claim_opened` with the claim |

## Test hooks: launch options

Every option has an environment variable; the command line wins. An empty variable is ignored. `--name value` and `--name=value` both work. Options the workbench does not know are left to Electron and Chromium (drivers add switches of their own), so a misspelt option is ignored rather than refused: check spellings with `node cli.js --help`.

| Option | Variable | Default | Purpose |
| --- | --- | --- | --- |
| `--reset` | — | off | Start from the seed (claims CLM-2001 to CLM-2008, default options) and a new activity log |
| `--today YYYY-MM-DD` | `WORKBENCH_TODAY` | 2026-11-03 | Fixed "today": the date of every timestamp, the export file name, the About box |
| `--data DIR` | `WORKBENCH_DATA` | `claims-workbench\data` | Folder for workbench.json, locator-map.json and Electron's profile (created if missing) |
| `--release v1…v4` | `WORKBENCH_RELEASE` | v1 | UI release (lower case) |
| `--release-seed N` | `WORKBENCH_RELEASE_SEED` | random | 0 to 2147483647: makes v3/v4 (and drift) random ids repeatable |
| `--drift N` | `WORKBENCH_DRIFT_SECONDS` | 0 | Rename every element every N seconds from launch, in every window (0 = off, else 2–300) |
| `--latency-ms N` | `WORKBENCH_LATENCY_MS` | 800 | How long the fraud screen takes (0–30000) |
| `--password TEXT` | `WORKBENCH_PASSWORD` | harbor | Sign-in password; must not be empty |
| `--export-dir DIR` | `WORKBENCH_EXPORT_DIR` | Documents | Folder the Save dialog of Export opens in |
| `--attach-dir DIR` | `WORKBENCH_ATTACH_DIR` | Documents | Folder the Open dialog of Attach document… opens in |
| `--locator-map R` | — | — | Write release R's locator map as JSON and exit (with `--out FILE`, else to the console) |
| `--out FILE` | — | — | Output file for `--locator-map` |
| `--self-test` | — | — | Run the built-in checks and exit (0 = all passed, 1 = a failure) |
| `--help` | — | — | Print the options and exit 0 |

A bad value of a known option stops the app with exit code 2 and the message on stderr. A bad environment variable is reported under its option's name. Messages:

| Input | Message |
| --- | --- |
| `--release v9` (or `V2`) | --release must be one of v1, v2, v3, v4. |
| `--drift 1` (or `WORKBENCH_DRIFT_SECONDS=1`) | --drift must be 0 (off) or from 2 to 300. |
| `--drift 301` | --drift must be a whole number from 0 to 300. |
| `--latency-ms 30001` | --latency-ms must be a whole number from 0 to 30000. |
| `--release-seed -1` | --release-seed must be a whole number from 0 to 2147483647. |
| `--today 03/11/2026` (or `2026-02-30`) | --today must be a date like 2026-11-03. |
| `--latency-ms` (no value, last argument) | --latency-ms needs a value. |
| `--password ""` | --password must not be empty. |

### Console: node cli.js

Run from `claims-workbench`. It never opens a window, so the output reaches the console and the exit code can be awaited.

- `node cli.js --help`: the option list, exit 0.
- `node cli.js --self-test`: 17 checks (rounding, the CLM-2001 example, seeded estimates, payable bounds, line validation, the fraud screen, authority, CSV quoting, the record, lockout, the approve and refer flows, deny, every release rule, random names, locator maps…), one `PASS` line each, then "all 17 checks passed"; exit 0, or 1 with a `FAIL` line.
- `node cli.js --locator-map v2 [--release-seed N] [--out FILE]`: the map as JSON, exit 0.
- `node cli.js` with nothing to do: "Nothing to do here: launch the app with npx electron . (see --help)." exit 2. Bad option values: the message above, exit 2.

## UI releases, live drift and the locator map (self-healing)

The workbench does not heal anything itself: it is the application whose locators break, so a framework's healing can be shown and scored. Each window is written once, as v1, and rewritten when it loads for the selected release. The rules live only in `releases.json`, which the windows, the native menu and the locator map all read through one naming function. Behaviour, data, messages, status texts and the record never change.

| Locator | v1 Baseline | v2 Redesign | v3 Dynamic | v4 Structural |
| --- | --- | --- | --- | --- |
| HTML id = UIA AutomationId | As authored, e.g. `line-qty` | Renamed: `hm` + PascalCase, `hmLineQty` | `_` + 7 random characters, new on every launch (repeatable with `--release-seed`), e.g. `_1rg6iqn` | As v3 |
| `data-testid` | As authored (`line-qty`) | Unchanged (`line-qty`) | None | None |
| Window titles | Harbor Mutual Claims Workbench 1.0; CLM-2001 - Claim details | Claims Workbench 1.1 - Harbor Mutual; Claim CLM-2001 - Harbor Mutual | As v2 | Harbor Mutual Claims Workbench 2.0; Claim CLM-2001 - Workbench 2.0 |
| Button, tab, heading, dialog and menu texts | As authored | Reworded (list 1) | As v2 | Reworded differently (list 2) |
| Field labels, so the accessible names of edits, lists, check boxes and totals | As authored | Unchanged | Unchanged | Reworded (list 3) |
| Layout | As authored | Two pairs swapped: Quantity ↔ Unit cost, Search ↔ Status | As v2 | As v2, plus User name ↔ Password |
| Element types | As authored | Unchanged | Unchanged | 6 buttons become links (UIA Hyperlink) or `<div role="button">` (UIA Button) |
| Messages, status texts, column headers, data, record | Stable | Stable | Stable | Stable |

1. **v2/v3 texts (list 1):** Sign in → Log in; Open claim → View claim; Refresh → Reload (toolbar, Activity and menu); Export… → Export to CSV…; Sign out → Log out (button and menu); Inbox → Work queue; Activity → Audit trail; Close → Done; Summary → Overview; Estimate → Damages; Decision → Outcome (tab and heading); Notes → Notes & files (tab and heading); Add line → Add item; Save estimate → Save; Discard changes → Undo changes; Run fraud screen → Run SIU check; Approve payment → Approve; Refer to supervisor → Escalate; Deny claim… → Decline…; Deny claim (dialog heading and button) → Decline claim; Add note → Save note; Attach document… → Add file…; Discard and close → Close without saving; Keep editing → Go back. Menus: Export inbox… → Export queue…; Open selected claim → View selected claim; Options… → Preferences…; About Claims Workbench → About (also the About box title). Unchanged: Exit, Find, the Options dialog (heading "Options", Save, Cancel), Cancel in the Deny dialog, the sign-in heading, "Fraud screen", "Documents", "Unsaved estimate", "New line", "Remove", every column header.
2. **v4 texts (list 2):** Sign in → Continue; Open claim → Details; Refresh → Sync; Export… → Download…; Sign out → End session; Inbox → Claims; Activity → History; Close → Close claim; Summary → Claim info; Estimate → Costs; Decision → Settle; Notes → Notes & documents; Add line → Insert item; Save estimate → Store costs; Discard changes → Revert; Run fraud screen → Check for fraud; Approve payment → Pay claim; Refer to supervisor → Send for approval; Deny claim… → Reject…; Deny claim → Reject claim; Add note → Post note; Attach document… → Upload…; Discard and close → Throw away and close; Keep editing → Continue editing. Menus: Export inbox… → Download claims…; Open selected claim → Claim details; Options… → Settings…; About Claims Workbench → About Workbench 2.0.
3. **v4 labels (list 3):** User name → Adjuster ID; Password → Passphrase; Search → Find claims; Status → Claim status; Category → Type; Description → Item; Quantity → Qty or days; Unit cost → Price each; Reason → Denial reason; Note → Explanation; New note → Add a note; Policyholder (Summary) → Insured; Payable (the total) → Amount payable; Assigned to me → My claims only. Not reworded: the other Summary labels (Assigned to included), Gross, Depreciation, Net, Deductible, the Options labels.

v4 element types: **Add line**, **Run fraud screen** and **Refer to supervisor** become links (`<a href="#">`, UIA Hyperlink, ARIA role link); **Refresh** (toolbar), **Save estimate** and **Add note** become `<div role="button" tabindex="0">` (UIA Button). Both still click, take the keyboard (Enter, and Space for the div) and honour disabled, which they show as `aria-disabled="true"`. The Activity tab's Refresh stays a real button.

Swaps move elements in the page: the names stay with their fields, but the visual order and the tab order change. Quantity and Unit cost trade places, and their product is the same, so a position-based heal can still show the right amount while the record holds `qty` and `unit` the wrong way round; a 5-day rental at 40.00 typed by position becomes 40 days at 5.00 and is refused ("Rental is covered for at most 30 days."). The estimate table's columns do not move.

### Which release for which kind of healing

| Kind of healing | Use | Why |
| --- | --- | --- |
| Design-time: the tool repairs the saved script once | v2 | Renames are fixed, so a repaired locator keeps working on every later launch; `data-testid` still works |
| Run-time: the tool finds the element live, script unchanged | v3 | Ids change on every launch and `data-testid` is gone; `--release-seed` makes a failing run repeatable |
| Run-time, hardest | v4 | Labels, texts, positions and element types change too |
| Run-time, mid-session | `--drift N` | Every id changes again every N seconds while the script runs, from launch (sign-in included), and `data-testid` disappears |

### Choosing a release

1. `--release v2` (or `WORKBENCH_RELEASE=v2`) when launching. There is no switch inside the app.
2. The status bar shows "Release v2"; the `launch` row names the release and the seed; the About box says "UI release v2".
3. `--release-seed N` fixes v3/v4 random ids: the same seed gives the same ids on every launch and in `--locator-map`. v3 and v4 launched with the same seed use the same ids.

### Live drift

- `--drift N` (2–300 s) starts a timer when the app is ready, before anyone signs in. Every N seconds: the drift generation goes up by one, `data\locator-map.json` is rewritten, activity `drift` "generation N" (user system) is logged, and every open window renames every element's id to a new random one (the first drift included, on v1 and v2 too) and drops every `data-testid`. Texts, labels, layout and behaviour do not change.
- Claim windows opened after a drift get the current generation's names.
- The status bar does not show drift; the `launch` row says "drift 10 s".

### Locator map (scoring heals)

- `node cli.js --locator-map v2 [--release-seed N] [--out map.json]` writes release v2's map and exits; add `--release-seed N` for v3/v4 to get the ids a launch with the same seed uses (without it a random seed is chosen and printed in the map).
- The running app writes this launch's map to `data\locator-map.json` at launch and after every drift. For v3/v4 without a seed this file is the only place the actual ids are known.
- Top level: `release`, `scheme` (authored, renamed, random), `seed`, `generation` (the drift generation), `description`, `windows`, `menu`, `notes`.
- `windows.workbench` (47 elements) and `windows.claim` (79 elements), each with `title` (the claim title as a template with `{claim}`) and `elements`, keyed by the authored v1 id: `id`, `testid` (null in v3/v4 and after a drift), `tag` (`a` or `div` for v4's retyped buttons), `role`, `uia_control_type` (null for elements UI Automation folds into their parent), `name` (the expected accessible name), `text`, `swapped_with` (on the swapped field wrappers, e.g. `field-line-qty` ↔ `field-line-unit`).
- `menu`: each top menu's items, keyed by the v1 wording, with this release's wording.
- Rows (inbox, estimate, activity, documents) have no ids and are not in the map: find them by their cells' text.
- The map is ground truth for scoring. A framework under test must not read it to heal.

### Locators that survive

| Strategy | v1 | v2 | v3 | v4 | Live drift |
| --- | --- | --- | --- | --- | --- |
| HTML id / AutomationId, absolute XPath | Yes | No | No | No | No |
| `data-testid` | Yes | Yes | No | No | No |
| Role + accessible name of a field (from its label) | Yes | Yes | Yes | No: needs list 3 or semantic matching | Yes |
| Role + name of a button, tab or menu item | Yes | With list 1 wording | With list 1 wording | No: list 2 wording, and six change role | Yes, at that release's wording |
| Position in the window | Yes | No for swapped fields | No for swapped fields | No | Yes |
| Messages, status texts, column headers, Summary labels except Policyholder | Yes | Yes | Yes | Yes | Yes |

## Automation notes and traps

**All drivers**

- **Two kinds of window.** Each claim opens in its own top-level window ("CLM-2001 - Claim details" in v1). Switch to it after opening, and back to the main window for the inbox. Opening an open claim brings its window back rather than opening a second one.
- **Native vs in-page.** The menu bar, the Save and Open dialogs and the About box are Windows UI, outside the DOM. Options, the Deny dialog and the unsaved-estimate prompt are in-page dialogs with ids.
- **The fraud screen is asynchronous** (`--latency-ms`): wait for the result to read Clear or Flagged, never sleep.
- **Rows have no ids.** Find an inbox, estimate, activity or document row by its cells' text (the inbox row by its claim number).
- **Status texts:** wait for the exact text, e.g. "Estimate saved.", "Opened CLM-2001.", "Exported 8 claims to …".
- **Buttons are disabled, not hidden,** when an action is not allowed: check enabled states.
- **v4 retyped buttons** report disabled through `aria-disabled`, not the `disabled` attribute.

**Playwright**

- Launch with `_electron.launch({ args: [<claims-workbench folder>, "--reset", ...] })`; `firstWindow()` is the main window; a claim window arrives as the app's `window` event (`Promise.all([app.waitForEvent("window"), row.dblclick()])`).
- Native menus and dialogs are reachable only in the main process: click a menu item with `electronApp.evaluate(({ Menu }) => ...)` (find the item by label, call its `click`), and answer the Save and Open dialogs by replacing `dialog.showSaveDialog` / `showOpenDialog` before the click. The suite's `menu()` and `answerDialogs()` do this.
- `electronApp.close()` waits for windows to close, and a claim window with an unsaved estimate asks first: end a test with `app.exit()` from the main process, as the suite's fixture does.
- `getByTestId` works on v1 and v2 only; `getByRole` / `getByLabel` work in every release with the right wording.

**WebdriverIO**

- Point `appBinaryPath` at `node_modules\electron\dist\electron.exe` and pass the app as `--app=<src\main\main.js>`: chromedriver cannot follow the `electron.cmd` shim, and it puts its start URL where Electron looks for the app.
- Each window is a window handle: `browser.getWindowHandles()` / `switchToWindow()`; the first handle is the main window.
- `browser.reloadSession()` relaunches the app, but the service's main-process bridge (`browser.electron.execute`) does not reconnect: use one app per spec file and sign out between tests (sign-out closes the claim windows).
- `clearValue()` fires no `input` event, so the inbox does not refilter: type the change (select all, Backspace).
- `isEnabled()` on v4's links and `<div role="button">` is always true (WebDriver only knows the `disabled` attribute): read `aria-disabled`.
- Wrong passwords in one app count towards the lock for every later test in that app.

**UI Automation (pywinauto `uia`, FlaUI, WinAppDriver, Inspect)**

- The app turns on Chromium's accessibility tree, and an element's HTML id is its AutomationId — but only for elements with a semantic role (inputs, buttons, selects, tables, tabs, headings, lists, progress, `role="status"`, `role="alert"`, dialogs, the toolbar). Plain `div`, `span`, `section` and `form` are folded into their parent: the field wrappers (`field-…`), `view-signin` and `view-main` cannot be found.
- A status element (`role="status"` or `<output>`: the status bar texts, the claim's status badge, the totals, the screen result, the decision texts) is a **StatusBar** whose Name is its label (Gross, Payable…) or empty; its text is in child Text elements.
- **Drop-downs:** the options are not in the tree while the list is closed. Focus the ComboBox and type the option's text; check its Value.
- **The menu bar** is Chromium's own: File/Claims/Tools/Help are Buttons without an Invoke pattern. Open a menu with its access key (Alt+F), then invoke the MenuItem; item Names include the accelerator ("Export inbox… Ctrl+E"), so match the start of the Name. A newly focused window can miss the first Alt key: retry.
- **Save and Open** are the real Windows file dialogs ("Export the inbox", "Attach a document"): type the full path in the "File name" box, check it is there, press Enter, then wait for the dialog to close. A value set through the Value pattern can be ignored by the dialog. The suite clicks Export with the mouse rather than invoking it, because the button opens a native modal.
- **Tabs** are TabItems: select them (SelectionItem pattern). A hidden tab's elements are not in the tree.
- **Rows and cells** are DataItem elements; a cell's Name is its text. Find the cell whose Name is the claim number; its parent is the row. Focusing a row selects it.
- **Windows:** find them by process; the main window by its title, claim windows by the claim number in theirs.
- **Edits:** set their value through the Value pattern; Chromium fires the page's `input` event, so the inbox refilters.

### Recommended locator per element kind

| Element kind | Locator | Notes |
| --- | --- | --- |
| Main window | Window of the app's process whose title matches /Claims Workbench/ | Title changes per release |
| Claim window | Window whose title contains the claim number | "CLM-2001 - Claim details", "Claim CLM-2001 - Harbor Mutual", "Claim CLM-2001 - Workbench 2.0" |
| Edits, drop-downs, check boxes | Role + accessible name (the label text, no colon) inside the window | v4 needs list 3; v1/v2 also by id, v1/v2 by `data-testid` |
| Buttons, tabs | Role + name (regex over the release wordings) | In v4 three are links and three `<div role="button">` |
| Menu items | Playwright/WebdriverIO: main-process `Menu` by label; UIA: access key, then MenuItem whose Name starts with the label | No id |
| Status texts | Main window: status elements by position (1 text, 2 count, 3 user, 4 release), or by expected text | No name |
| Totals | Status (StatusBar) named Gross, Depreciation, Net, Deductible, Payable (v4 Amount payable) | Text in child Text |
| In-page dialogs | Dialog by heading: "Options", /^(Deny claim\|Decline claim\|Reject claim)$/, "Unsaved estimate" | Pane in UIA |
| Native dialogs | Window "Export the inbox", "Attach a document", About box by release title | Outside the DOM |
| Rows | The row containing the cell with the claim number (inbox), description (estimate) or file name (documents) | No ids |

## Baseline suites

Three suites drive the same 19 tests, each its own way: sign-in and lockout, inbox filters, export through the Save dialog and through the native menu, estimate totals and their boundaries, line validation, the fraud screen, approve, refer, deny, cross-window refresh, reopening an open claim, notes and their label, attaching through the Open dialog, sign-out, and the unsaved-estimate prompt. Each checks the record as well as the screen.

| Suite | Folder | Locators (so it breaks on) | Run |
| --- | --- | --- | --- |
| Playwright (TypeScript) | `tests-playwright` (`workbench.ts` fixtures and screen objects, `specs\*.spec.ts`) | `data-testid` (passes v1 and v2, breaks on v3 and v4) | `npx playwright test -c tests-playwright` (a fresh app per test, about 1 minute) |
| WebdriverIO (Mocha) | `tests-wdio` (`workbench.mjs` helpers, `specs\*.spec.mjs`, `wdio.conf.mjs`) | HTML ids (passes v1, breaks on v2–v4) | `npx wdio run tests-wdio/wdio.conf.mjs` (a fresh app per spec file, about 2 minutes) |
| pywinauto (pytest) | `tests-pywinauto` (`screens\`, `tests\`) | AutomationIds (passes v1, breaks on v2–v4) | `.venv\Scripts\python -m pytest` in `tests-pywinauto` (a fresh app per test, about 5 minutes); `--release v2` to see it break |

`WORKBENCH_RELEASE=v2` runs the Playwright or WebdriverIO suite against another release. The Playwright and WebdriverIO suites drive the app without the mouse; the pywinauto suite types and focuses windows, and a native Save or Open dialog takes the keyboard: give it an unlocked desktop and don't run two GUI suites on the same desktop at once.

## Automation guidance and companion files

Two CSV files turn this knowledge base into a requirements baseline and an automation-ready test suite; every acceptance criterion is covered by at least one test case.

| File (in `claims-workbench/docs/`) | Content | Size |
| --- | --- | --- |
| `claims-workbench-requirements.csv` | 32 user stories (REQ-01 to REQ-32) in 11 epics, one row per acceptance criterion in Given/When/Then form | 146 acceptance criteria |
| `claims-workbench-test-cases.csv` | Test cases traced to requirement and AC ids, with type, priority, level (UI, UI+Data, Data, CLI, UI+CLI), preconditions, data, steps, expected result, release-proof locators for all three drivers, the workbench.json check, wait strategy, releases and tags | 176 test cases: 95 happy path, 30 negative, 30 edge, 21 boundary |

Locator notation in the test cases (one notation for Playwright, WebdriverIO and UI Automation):

- `textbox 'Quantity' (v4 'Qty or days')` means the element with ARIA role textbox and accessible name "Quantity": Playwright `getByRole("textbox", { name: "Quantity" })` or `getByLabel("Quantity")`, WebdriverIO `$("aria/Quantity")`, UI Automation ControlType Edit with Name "Quantity".
- `button /^(Save estimate|Save|Store costs)$/` matches the v1, v2/v3 and v4 wordings of a button's name.
- `[testid line-qty]` is the `data-testid` (v1 and v2 only); `[id line-qty / hmLineQty]` gives the v1 / v2 HTML ids, which are also the UIA AutomationIds. v3/v4 ids are random: use role + name.
- Role → UIA ControlType: textbox and password → Edit; searchbox → Edit; combobox → ComboBox; checkbox → CheckBox; button → Button; link → Hyperlink; tab → TabItem; tablist → Tab; table → Table; row and cell → DataItem; list → List; listitem → ListItem; status → StatusBar (text in child Text); alert → Text; heading → Text; progressbar → ProgressBar; dialog (in-page) → Pane; Window → a top-level window.
- `password 'Password'` is the password box: it has no ARIA role, so use Playwright `getByLabel("Password")`, WebdriverIO `$("aria/Password")`, UIA Edit "Password".
- Native elements: `Window 'Export the inbox' > Edit 'File name:'`; `menu File > 'Export inbox…'` (Playwright/WebdriverIO: main-process `Menu` item by label; UIA: Alt+F, MenuItem whose Name starts with the label).

### Writing scripts that survive every release

1. Start each test from a known state: launch with `--reset` and an explicit `--release`, `--data` with a temporary folder, `--export-dir` and `--attach-dir` with temporary folders, and `--latency-ms` set for the test (800 to see the progress bar; 300 or 0 for speed).
2. Find the main window by process, claim windows by the claim number in their title, and elements by role + accessible name inside their window.
3. Use `data-testid` only for v1 and v2 and ids only for v1 and v2. For v3 use names; for v4 add the list 2 and list 3 wordings or semantic matching, and expect three links and three `<div role="button">`.
4. Reach the native menu and file dialogs the way your driver can: through the main process (Playwright, WebdriverIO) or the keyboard and the dialog's File name box (UI Automation).
5. Wait for states: the screen result, an enabled button, a window that appears or closes, a status text.
6. Verify outcomes in `data\workbench.json` (claims, settings, activity), not only on screen.
7. Score heals against `--locator-map` (with the same `--release-seed`) or `data\locator-map.json`; never let the framework read them.
