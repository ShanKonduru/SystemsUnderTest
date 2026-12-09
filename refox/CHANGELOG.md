# Changelog

RefOx is fictitious and not a medical device.

## 1.1.0

Planned change (docs/04 section 8).

- SE-03: low-SpO2 default limit is now 88 % (was 90 %). The user can set it within 85-95 %
  (`AlarmManager.set_low_spo2_limit`), and values outside that range are rejected.
- SE-03: new medium-priority `PROBE_OFF` technical alarm, raised after the probe has been off for 2 s
  and ended when it is back on. It does not raise a low-SpO2 alarm.
- SE-02: measurements carry `probe_off` (the photodiode sees ambient light only).
- (c) Flutter SOUP upgrade: not applicable to this Python slice; there is no app code yet.

## 1.0.0

- SE-01: seeded PPG simulator with versioned scenario files (schema `refox.scenario/1`), reference set
  RSS-1.0.0 and functional scenarios.
- SE-02: SpO2, pulse rate, perfusion index, signal-quality index; "signal inadequate" suppression
  (SW-SIG-09).
- SE-03: low-SpO2 high-priority alarm, default limit 90 % (SYS-07, SW-ALM-02); two-step silence with
  2-minute reactivation (USE-02).
- SE-04: model of the companion app's staleness banner (SW-APP-05).
- Reproducible SE-02 / SE-03 images, workbench result poster, CI workflow (dry run only).
