"""Synthetic two-wavelength PPG (red and infrared), deterministic for a given scenario seed.

Each channel is DC minus a pulsatile AC component. The IR AC/DC ratio is the perfusion index; the red
AC/DC ratio is R times that, with R chosen so that the empirical calibration in SE-02
(SpO2 = 110 - 25 R) returns the scenario's true SpO2. Motion adds an independent broadband artefact to
each channel (first-order filtered noise, unit RMS) scaled by the segment's motion severity times the IR
pulse amplitude. Probe-off drops both channels to ambient light.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from dataclasses import dataclass

from refox.sim.scenario import Scenario

DC_COUNTS = 100_000.0       # nominal photodiode DC level, ADC counts
AMBIENT_COUNTS = 400.0      # level seen with the probe off


@dataclass(frozen=True)
class Sample:
    t: float            # seconds since scenario start
    red: float          # ADC counts
    ir: float           # ADC counts
    spo2_true: float
    pr_true: float


def r_for_spo2(spo2: float) -> float:
    return (110.0 - spo2) / 25.0


def pulse_shape(phase: float) -> float:
    """One beat, peak 1.0: systolic upstroke plus a small dicrotic wave."""
    systolic = math.exp(-(((phase - 0.20) / 0.12) ** 2))
    dicrotic = 0.30 * math.exp(-(((phase - 0.50) / 0.10) ** 2))
    return systolic + dicrotic


def generate(scenario: Scenario) -> Iterator[Sample]:
    rng = random.Random(scenario.seed)
    fs = scenario.fs_hz
    n = round(scenario.duration_s * fs)
    phase = rng.random()
    art_red = art_ir = 0.0
    alpha = 0.5
    gain = math.sqrt(1 - alpha * alpha)                # keeps the filtered noise at unit RMS
    for k in range(n):
        t = k / fs
        spo2, pr, seg = scenario.truth_at(t)
        phase = (phase + pr / 60.0 / fs) % 1.0
        g = pulse_shape(phase)
        if seg.probe_off:
            red = AMBIENT_COUNTS + rng.gauss(0, AMBIENT_COUNTS * 0.05)
            ir = AMBIENT_COUNTS + rng.gauss(0, AMBIENT_COUNTS * 0.05)
        else:
            pi = seg.perfusion_index / 100.0
            ac_ir = pi * DC_COUNTS
            ac_red = r_for_spo2(spo2) * pi * DC_COUNTS
            art_red = alpha * art_red + gain * rng.gauss(0, 1)
            art_ir = alpha * art_ir + gain * rng.gauss(0, 1)
            scale = seg.motion * ac_ir
            red = DC_COUNTS - ac_red * g + scale * art_red + rng.gauss(0, seg.noise * DC_COUNTS)
            ir = DC_COUNTS - ac_ir * g + scale * art_ir + rng.gauss(0, seg.noise * DC_COUNTS)
        yield Sample(t=t, red=red, ir=ir, spo2_true=spo2, pr_true=pr)
