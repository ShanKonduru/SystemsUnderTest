# PharmacyAssist (system under test)

A demo **automated dispensing cabinet** station for a hospital pharmacy (the fictitious Harbor Health Pharmacy). A
pharmacist signs in with a finger, a badge or a password, finds a medicine by name or by scanning its barcode, sees
exactly where it is (cabinet, section, drawer and bin), and dispenses it to a patient or a nurse. The touch screen
guides them through the cabinet step by step. The station's hardware (two cabinets, a fingerprint reader, an RFID
badge reader and a barcode scanner) is a **digital twin**, so the whole station runs on one machine and a test can
act on the hardware the way a person would. No LLM.

```
 Windows desktop                         Docker (docker-compose.yml)
 ┌──────────────────────────┐  HTTP     ┌───────────────────────┐  HTTP     ┌──────────────────────────────┐
 │ PharmacyAssist.exe       │ ────────► │ pharmacy-server :8600 │ ────────► │ pharmacy-twin :8610          │
 │ WinForms touch client    │           │ rules, record (SQLite)│           │ cabinets, readers, simulator │
 │ (client\)                │           │ planted defects       │ ◄──────── │ page (twin.json)             │
 └──────────────────────────┘           └───────────────────────┘  events   └──────────────────────────────┘
                                                                                ▲ fingers, badges, barcodes:
                                                                                │ the simulator page or a test
```

