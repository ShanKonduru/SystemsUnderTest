"""Pulse-rate claim: 30-240 bpm, within +/-3 bpm or +/-3 % (whichever is greater)."""

from refox.device import run_scenario
from refox.sim import load_scenario


def test_pr_accuracy_over_claimed_range(scenario_dir):
    sc = load_scenario(scenario_dir / "functional" / "FN-PR-RANGE.json")
    run = run_scenario(sc)
    failures = []
    start = 0.0
    for seg in sc.segments:
        target = seg.pr_bpm[0]
        tol = max(3.0, 0.03 * target)
        # only ticks whose 8 s beat window lies wholly in this plateau
        for tick in run.ticks:
            m = tick.measurement
            in_plateau = start + 10 <= m.t <= start + seg.duration_s
            if in_plateau and (m.pr is None or abs(m.pr - target) > tol):
                failures.append((target, m.t, m.pr))
        start += seg.duration_s
    print(f"PR readings out of tolerance: {len(failures)}")
    assert not failures, f"first out-of-tolerance readings (target, t, pr): {failures[:5]}"
