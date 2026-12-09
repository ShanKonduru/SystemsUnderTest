"""SE-03 alarm manager: SYS-07 (TC-SYS-07), SW-ALM-02 (TC-ALM-02), USE-02 (TC-USE-02)."""

import pytest

from refox.alarm import LOW_SPO2_DEFAULT_LIMIT, AlarmManager, Priority
from refox.device import run_scenario
from refox.sim import load_scenario

from tests.helpers import first_time, m

ALARM_DELAY_LIMIT_S = 10.0


def test_low_spo2_alarm_within_10s(scenario_dir):
    """Simulator drives SpO2 to 85 % (limit 90 %): high-priority alarm within 10 s of crossing."""
    sc = load_scenario(scenario_dir / "functional" / "FN-DESAT-085.json")
    run = run_scenario(sc)
    crossing = first_time(sc, lambda spo2: spo2 <= LOW_SPO2_DEFAULT_LIMIT)
    alarms = [a for a in run.alarms.history if a.code == "LOW_SPO2"]
    assert alarms, "no low-SpO2 alarm"
    alarm = alarms[0]
    delay = alarm.signal_at - crossing
    print(f"limit {LOW_SPO2_DEFAULT_LIMIT} %, true crossing t={crossing:.2f} s, alarm signal "
          f"t={alarm.signal_at:.2f} s, delay {delay:.2f} s (limit {ALARM_DELAY_LIMIT_S} s)")
    assert alarm.priority is Priority.HIGH
    assert delay <= ALARM_DELAY_LIMIT_S
    assert len(alarms) == 1 and alarm.ended_at is not None, "alarm should end once SpO2 recovers"


def test_alarm_at_exact_5s_condition_boundary():
    """SYS-07 boundary: SpO2 at the limit for exactly 5 s must raise the alarm."""
    mgr = AlarmManager()
    for t in range(1, 11):
        mgr.update(m(t, 95.0))
    for t in range(11, 16):                 # five 1-s readings at the limit: 10 < t <= 15
        mgr.update(m(t, LOW_SPO2_DEFAULT_LIMIT))
    for t in range(16, 20):
        mgr.update(m(t, 95.0))
    raised = [a for a in mgr.history if a.code == "LOW_SPO2"]
    assert raised, "SpO2 <= limit for exactly 5 s did not raise the alarm"
    assert raised[0].raised_at == 15


def test_no_alarm_for_4s_below_limit():
    mgr = AlarmManager()
    for t in range(1, 11):
        mgr.update(m(t, 95.0))
    for t in range(11, 15):
        mgr.update(m(t, 85.0))
    mgr.update(m(15, 95.0))
    assert not mgr.history


def test_no_low_spo2_alarm_on_suppressed_values():
    mgr = AlarmManager()
    for t in range(1, 30):
        mgr.update(m(t, None, sqi=0.1))
    assert not mgr.history


def test_silence_requires_two_steps():
    """USE-02 (TC-USE-02): one press does nothing; press + confirm silences for 2 min."""
    mgr = AlarmManager()
    for t in range(1, 12):
        mgr.update(m(t, 80.0))
    assert mgr.audible(12.0)
    mgr.press_silence(12.0)
    assert mgr.audible(12.5), "a single press silenced the alarm"
    assert mgr.confirm_silence(13.0)
    assert not mgr.audible(14.0)
    assert not mgr.audible(132.0)
    assert mgr.audible(133.5), "alarm did not reactivate after 2 min"


def test_confirm_without_press_does_not_silence():
    mgr = AlarmManager()
    for t in range(1, 12):
        mgr.update(m(t, 80.0))
    assert not mgr.confirm_silence(12.0)
    mgr.press_silence(13.0)
    assert not mgr.confirm_silence(20.0), "confirm accepted outside the 5 s window"
    assert mgr.audible(21.0)


# --- 1.1.0: configurable low-SpO2 limit and probe-off alarm ---------------------------------------

def test_low_spo2_default_limit_is_88():
    assert AlarmManager().low_spo2_limit == 88.0


def test_low_spo2_limit_configurable_85_to_95():
    for limit in (85, 90, 95):
        mgr = AlarmManager()
        mgr.set_low_spo2_limit(limit)
        for t in range(1, 11):
            mgr.update(m(t, limit + 1.0))
        assert not mgr.history, f"alarm above a {limit} % limit"
        for t in range(11, 20):
            mgr.update(m(t, float(limit)))
        assert [a.code for a in mgr.history] == ["LOW_SPO2"], f"no alarm at a {limit} % limit"


def test_low_spo2_limit_outside_range_rejected():
    mgr = AlarmManager()
    for bad in (84.9, 95.1, 0, 100):
        with pytest.raises(ValueError):
            mgr.set_low_spo2_limit(bad)
    assert mgr.low_spo2_limit == 88.0
    with pytest.raises(ValueError):
        AlarmManager(low_spo2_limit=80)


def test_probe_off_medium_priority_alarm(scenario_dir):
    """Probe comes off for 20 s: medium-priority PROBE_OFF, no low-SpO2 alarm, ends when back on."""
    sc = load_scenario(scenario_dir / "functional" / "FN-SIGNAL-LOSS.json")
    run = run_scenario(sc)
    probe = [a for a in run.alarms.history if a.code == "PROBE_OFF"]
    assert len(probe) == 1
    alarm = probe[0]
    print(f"PROBE_OFF raised t={alarm.raised_at}, ended t={alarm.ended_at} (probe off 15-35 s)")
    assert alarm.priority is Priority.MEDIUM
    assert 15 < alarm.raised_at <= 15 + 10
    assert alarm.ended_at is not None and 35 < alarm.ended_at <= 35 + 10
    assert not [a for a in run.alarms.history if a.code == "LOW_SPO2"]


def test_no_probe_off_alarm_on_motion(scenario_dir):
    sc = load_scenario(scenario_dir / "functional" / "FN-MOTION-12S.json")
    assert not run_scenario(sc).alarms.history
