"""Regenerate the versioned scenario files under scenarios/ (run from the repo root).

The files are committed test data; this script only documents how they were produced. Changing a
scenario means bumping its version (and the set version for scenarios/reference).
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "refox.scenario/1"
REFERENCE_SET_VERSION = "RSS-1.0.0"


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def reference_set() -> None:
    d = ROOT / "scenarios" / "reference"
    write(d / "set.json", {
        "version": REFERENCE_SET_VERSION,
        "description": "Reference scenario set for SW-SIG-03: steady SpO2 plateaus 70-100 %, varied "
                       "pulse rate and perfusion, plus slow ramps. Accuracy is scored after a 10 s settle.",
        "settle_s": 10,
    })
    rates, perfusions = (60, 90, 120), (1.0, 2.0, 4.0)
    for k, spo2 in enumerate(range(70, 101, 2)):
        write(d / f"REF-SPO2-{spo2:03d}.json", {
            "schema": SCHEMA, "id": f"REF-SPO2-{spo2:03d}", "version": "1.0.0", "seed": 1000 + spo2,
            "fs_hz": 50, "tags": ["reference", "plateau"],
            "description": f"Steady SpO2 {spo2} %",
            "segments": [{"duration_s": 30, "spo2": spo2, "pr_bpm": rates[k % 3],
                          "perfusion_index": perfusions[(k // 3) % 3]}],
        })
    for lo, hi, pr in ((70, 85, 75), (85, 100, 95), (100, 80, 110)):
        sid = f"REF-RAMP-{lo:03d}-{hi:03d}"
        write(d / f"{sid}.json", {
            "schema": SCHEMA, "id": sid, "version": "1.0.0", "seed": 2000 + lo + hi,
            "fs_hz": 50, "tags": ["reference", "ramp"],
            "description": f"Slow ramp {lo} -> {hi} % over 60 s",
            "segments": [{"duration_s": 10, "spo2": lo, "pr_bpm": pr},
                         {"duration_s": 60, "spo2": [lo, hi], "pr_bpm": pr}],
        })


def functional() -> None:
    d = ROOT / "scenarios" / "functional"
    clean = {"spo2": 97, "pr_bpm": 75, "perfusion_index": 2.0}
    write(d / "FN-DESAT-085.json", {
        "schema": SCHEMA, "id": "FN-DESAT-085", "version": "1.0.0", "seed": 3085, "fs_hz": 50,
        "tags": ["alarm"], "description": "SpO2 falls from 97 % to 85 % in 4 s, holds, then recovers",
        "segments": [{"duration_s": 30, **clean},
                     {"duration_s": 4, "spo2": [97, 85], "pr_bpm": 75},
                     {"duration_s": 30, "spo2": 85, "pr_bpm": 75},
                     {"duration_s": 4, "spo2": [85, 97], "pr_bpm": 75},
                     {"duration_s": 20, **clean}],
    })
    for secs, seed in ((12, 4004), (8, 4008)):
        write(d / f"FN-MOTION-{secs:02d}S.json", {
            "schema": SCHEMA, "id": f"FN-MOTION-{secs:02d}S", "version": "1.0.0", "seed": seed,
            "fs_hz": 50, "tags": ["sqi", "motion"],
            "description": f"Motion artefact (SQI well below 0.4) for {secs} s between clean signal",
            "segments": [{"duration_s": 10, **clean},
                         {"duration_s": secs, **clean, "motion": 0.8},
                         {"duration_s": 15, **clean}],
        })
    write(d / "FN-PR-RANGE.json", {
        "schema": SCHEMA, "id": "FN-PR-RANGE", "version": "1.0.0", "seed": 5000, "fs_hz": 50,
        "tags": ["pulse-rate"], "description": "Pulse-rate plateaus across the claimed 30-240 bpm range",
        "segments": [{"duration_s": 20, "spo2": 96, "pr_bpm": pr, "perfusion_index": 2.0}
                     for pr in (30, 45, 60, 90, 120, 150, 180, 200, 220, 240)],
    })
    write(d / "FN-LOWPERF.json", {
        "schema": SCHEMA, "id": "FN-LOWPERF", "version": "1.0.0", "seed": 6000, "fs_hz": 50,
        "tags": ["perfusion"], "description": "Perfusion index falls from 2 % to 0.3 % at SpO2 92 %",
        "segments": [{"duration_s": 15, "spo2": 92, "pr_bpm": 70, "perfusion_index": 2.0},
                     {"duration_s": 30, "spo2": 92, "pr_bpm": 70, "perfusion_index": 0.3}],
    })
    write(d / "FN-SIGNAL-LOSS.json", {
        "schema": SCHEMA, "id": "FN-SIGNAL-LOSS", "version": "1.0.0", "seed": 7000, "fs_hz": 50,
        "tags": ["signal-loss"], "description": "Probe comes off for 20 s at SpO2 86 %, then back on",
        "segments": [{"duration_s": 15, **clean},
                     {"duration_s": 20, "spo2": 86, "pr_bpm": 75, "probe_off": True},
                     {"duration_s": 15, **clean}],
    })


if __name__ == "__main__":
    reference_set()
    functional()
