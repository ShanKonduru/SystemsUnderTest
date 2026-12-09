"""SE-01 simulator: determinism and scenario-file validation."""

import hashlib
import json

import pytest

from refox.sim import generate, load_scenario
from refox.sim.scenario import parse_scenario


def _digest(sc):
    h = hashlib.sha256()
    for s in generate(sc):
        h.update(f"{s.t:.4f},{s.red:.3f},{s.ir:.3f};".encode())
    return h.hexdigest()


def test_same_seed_same_signal(scenario_dir):
    for path in sorted((scenario_dir / "functional").glob("*.json")):
        sc = load_scenario(path)
        assert _digest(sc) == _digest(sc), path.name


def test_different_seed_different_signal(scenario_dir):
    data = json.loads((scenario_dir / "functional" / "FN-MOTION-12S.json").read_text())
    a = parse_scenario(data)
    b = parse_scenario({**data, "seed": data["seed"] + 1})
    assert _digest(a) != _digest(b)


def test_every_scenario_file_is_valid_and_versioned(scenario_dir):
    files = [p for p in scenario_dir.rglob("*.json") if p.name != "set.json"]
    assert len(files) >= 20
    for p in files:
        sc = load_scenario(p)
        assert sc.id == p.stem and sc.version


@pytest.mark.parametrize("patch, message", [
    ({"schema": "refox.scenario/0"}, "schema"),
    ({"segments": []}, "at least one segment"),
    ({"segments": [{"duration_s": 5, "spo2": 120, "pr_bpm": 60}]}, "spo2"),
    ({"segments": [{"duration_s": 5, "spo2": 95, "pr_bpm": 60, "motion": 2}]}, "motion"),
])
def test_invalid_scenarios_are_rejected(patch, message):
    base = {"schema": "refox.scenario/1", "id": "X", "version": "1.0.0", "seed": 1,
            "segments": [{"duration_s": 5, "spo2": 95, "pr_bpm": 60}]}
    with pytest.raises(ValueError, match=message):
        parse_scenario({**base, **patch})


@pytest.mark.parametrize("segment, message", [
    ({"duration_s": 0, "spo2": 95, "pr_bpm": 60}, "duration_s"),
    ({"duration_s": 5, "spo2": 95, "pr_bpm": 10}, "pr_bpm"),
    ({"duration_s": 5, "spo2": [95, 90, 85], "pr_bpm": 60}, "start, end"),
])
def test_invalid_segments_are_rejected(segment, message):
    base = {"schema": "refox.scenario/1", "id": "X", "version": "1.0.0", "seed": 1}
    with pytest.raises(ValueError, match=message):
        parse_scenario({**base, "segments": [segment]})
