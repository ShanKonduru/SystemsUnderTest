"""What each element of the seed test cases is called in each Automation Lab UI release.

The data is a snapshot of the lab's locator map (``locator_snapshot.json``, from ``tools/snapshot_locators.py``).
For every element a test case touches, ``for_case`` gives the release's role, accessible name and raw attributes, and
the **recommended** locator: by role and accessible name (or by label for a field with no ARIA role), scoped to the
page region that holds it. Ids, names, classes and ``data-testid`` change between releases (and on every page load in
v3 and v4), so a script that uses them breaks; role and name survive v1 to v3, and v4 rewords them.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent / "locator_snapshot.json"


@cache
def snapshot() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(DATA.read_text(encoding="utf-8"))
    return data


def element(key: str, release: str) -> dict[str, Any]:
    try:
        return dict(snapshot()["releases"][release][key])
    except KeyError as exc:
        raise KeyError(f"no element {key!r} in release {release!r}") from exc


def region_name(area: str, release: str) -> str:
    return str(element(f"page-{area}", release)["accessible_name"])


def recommended(el: dict[str, Any], release: str) -> dict[str, Any]:
    """The release-proof locator for one element: role + name, else label, scoped to its page region."""
    scope = None if el["page"] == "shell" else region_name(el["page"], release)
    if el["role"]:
        return {"by": "role", "role": el["role"], "name": el["accessible_name"], "scope": scope}
    return {"by": "label", "name": el["accessible_name"], "scope": scope}


def for_case(case: dict[str, Any], release: str) -> dict[str, Any]:
    """The page regions and elements one test case uses, as they are in ``release``."""
    areas: dict[str, str] = {}
    elements: dict[str, dict[str, Any]] = {}
    for step in case["steps"]:
        if "area" in step and step["area"] not in areas:
            areas[step["area"]] = region_name(step["area"], release)
        key = step.get("target")
        if key and key not in elements:
            el = element(key, release)
            raw = {k: el[k] for k in ("tag", "id", "css", "name", "testid", "placeholder", "text")}
            elements[key] = {
                "key": key,
                "page": el["page"],
                "role": el["role"],
                "accessible_name": el["accessible_name"],
                "recommended": recommended(el, release),
                "attributes": raw,
                "attributes_change_per_load": bool(el["dynamic"]),
            }
    return {
        "test_case_id": case["id"],
        "release": release,
        "regions": [{"area": a, "role": "region", "name": n} for a, n in areas.items()],
        "elements": list(elements.values()),
        "advice": (
            "Locate by role and accessible name (by label when role is null), scoped to the page region; pages that "
            "are not shown stay in the DOM, hidden. Never use ids, names, classes or data-testid: they change "
            "between releases."
        ),
    }
