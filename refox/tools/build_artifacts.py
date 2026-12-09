"""Build the firmware images for SE-02 and SE-03 and print their SHA-256.

    python tools/build_artifacts.py            # writes dist/<name>-<element>-<version>.bin (+ .sha256)

An image is a reproducible bundle of the element's source: a header line, a JSON manifest (element,
version, file list with per-file SHA-256) and the files with LF line endings. It carries no timestamp and
no commit, so the same source always gives the same hash; the commit goes in dist/build-manifest.json.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refox import __version__  # noqa: E402

ELEMENTS = {
    "SE-02": ("refox-sigproc-fw", "Signal processing firmware", ["refox/sigproc"]),
    "SE-03": ("refox-alarm-fw", "Alarm manager firmware", ["refox/alarm"]),
}
MAGIC = b"REFOX-IMG/1 FICTITIOUS DEMO FIRMWARE - NOT A MEDICAL DEVICE\n"


def _sources(dirs: list[str]) -> list[Path]:
    files: list[Path] = []
    for d in dirs:
        files += sorted((ROOT / d).rglob("*.py"))
    return files


def build_image(element: str) -> tuple[Path, str]:
    name, title, dirs = ELEMENTS[element]
    files = []
    body = b""
    for path in _sources(dirs):
        data = path.read_bytes().replace(b"\r\n", b"\n")
        rel = path.relative_to(ROOT).as_posix()
        files.append({"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        body += f"--- {rel}\n".encode() + data
    manifest = {"element": element, "name": name, "title": title, "version": __version__, "files": files}
    image = MAGIC + json.dumps(manifest, sort_keys=True).encode() + b"\n" + body
    out = ROOT / "dist" / f"{name}-{element}-{__version__}.bin"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(image)
    digest = hashlib.sha256(image).hexdigest()
    sha_file = out.parent / (out.name + ".sha256")
    sha_file.write_text(f"{digest}  {out.name}\n", encoding="utf-8", newline="\n")
    return out, digest


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main() -> int:
    commit = _git("rev-parse", "HEAD")
    dirty = bool(_git("status", "--porcelain", "--", "refox"))
    builds = []
    for element in ELEMENTS:
        path, digest = build_image(element)
        builds.append({"system_element": element, "version_string": __version__,
                       "artifact": path.name, "artifact_hash": digest})
        print(f"{digest}  dist/{path.name}")
    manifest = {"version": __version__, "vcs_commit": commit, "source_dirty": dirty, "builds": builds}
    (ROOT / "dist" / "build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                                       encoding="utf-8", newline="\n")
    if dirty:
        print("warning: refox/ has uncommitted changes; vcs_commit does not describe this build")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
