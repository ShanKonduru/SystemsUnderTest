"""python -m refox: the per-second device output used in demos."""

from refox.__main__ import main


def test_run_prints_one_line_per_second(scenario_dir, capsys):
    assert main(["run", str(scenario_dir / "functional" / "FN-SIGNAL-LOSS.json")]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("RefOx (FICTITIOUS")
    assert len(out) == 2 + 50                       # banner, header, 50 s of measurements
    assert any("signal inadequate" in line and "PROBE_OFF" in line for line in out)


def test_usage_without_arguments(capsys):
    assert main([]) == 2
    assert "python -m refox run" in capsys.readouterr().out