| Part | What it is | Where |
|---|---|---|
| Digital twin | Two cabinets (3 sections × 4 drawers × 6 bins each) that enforce the physical order of access and keep their own counts; three readers that report what they read as events; a web simulator page | `pharmacy_assist/twin/`, container `pharmacy-twin`, http://127.0.0.1:8610 |
| Server | Sign-in, medicine search, the dispensing rules, the system of record, the planted defects. Drives the twin | `pharmacy_assist/server/`, container `pharmacy-server`, http://127.0.0.1:8600 |
| Touch client | A thin WinForms front end (C# 5, built with the compiler that ships with Windows). Every rule is the server's; it shows the server's messages as sent | `client/` |
| UI suite | pytest + pywinauto. It drives the client and acts on the hardware through the twin's API, then checks both records | `uitests/` |

A WinForms window cannot run in a container, so the client runs on the Windows desktop. Everything it talks to is in
containers. The server and the twin are one image (`harbor-pharmacy-assist`) with two roles.

## Run it

The quickest way to see the twin and the server working, then try the station yourself:

```bat
pharmacy-assist\launch_station.bat             :: containers up, 9 HTTP checks, then the simulator and the client
pharmacy-assist\launch_station.bat --check     :: containers up and the checks only (exit 1 if one fails)
pharmacy-assist\launch_station.bat --uitests   :: the checks, then the desktop UI suite (takes the mouse; resets data)
pharmacy-assist\launch_station.bat --down      :: stop the containers
```

`launch_station.sh` does the same from Git Bash, Linux or macOS (the client and `--uitests` need Windows). The
checks need no mouse: both services healthy, the server reading the twin, a scan lighting the bins and opening nothing,
and a password sign-in finding the medicine by barcode.

```bat
pharmacy-assist\start_pharmacy_assist.bat              :: containers up, then build and launch the client
pharmacy-assist\start_pharmacy_assist.bat --local      :: the twin and the server from .venv instead of Docker
pharmacy-assist\start_pharmacy_assist.bat --release v3 --drift 10
```

Then open the simulator at **http://127.0.0.1:8610**. There you place a finger, tap a badge or scan a package, and
watch the cabinet unlock, the section light, the drawer open and the bin's lid lift as the client guides you.

Containers only: `docker compose -f pharmacy-assist/docker-compose.yml up -d --build` (from the repo root). Settings
come from the root `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `PHARMACY_PORT`, `TWIN_PORT` | `8600`, `8610` | Host ports (bound to 127.0.0.1) |
| `PHARMACY_TODAY` | `2026-11-03` | Fixed "today" in the record |
| `PHARMACY_PASSWORD` | `harbor` | Every seeded user's password |
| `PHARMACY_TWIN_URL` | `http://pharmacy-twin:8610` | Where the server finds the hardware (point it at a proxy to observe) |
| `PHARMACY_SANDBOX_TOKEN`, `TWIN_SANDBOX_TOKEN` | empty | Test-control endpoints; empty refuses them all |
| `PHARMACY_DEFECTS` | empty | **Test runs only.** Planted defects (below) |
| `PHARMACY_DATA_DIR`, `TWIN_DATA_DIR` | `./data/server`, `./data/twin` | `pharmacy.db` and `twin.json`, readable from the host |

The client's options (`client\bin\PharmacyAssist.exe --help`; each one also has a `PHARMACYASSIST_*` variable):
`--server URL` (default `http://127.0.0.1:8600`), `--release v1|v2|v3|v4`, `--release-seed N`, `--drift N`,
`--poll-ms N`, `--data DIR` (for the live locator map), and on `pharmacyassist-cli.exe`, `--self-test` and
`--locator-map R [--out F]`.

## Seed data (a contract)

| Users (password `harbor`) | Role | Fingerprint | Badge |
|---|---|---|---|
| `apatel` Asha Patel | Pharmacist | `FP-1001` | `04A1B2C3` |
| `mchen` Marcus Chen | Pharmacist | `FP-1002` | `04D4E5F6` |
| `lgarcia` Lena Garcia | Technician | `FP-1003` | `04778899` |
| `tbrooks` Tom Brooks | Pharmacist, **disabled** | `FP-1004` | `04CAFE01` |

The simulator also offers a finger (`FP-9999`), a badge (`04000000`) and a package (`0099999999999`) that nobody knows.

| Medicine | Barcode | Schedule | Bin(s) and count |
|---|---|---|---|
| Amoxicillin 500 mg capsule | 0312345000011 | | A-1-1-01: 40 |
| Ibuprofen 400 mg tablet | 0312345000028 | | A-1-2-03: 120, A-3-3-05: 60 |
| Lisinopril 10 mg tablet | 0312345000035 | | A-1-3-02: 60 |
| Metformin 500 mg tablet | 3612345000042 | | A-2-1-05: 80 |
| Atorvastatin 20 mg tablet | 3612345000059 | | A-2-2-01: 45 |
| Omeprazole 20 mg capsule | 3612345000066 | | A-2-4-06: 30 |
| Acetaminophen 500 mg tablet | 3612345000073 | | A-3-1-02: 200 |
| Ondansetron 4 mg orally disintegrating tablet | 3612345000080 | | A-3-2-04: 3 (low) |
| Insulin glargine 100 units/mL pen | 3612345000097 | | A-3-4-01: 0 (out of stock) |
| Oxycodone 5 mg tablet | 0312345000103 | CII | B-1-1-01: 25 |
| Morphine 2 mg/mL injection | 3612345000110 | CII | B-1-2-02: 10 |
| Lorazepam 1 mg tablet | 3612345000127 | CIV | B-2-1-03: 20 |

A bin id `A-1-2-03` is cabinet A, section 1, drawer 2, bin 3. Recipients: patients P-10021 Ruth Alvarez (Room 304),
P-10022 Daniel Kim (Room 312) and P-10023 Grace Okafor (Room 318), and nurses N-201 Sam Rivera (Ward 3 East) and
N-202 Priya Nair (ICU).

## Business rules

| Rule | Value |
|---|---|
| Password sign-in | Three wrong passwords lock that user name (until a reset). A disabled user cannot sign in or witness by any method |
| Finger and badge | The twin reports only what it read. The server identifies the user and posts a station event carrying a one-time ticket, which the client exchanges for a session |
| Search | At least 2 letters, any case, anywhere in name, strength or form. A typed number of 8+ digits is treated as a barcode. A scan searches at once |
| Dispense | One open dispense per user. Quantity 1 to 10, at most what the bin holds; an empty bin is refused. Technicians cannot dispense Schedule II |
| Witness | Controlled substances (CII, CIV) need a second, different, active pharmacist, by password, finger or badge, before the cabinet opens |
| Guiding light | A scanned package lights the bins that hold it on the twin (and outlines their drawer, section and cabinet) before anything is unlocked; the light moves on the next scan and goes out when a cabinet is unlocked or closed |
| Guided steps | Cabinet (unlock), then section (lit), drawer (opens), bin (lid opens): in that order, each enforced by the server and again by the twin |
| Confirm | The twin takes the quantity from the open bin and closes and locks everything; the record's count goes down. Controlled: a blind count of what is left; a count that differs from the record is a **discrepancy**, recorded but not blocking |
| Cancel and sign-out | Close and lock the cabinet; nothing is dispensed |

## The two records

A test should check outcomes against both, not against the screen alone:

- **The server's** (`data/server/pharmacy.db`, or `GET /sandbox/status`): `stock`, `dispenses` (with witness, count
  and discrepancy), `sessions`, and `activity` (`sign_in`, `sign_in_failed`, `identified`, `identify_failed`,
  `barcode_scanned`, `search`, `dispense_started`, `witness_verified`, `witness_refused`, `cabinet_step`,
  `dispense_completed`, `count_discrepancy`, `dispense_cancelled`, `sign_out`, ...).
