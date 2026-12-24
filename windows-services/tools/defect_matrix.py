"""Proves the suite catches every planted defect of every service, and passes on the clean builds.

    .venv\\Scripts\\python tools\\defect_matrix.py            clean run of the whole suite, then each defect against
                                                            the tests marked catches(<defect>)
    .venv\\Scripts\\python tools\\defect_matrix.py --full     each defect against the whole suite
    .venv\\Scripts\\python tools\\defect_matrix.py partial_read retry_forever

The defect lists come from the services themselves (each refuses an unknown defect and names the ones it knows), so a
new defect without a test fails the matrix. Exit code 0: the clean run passed and every defect made a test fail.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from harness import EXES, PREFIXES, runtime_env  # noqa: E402


def known_defects() -> dict[str, str]:
    """defect → environment variable of the service that has it."""
    found: dict[str, str] = {}
    for name, exe in EXES.items():
        err = subprocess.run([str(exe), "--defects", "?"], capture_output=True, text=True, env=runtime_env()).stderr
        match = re.search(r"Known: (.+)\.", err)
        if not match:
            raise SystemExit(f"could not read the defect list from {exe}: {err!r}")
        for defect in (d.strip() for d in match.group(1).split(",")):
            found[defect] = PREFIXES[name] + "_DEFECTS"
    return found


def pytest(args: list[str], env_var: str | None, defect: str) -> tuple[int, str, float]:
    env = {k: v for k, v in os.environ.items() if not k.endswith("_DEFECTS")}
    if env_var:
        env[env_var] = defect
    started = time.monotonic()
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-build", "-p", "no:cacheprovider",
                           "-m", "not windows_service", *args], cwd=ROOT, env=env, capture_output=True, text=True)
    summary = next((line for line in reversed(proc.stdout.splitlines()) if line.strip()), "")
    return proc.returncode, summary.strip("= "), time.monotonic() - started


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("defects", nargs="*", help="only these defects (default: all the services know)")
    parser.add_argument("--full", action="store_true", help="run the whole suite against each defect")
    options = parser.parse_args()

    build = subprocess.run(["cmd", "/c", str(ROOT / "build.bat")], capture_output=True, text=True)
    if build.returncode:
        print(build.stdout, build.stderr)
        return 1
    known = known_defects()
    defects = options.defects or list(known)
    unknown = sorted(set(defects) - set(known))
    if unknown:
        print(f"unknown defects: {', '.join(unknown)}; known: {', '.join(known)}")
        return 2

    ok = True
    code, summary, seconds = pytest([], None, "")
    print(f"{'clean builds':28} {'PASS' if code == 0 else 'FAIL':7} {seconds:5.0f} s  {summary}")
    ok &= code == 0
    for defect in defects:
        code, summary, seconds = pytest([] if options.full else ["--catching", defect], known[defect], defect)
        if code == 5:                                   # pytest: no tests collected
            verdict, caught = "NO TEST", False
        else:
            caught = code == 1
            verdict = "CAUGHT" if caught else "MISSED"
        ok &= caught
        print(f"{defect:28} {verdict:7} {seconds:5.0f} s  {summary}")
    print("PASSED: the suite passes clean and catches every defect" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
