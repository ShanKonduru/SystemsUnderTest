"""SW-SIG-09 (TC-SIG-09): SQI < 0.4 for > 10 s -> 'signal inadequate', no value displayed."""

from statistics import median

from refox.device import run_scenario
from refox.sigproc import Status
from refox.sigproc.processor import SQI_THRESHOLD, SUPPRESS_AFTER_S
from refox.sim import load_scenario


def _poor_run_lengths(ticks):
    """Seconds of continuous poor SQI up to and including each tick."""
    run, out = 0, []
    for t in ticks:
        run = run + 1 if t.measurement.sqi < SQI_THRESHOLD else 0
        out.append(run)
    return out


def test_suppression_on_poor_signal(scenario_dir):
    sc = load_scenario(scenario_dir / "functional" / "FN-MOTION-12S.json")
    ticks = run_scenario(sc).ticks
    motion = [t for t in ticks if 11 <= t.measurement.t <= 22]
    assert median(t.measurement.sqi for t in motion) < SQI_THRESHOLD
    poor = _poor_run_lengths(ticks)
    suppressed = [t for t in ticks if t.measurement.status is Status.SIGNAL_INADEQUATE]
    print(f"suppressed at t = {[t.measurement.t for t in suppressed]}")
    assert suppressed, "'signal inadequate' never shown during 12 s of motion"
    for tick, run in zip(ticks, poor, strict=True):
        m = tick.measurement
        if run > SUPPRESS_AFTER_S:
            assert m.status is Status.SIGNAL_INADEQUATE and m.spo2 is None and m.pr is None, m
        if m.status is Status.SIGNAL_INADEQUATE:
            assert m.spo2 is None and m.pr is None
    assert ticks[-1].measurement.status is Status.OK, "values did not come back after the motion"


def test_no_suppression_within_10s_of_poor_signal(scenario_dir):
    sc = load_scenario(scenario_dir / "functional" / "FN-MOTION-08S.json")
    ticks = run_scenario(sc).ticks
    assert all(t.measurement.status is not Status.SIGNAL_INADEQUATE for t in ticks)


def test_signal_loss_reports_inadequate_and_no_value(scenario_dir):
    sc = load_scenario(scenario_dir / "functional" / "FN-SIGNAL-LOSS.json")
    ticks = run_scenario(sc).ticks
    off = [t for t in ticks if 20 <= t.measurement.t <= 35]
    assert off and all(t.measurement.status is Status.SIGNAL_INADEQUATE for t in off)
    assert all(t.measurement.spo2 is None for t in off)
