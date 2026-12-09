"""Versioned scenario files (JSON).

A scenario is a list of segments played one after another. Within a segment SpO2 and pulse rate ramp
linearly from their start to their end value; the other fields hold for the whole segment.

    {
      "schema": "refox.scenario/1",
      "id": "REF-SPO2-080",
      "version": "1.0.0",
      "seed": 1080,
      "fs_hz": 50,
      "segments": [
        {"duration_s": 40, "spo2": 80, "pr_bpm": 72, "perfusion_index": 2.0}
      ]
    }

Segment fields: duration_s, spo2 (number or [start, end]), pr_bpm (number or [start, end]),
perfusion_index (%, AC/DC of the IR channel), noise (relative to DC, default 0.0005),
motion (0..1 artefact severity, default 0), probe_off (bool, default false).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "refox.scenario/1"


@dataclass(frozen=True)
class Segment:
    duration_s: float
    spo2: tuple[float, float]
    pr_bpm: tuple[float, float]
    perfusion_index: float = 2.0
    noise: float = 0.0005
    motion: float = 0.0
    probe_off: bool = False


@dataclass(frozen=True)
class Scenario:
    id: str
    version: str
    seed: int
    fs_hz: int
    segments: tuple[Segment, ...]
    description: str = ""
    tags: tuple[str, ...] = ()

    @property
    def duration_s(self) -> float:
        return sum(s.duration_s for s in self.segments)

    def truth_at(self, t: float) -> tuple[float, float, Segment]:
        """Reference (true) SpO2 and pulse rate at time t, and the active segment."""
        start = 0.0
        for seg in self.segments:
            if t < start + seg.duration_s or seg is self.segments[-1]:
                f = min(max((t - start) / seg.duration_s, 0.0), 1.0)
                spo2 = seg.spo2[0] + (seg.spo2[1] - seg.spo2[0]) * f
                pr = seg.pr_bpm[0] + (seg.pr_bpm[1] - seg.pr_bpm[0]) * f
                return spo2, pr, seg
            start += seg.duration_s
        raise AssertionError("unreachable")  # pragma: no cover


def _pair(value) -> tuple[float, float]:
    if isinstance(value, (list, tuple)):
        if len(value) != 2:
            raise ValueError(f"expected [start, end], got {value!r}")
        return float(value[0]), float(value[1])
    return float(value), float(value)


def parse_scenario(data: dict) -> Scenario:
    if data.get("schema") != SCHEMA:
        raise ValueError(f"unsupported scenario schema {data.get('schema')!r}, expected {SCHEMA!r}")
    segments = []
    for raw in data["segments"]:
        seg = Segment(
            duration_s=float(raw["duration_s"]),
            spo2=_pair(raw["spo2"]),
            pr_bpm=_pair(raw["pr_bpm"]),
            perfusion_index=float(raw.get("perfusion_index", 2.0)),
            noise=float(raw.get("noise", 0.0005)),
            motion=float(raw.get("motion", 0.0)),
            probe_off=bool(raw.get("probe_off", False)),
        )
        if seg.duration_s <= 0:
            raise ValueError("segment duration_s must be > 0")
        if not all(0 < v <= 100 for v in seg.spo2):
            raise ValueError("spo2 must be in (0, 100]")
        if not all(20 <= v <= 300 for v in seg.pr_bpm):
            raise ValueError("pr_bpm must be in [20, 300]")
        if not 0 <= seg.motion <= 1:
            raise ValueError("motion must be in [0, 1]")
        segments.append(seg)
    if not segments:
        raise ValueError("a scenario needs at least one segment")
    return Scenario(
        id=str(data["id"]),
        version=str(data["version"]),
        seed=int(data["seed"]),
        fs_hz=int(data.get("fs_hz", 50)),
        segments=tuple(segments),
        description=str(data.get("description", "")),
        tags=tuple(data.get("tags", ())),
    )


def load_scenario(path: str | Path) -> Scenario:
    return parse_scenario(json.loads(Path(path).read_text(encoding="utf-8")))


def load_scenario_set(directory: str | Path) -> tuple[str, list[Scenario]]:
    """Load every scenario in a set directory; returns (set version, scenarios sorted by id)."""
    directory = Path(directory)
    manifest = json.loads((directory / "set.json").read_text(encoding="utf-8"))
    scenarios = [load_scenario(p) for p in sorted(directory.glob("*.json")) if p.name != "set.json"]
    return str(manifest["version"]), sorted(scenarios, key=lambda s: s.id)
