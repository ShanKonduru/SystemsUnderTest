"""SpO2 / pulse-rate calculation and signal-quality suppression.

Written as firmware logic would be: fixed configuration constants, ring buffers, one measurement per
second, no allocation-heavy libraries. Since 1.1.0 a measurement also says whether the probe is off
(photodiode sees ambient light only), which drives SE-03's probe-off alarm. Requirements implemented here: SW-SIG-03 (accuracy) and
SW-SIG-09 (SQI < 0.4 for > 10 s -> "signal inadequate", no value displayed).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from enum import Enum

# --- configuration (DO-SIG, revision 1.0.0) --------------------------------------------------------
SPO2_WINDOW_S = 4.0          # ratio-of-ratios window
PR_WINDOW_S = 8.0            # beat-interval window
SMOOTH_SAMPLES = 5           # moving-average pre-filter
CAL_A, CAL_B = 110.0, 25.0   # empirical calibration SpO2 = A - B * R
SQI_AVERAGE_S = 3            # SQI = mean of the last 3 one-second red/IR correlations
SQI_THRESHOLD = 0.4          # SW-SIG-09
SUPPRESS_AFTER_S = 10.0      # SW-SIG-09: poor signal for MORE than this -> suppress
PROBE_DC_MIN = 5_000.0       # below this the photodiode sees ambient light only
PR_PEAK_LEVEL = 0.5          # peak threshold, fraction of (max - mean) above the mean
PR_REFRACTORY_S = 0.30       # minimum time between beats; rejects the dicrotic wave
PR_MIN_BPM, PR_MAX_BPM = 25.0, 300.0


class Status(str, Enum):
    ACQUIRING = "acquiring"
    OK = "ok"
    SIGNAL_INADEQUATE = "signal inadequate"


@dataclass(frozen=True)
class Measurement:
    t: float                    # time of the measurement (end of the last sample used), s
    spo2: float | None          # %, None when not displayed
    pr: float | None            # bpm, None when not displayed
    sqi: float                  # 0..1
    pi: float | None            # perfusion index, %
    status: Status
    probe_off: bool = False     # 1.1.0: no tissue in the probe


def _smooth(xs: list[float], n: int) -> list[float]:
    """Moving average over n samples; only full windows are returned (len(xs) - n + 1 values)."""
    out, acc = [], 0.0
    for i, x in enumerate(xs):
        acc += x
        if i >= n:
            acc -= xs[i - n]
        if i >= n - 1:
            out.append(acc / n)
    return out


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


class SignalProcessor:
    """Feed raw samples with push(); a Measurement is returned once per second of signal."""

    def __init__(self, fs_hz: int = 50) -> None:
        self.fs = fs_hz
        self._red: deque[float] = deque(maxlen=int(PR_WINDOW_S * fs_hz))
        self._ir: deque[float] = deque(maxlen=int(PR_WINDOW_S * fs_hz))
        self._count = 0
        self._poor_s = 0.0
        self._sqi_raw: deque[float] = deque(maxlen=SQI_AVERAGE_S)

    def push(self, t: float, red: float, ir: float) -> Measurement | None:
        self._red.append(red)
        self._ir.append(ir)
        self._count += 1
        if self._count % self.fs:
            return None
        return self._measure(t + 1.0 / self.fs)

    # -- one measurement -------------------------------------------------------------------------
    def _measure(self, t: float) -> Measurement:
        n_spo2 = int(SPO2_WINDOW_S * self.fs)
        if len(self._ir) < n_spo2:
            return Measurement(t, None, None, 0.0, None, Status.ACQUIRING)
        red = list(self._red)[-n_spo2:]
        ir = list(self._ir)[-n_spo2:]
        dc_red, dc_ir = _mean(red), _mean(ir)

        probe_off = dc_ir < PROBE_DC_MIN or dc_red < PROBE_DC_MIN
        if probe_off:
            sqi, spo2, pi = 0.0, None, None
        else:
            # normalised, smoothed AC components (sign flipped: absorbance rises in systole)
            r = _smooth([(dc_red - x) / dc_red for x in red], SMOOTH_SAMPLES)
            i = _smooth([(dc_ir - x) / dc_ir for x in ir], SMOOTH_SAMPLES)
            mr, mi = _mean(r), _mean(i)
            cov = sum((a - mr) * (b - mi) for a, b in zip(r, i))
            var_i = sum((b - mi) ** 2 for b in i)
            var_r = sum((a - mr) ** 2 for a in r)
            if var_i <= 0 or var_r <= 0:
                sqi, spo2, pi = 0.0, None, None
            else:
                corr = cov / math.sqrt(var_i * var_r)
                sqi = max(0.0, min(1.0, corr))
                ratio = cov / var_i                     # ratio of ratios by regression
                spo2 = max(0.0, min(100.0, CAL_A - CAL_B * ratio))
                pi = 100.0 * (max(i) - min(i))

        pr = self._pulse_rate() if spo2 is not None else None
        self._sqi_raw.append(sqi)
        sqi = _mean(list(self._sqi_raw))

        if sqi < SQI_THRESHOLD:
            self._poor_s += 1.0
        else:
            self._poor_s = 0.0
        if self._poor_s > SUPPRESS_AFTER_S or spo2 is None:
            return Measurement(t, None, None, round(sqi, 3), None, Status.SIGNAL_INADEQUATE, probe_off)
        return Measurement(
            t,
            round(spo2, 1),
            None if pr is None else round(pr, 1),
            round(sqi, 3),
            None if pi is None else round(pi, 2),
            Status.OK,
        )

    def _pulse_rate(self) -> float | None:
        ir = list(self._ir)
        dc = _mean(ir)
        x = _smooth([dc - v for v in ir], SMOOTH_SAMPLES)
        mean, top = _mean(x), max(x)
        level = mean + PR_PEAK_LEVEL * (top - mean)
        refractory = int(PR_REFRACTORY_S * self.fs)
        peaks: list[int] = []
        for k in range(1, len(x) - 1):
            if x[k] >= level and x[k] >= x[k - 1] and x[k] > x[k + 1]:
                if not peaks or k - peaks[-1] >= refractory:
                    peaks.append(k)
        if len(peaks) < 2:
            return None
        interval_s = (peaks[-1] - peaks[0]) / (len(peaks) - 1) / self.fs
        bpm = 60.0 / interval_s
        if not PR_MIN_BPM <= bpm <= PR_MAX_BPM:
            return None
        return bpm
