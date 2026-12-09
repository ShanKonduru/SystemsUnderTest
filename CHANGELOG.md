# Changelog

RefOx is fictitious and not a medical device.

## 1.0.0

- SE-01: seeded PPG simulator with versioned scenario files (schema `refox.scenario/1`), reference set
  RSS-1.0.0 and functional scenarios.
- SE-02: SpO2, pulse rate, perfusion index, signal-quality index; "signal inadequate" suppression
  (SW-SIG-09).
- SE-03: low-SpO2 high-priority alarm, default limit 90 % (SYS-07, SW-ALM-02); two-step silence with
  2-minute reactivation (USE-02).
- SE-04: model of the companion app's staleness banner (SW-APP-05).
- Reproducible SE-02 / SE-03 images, workbench result poster, CI workflow (dry run only).
