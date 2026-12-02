"""Refresh scriptgen_agent/locator_snapshot.json from the sibling automation-lab's locator map.

    .venv\\Scripts\\python tools\\snapshot_locators.py          (from scriptgen-agent; rewrites the snapshot)
    .venv\\Scripts\\python tools\\snapshot_locators.py --check  (exit 1 when the snapshot is out of date)

The agent ships a snapshot of the elements its seed test cases use, in every UI release, so it needs neither the
lab's code nor a running lab to generate a script. tests/test_backend.py compares the snapshot with the lab's map
whenever the sibling automation-lab is present.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
LAB = HERE.parent / "automation-lab"
OUT = HERE / "scriptgen_agent" / "locator_snapshot.json"


def build() -> str:
    sys.path[:0] = [str(LAB), str(HERE)]
    from automation_lab.locators import locator_map

    from scriptgen_agent.seed import RELEASES, element_keys

    v1 = {e["key"]: e for e in locator_map("v1")["elements"]}
    keys = set(element_keys())
    keys |= {f"page-{v1[k]['page']}" for k in list(keys) if v1[k]["page"] != "shell"}  # the region holding each
    keys = sorted(keys)
    releases = {}
    for release in RELEASES:
        by_key = {e["key"]: e for e in locator_map(release)["elements"]}
        releases[release] = {k: by_key[k] for k in keys}
    doc = {
        "source": "automation-lab GET /api/locator-map (elements used by the seed test cases)",
        "releases": releases,
    }
    return json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> int:
    text = build()
    if "--check" in sys.argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("up to date" if same else f"{OUT} is out of date: run tools/snapshot_locators.py")
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