- **The twin's** (`data/twin/twin.json`, `GET /api/state`, or `GET /sandbox/status`): what is really in each bin,
  which door is unlocked, what is lit or open, and its own log.

The API is listed at the top of [`server/app.py`](pharmacy_assist/server/app.py) and
[`twin/app.py`](pharmacy_assist/twin/app.py).

## Planted defects

`PHARMACY_DEFECTS=a,b` (on the server) turns on deliberate bugs, so a test suite can show it catches them. They are
off by default. An unknown name is refused. The server never reveals which are on. All of them live in
`server/service.py`. The twin has none: it is the ground truth.

| Defect | What goes wrong | Caught by (`uitests/`) |
|---|---|---|
| `location_off_by_one` | The location shown, and the bin the cabinet is told to open, is one bin to the right | `test_search_shows_where_the_medicine_is` |
| `stock_not_decremented` | A completed dispense leaves the record's count unchanged (the twin's bin is right) | `test_guided_dispense_to_a_patient` |
| `barcode_leading_zero` | Barcodes that start with 0 are not found | `test_scanned_barcode_finds_the_medicine` |
| `search_case_sensitive` | Name search only matches the exact capitalisation | `test_search_ignores_case` |
| `witness_same_user` | The dispensing pharmacist can witness their own controlled substance | `test_controlled_substance_needs_another_pharmacist` |
| `no_lockout` | Password sign-in never locks | `test_three_wrong_passwords_lock_the_account` |
| `disabled_badge_accepted` | A disabled user's badge still signs in | `test_disabled_badge_is_refused` |
| `step_order_unenforced` | All four tiles are enabled at once (the twin still refuses out of order) | `test_tiles_open_one_at_a_time` |

## UI releases and self-healing

The client uses policy-desk's release layer. Every control is created through `ReleaseUi` with its authored v1 name,
and [`client/releases.json`](client/releases.json) (the only place release rules live) changes it per release:

| Release | What changes |
|---|---|
| v1 | Nothing: the client as written |
| v2 | Every AutomationId renamed, button and window texts changed, user name ↔ password and recipient ↔ quantity swapped |
| v3 | v2, plus a random AutomationId on every launch (`--release-seed` makes it repeatable) |
| v4 | v3, plus reworded labels, five buttons turned into link labels and the witness fields swapped |

`--drift N` renames every control every N seconds. The live locator map (`<data>\locator-map.json`) and
`pharmacyassist-cli.exe --locator-map R` give the ground truth for scoring heals.

## Develop and test

```bat
cd pharmacy-assist
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest pytest-cov ruff
.venv\Scripts\ruff check pharmacy_assist tests
.venv\Scripts\python -m pytest -q --cov                 :: offline, server + twin in process, 95% gate

client\build.bat                                       :: csc, warnings are errors
client\bin\pharmacyassist-cli.exe --self-test

cd uitests                                             :: needs an interactive desktop
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q                      :: starts its own server and twin from ..\.venv
.venv\Scripts\python -m pytest -q --server-url http://127.0.0.1:8600 --twin-url http://127.0.0.1:8610
                                                       :: against the containers (set both sandbox tokens)
.venv\Scripts\python tools\defect_matrix.py            :: clean run, then each defect must be caught
```

The UI suite takes over the mouse and keyboard while it runs. To keep your own desktop free, let CI run it: the
`ui-pharmacy-assist` job in `.github/workflows/ci.yml` runs the suite and the defect matrix on a GitHub Windows
runner, which has its own desktop. A Windows Sandbox or a Hyper-V virtual machine works too.

Desktop automation traps the suite handles (see `uitests/screens/base.py`):

- An empty WinForms label borrows the preceding label's text as its UI Automation Name. The client pins each status
  label's accessible name to its own text.
- A modal dialog (the witness) is listed under the window that owns it, and a cached search can miss it while it
  opens. The suite asks UI Automation again on each poll.
