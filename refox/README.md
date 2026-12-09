# RefOx: simulated connected pulse oximeter (system under test)

> **RefOx is FICTITIOUS. It is not a medical device, it has not been validated, it must never be used on
> people or to make any clinical decision.** It exists only so that V&V tooling (the VandV4MedTec
> workbench) has a realistic system to test: requirements, hazards, scenarios, failing tests and builds.

Design source: `VandV4MedTec/docs/04-reference-device.md` and the starter design data in
`VandV4MedTec/demo/refox-starter/` (keys such as SYS-07, SW-SIG-09, TC-SIG-03 and SE-02 match it).
RefOx lives in the `refox/` folder of the SystemsUnderTest repository (it came in with its history); its
releases are tagged `refox-v1.0.0` and `refox-v1.1.0`. This first slice is Python only. The C/Zephyr firmware and the Flutter app in docs/04 §4 come later; the
Python modules here are written the way that firmware logic would be.

| Element (starter key) | Module | What it does |
|---|---|---|
| SE-01 sensor front-end (simulated) | `refox/sim/` | Deterministic, seeded red/IR PPG from versioned scenario files: SpO2 ramps, pulse rate, perfusion, motion artefact, probe off |
| SE-02 signal processing | `refox/sigproc/` | SpO2 (ratio of ratios, `110 - 25 R`), pulse rate (beat detection), perfusion index, signal-quality index (SQI), suppression (SW-SIG-09) |
| SE-03 alarm manager | `refox/alarm/` | Low-SpO2 high-priority alarm (SYS-07, SW-ALM-02; default limit 88 %, configurable 85-95 % since 1.1.0), medium-priority probe-off alarm (1.1.0), two-step silence with 2-min reactivation (USE-02) |
| SE-04 companion app (model) | `refox/app/` | The app's "data stale" / "disconnected" banner logic (SW-APP-05) |

`refox/device.py` wires SE-01 → SE-02 → SE-03, one measurement per second.

## Run

```bat
cd refox
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[test]" pytest-cov ruff
.venv\Scripts\ruff check refox tests tools
.venv\Scripts\python -m pytest --junitxml=junit.xml
.venv\Scripts\python -m refox run scenarios\functional\FN-DESAT-085.json
```

Linux/macOS: the same with `.venv/bin/python`. The suite is offline and takes a few seconds.

**Some tests fail on purpose.** The 1.x releases carry planted defects so that the workbench has real
failures to import, trace and assess. The answer key is not in this repository.

## Tests and automation refs

pytest's JUnit `classname` is the module path and `name` is the test function, so each test's ref is
`<classname>::<name>`:

