"""Build the body for POST {VV_API}/products/{product_id}/ci/results and send it.

All settings come from the environment (or the matching option); nothing is hard-coded:

    VV_API               base URL of the workbench API                     (--api)
    VV_PRODUCT_ID        product id                                        (--product-id)
    VV_TOKEN             bearer token                                      (never an option)
    VV_ELEMENT_ID        build.system_element_id                           (--element-id)
    VV_PROTOCOL_ID       protocol_id                                       (--protocol-id)
    VV_PROTOCOL_VERSION  protocol_version (integer)                        (--protocol-version)
    VERSION              build.version_string (default: refox.__version__) (--version)
    RUN_URL              build.build_pipeline_url (optional)
    GITHUB_SHA           build.vcs_commit (default: git rev-parse HEAD)

    python tools/post_results.py --artifact dist/refox-sigproc-fw-SE-02-1.0.0.bin [--junit junit.xml]
                                 [--env-name ENV-SIM-01] [--out run.json] [--dry-run]

--dry-run writes the body to --out and prints it with content_base64 shortened; it needs no token, API
or product id. The answer is 201 (imported), 200 (already imported for that build) or 422 (problems).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import platform
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from refox import __version__  # noqa: E402


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _pytest_version() -> str | None:
    try:
        import pytest
        return pytest.__version__
    except ImportError:
        return None


def _scenario_set_version() -> str | None:
    path = ROOT / "scenarios" / "reference" / "set.json"
    return json.loads(path.read_text(encoding="utf-8"))["version"] if path.exists() else None


def build_body(args: argparse.Namespace) -> dict:
    artifact = Path(args.artifact).read_bytes()
    junit = Path(args.junit).read_bytes()
    build = {
        "system_element_id": args.element_id,
        "version_string": args.version,
        "artifact_hash": hashlib.sha256(artifact).hexdigest(),
        "vcs_commit": os.environ.get("GITHUB_SHA") or _git_commit(),
    }
    if os.environ.get("RUN_URL"):
        build["build_pipeline_url"] = os.environ["RUN_URL"]
    tools = {"python": platform.python_version(), "pytest": _pytest_version(),
             "refox": __version__, "scenario_set": _scenario_set_version(),
             "os": f"{platform.system()} {platform.release()}"}
    return {
        "build": build,
        "environment": {"name": args.env_name,
                        "tool_versions": {k: v for k, v in tools.items() if v}},
        "protocol_id": args.protocol_id,
        "protocol_version": int(args.protocol_version) if args.protocol_version is not None else None,
        "file_name": Path(args.junit).name,
        "content_base64": base64.b64encode(junit).decode("ascii"),
        "tool": "pytest",
    }


def main(argv: list[str] | None = None) -> int:
    env = os.environ.get
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--artifact", required=True, help="build artefact whose SHA-256 is recorded")
    ap.add_argument("--junit", default="junit.xml")
    ap.add_argument("--api", default=env("VV_API"))
    ap.add_argument("--product-id", default=env("VV_PRODUCT_ID"))
    ap.add_argument("--element-id", default=env("VV_ELEMENT_ID"))
    ap.add_argument("--protocol-id", default=env("VV_PROTOCOL_ID"))
    ap.add_argument("--protocol-version", default=env("VV_PROTOCOL_VERSION"))
    ap.add_argument("--version", default=env("VERSION") or __version__)
    ap.add_argument("--env-name", default="ENV-SIM-01")
    ap.add_argument("--out", default="run.json")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    body = build_body(args)
    Path(args.out).write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    if args.dry_run:
        shown = {**body, "content_base64": body["content_base64"][:40] + "..."}
        print(json.dumps(shown, indent=2))
        print(f"dry run: body written to {args.out}, nothing sent")
        return 0

    missing = [n for n, v in (("VV_API", args.api), ("VV_PRODUCT_ID", args.product_id),
                              ("VV_TOKEN", env("VV_TOKEN")), ("VV_ELEMENT_ID", args.element_id),
                              ("VV_PROTOCOL_ID", args.protocol_id),
                              ("VV_PROTOCOL_VERSION", args.protocol_version)) if not v]
    if missing:
        print(f"missing settings: {', '.join(missing)}", file=sys.stderr)
        return 2
    url = f"{args.api.rstrip('/')}/products/{args.product_id}/ci/results"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {env('VV_TOKEN')}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status, text = resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode("utf-8", "replace")
    print(f"HTTP {status}")
    print(text)
    return 0 if status in (200, 201) else 1


if __name__ == "__main__":
    raise SystemExit(main())
