"""SE-02 edge cases: flat signal and pulse rates outside the reportable range."""

import refox.sigproc.processor as proc
from refox.sigproc import SignalProcessor, Status


def test_flat_signal_has_no_value():
    p = SignalProcessor(50)
    out = [p.push(k / 50, 100_000.0, 100_000.0) for k in range(50 * 6)]
    last = [m for m in out if m is not None][-1]
    assert last.status is Status.SIGNAL_INADEQUATE and last.spo2 is None and last.sqi == 0.0


def _pulse_rate_of(beat_samples: list[int], n: int = 400) -> float | None:
    p = SignalProcessor(50)
    for k in range(n):
        p._ir.append(99_000.0 if k in beat_samples else 100_000.0)
    return p._pulse_rate()


def test_single_beat_gives_no_pulse_rate():
    assert _pulse_rate_of([200]) is None


def test_pulse_rate_below_range_is_not_reported():
    slow = int(60 / (proc.PR_MIN_BPM - 5) * 50)      # beats slower than the reportable minimum
    assert _pulse_rate_of([10, 10 + slow]) is None