| Automation ref | Verifies | Test case |
|---|---|---|
| `tests.test_accuracy::test_arms_over_scenario_set` | SW-SIG-03: Arms <= 3 % over 70-100 % on reference set RSS-1.0.0 | TC-SIG-03 |
| `tests.test_accuracy::test_perfusion_index_range` | PI reported within 20 % of the scenario's | — |
| `tests.test_alarm::test_low_spo2_alarm_within_10s` | SYS-07 / SW-ALM-02: SpO2 driven to 85 % (default limit: 90 % in 1.0.0, 88 % from 1.1.0), high-priority alarm signal <= 10 s after the true crossing | TC-SYS-07 |
| `tests.test_alarm::test_alarm_at_exact_5s_condition_boundary` | SYS-07: SpO2 at the limit for exactly 5 s raises the alarm | TC-ALM-02 (boundary) |
| `tests.test_alarm::test_no_alarm_for_4s_below_limit` | SYS-07: 4 s below the limit does not alarm | — |
| `tests.test_alarm::test_no_low_spo2_alarm_on_suppressed_values` | Suppressed values do not drive the alarm | — |
| `tests.test_alarm::test_silence_requires_two_steps` | USE-02: one press does nothing; press + confirm silences for 2 min | TC-USE-02 |
| `tests.test_alarm::test_confirm_without_press_does_not_silence` | USE-02 negative | — |
| `tests.test_alarm::test_low_spo2_default_limit_is_88` | 1.1.0: default limit 88 % | — |
| `tests.test_alarm::test_low_spo2_limit_configurable_85_to_95` | 1.1.0: alarm follows a limit set within 85-95 % | — |
| `tests.test_alarm::test_low_spo2_limit_outside_range_rejected` | 1.1.0: limits outside 85-95 % refused | — |
| `tests.test_alarm::test_probe_off_medium_priority_alarm` | 1.1.0: probe off → medium-priority PROBE_OFF, no low-SpO2 alarm | — |
| `tests.test_alarm::test_no_probe_off_alarm_on_motion` | 1.1.0: motion is not probe-off | — |
| `tests.test_suppression::test_suppression_on_poor_signal` | SW-SIG-09: 12 s of motion (SQI < 0.4) → "signal inadequate", no value | TC-SIG-09 |
| `tests.test_suppression::test_no_suppression_within_10s_of_poor_signal` | SW-SIG-09: 8 s of motion is not suppressed | — |
| `tests.test_suppression::test_signal_loss_reports_inadequate_and_no_value` | Probe off → no value | — |
| `tests.test_pulse_rate::test_pr_accuracy_over_claimed_range` | Claim: PR 30-240 bpm within ±3 bpm or ±3 % | — |
| `tests.test_staleness::test_stale_banner_after_15s_without_data` | SW-APP-05 | TC-APP-05 |
| `tests.test_staleness::test_stale_banner_after_reconnect_without_data` | SW-APP-05 after a BLE reconnect | — |
| `tests.test_staleness::test_no_banner_while_data_flows`, `test_disconnected_banner_while_link_down` | SW-APP-05 | — |
| `tests.test_simulator::*` | SE-01 determinism and scenario validation | — |

## Scenarios

`scenarios/` holds versioned JSON scenario files (schema `refox.scenario/1`, see `refox/sim/scenario.py`).
`scenarios/reference/` is the reference set for SW-SIG-03 (version in `set.json`, currently `RSS-1.0.0`);
`scenarios/functional/` holds desaturation, motion, pulse-rate range, low perfusion and signal-loss
scenarios. `tools/make_scenarios.py` regenerates them; a changed scenario gets a new version.

## Builds

```bat
.venv\Scripts\python tools\build_artifacts.py
```

writes `dist/refox-sigproc-fw-SE-02-<version>.bin` and `dist/refox-alarm-fw-SE-03-<version>.bin`, a
`.sha256` beside each, and `dist/build-manifest.json` (version, commit, hashes). The images are
reproducible: the same source gives the same hash on any machine (no timestamps, LF line endings).

## Posting results to the workbench

`post_results.sh` / `post_results.bat` (both run `tools/post_results.py`) build the body for
`POST {VV_API}/products/{product_id}/ci/results` (docs/04 §4.1) and send it with `Authorization: Bearer
$VV_TOKEN`. Nothing is hard-coded; set `VV_API`, `VV_PRODUCT_ID`, `VV_TOKEN`, `VV_ELEMENT_ID`,
`VV_PROTOCOL_ID`, `VV_PROTOCOL_VERSION` and optionally `VERSION`, `RUN_URL`:

```bash
./post_results.sh --artifact dist/refox-sigproc-fw-SE-02-1.0.0.bin --junit junit.xml --dry-run   # writes run.json only
./post_results.sh --artifact dist/refox-sigproc-fw-SE-02-1.0.0.bin --junit junit.xml
```

The environment is recorded as `ENV-SIM-01` (`--env-name` to change) with Python, pytest, refox, scenario
set and OS versions. The repository's CI (job `sut-refox` in the root `.github/workflows/ci.yml`) lints, tests, checks for
test errors and the 95 % coverage gate, builds the images and runs the post as a **dry run only**; it posts
nowhere. The planted failures do not fail the job.

## Releases

| Tag | Scope |
|---|---|
| `refox-v1.0.0` | SE-01 simulator, SE-02 SpO2/PR/SQI/suppression, SE-03 low-SpO2 alarm (default limit 90 %) and two-step silence, SE-04 staleness model |
| `refox-v1.1.0` | Planned change per docs/04 §8: low-SpO2 default 88 %, configurable 85-95 %; medium-priority "probe off" alarm. See CHANGELOG.md |
