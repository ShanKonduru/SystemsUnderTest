r"""Proves the suite catches every planted defect, and passes with none switched on.

    python tools\defect_matrix.py                   the tests marked catches(...) clean, then each defect against
                                                    the tests marked catches(<defect>)
    python tools\defect_matrix.py --full            each defect against the whole MSMQ integration suite
    python tools\defect_matrix.py units_ignored     only these defects

The services name their defects (`hcqtool defects`), so a new defect without a test fails the matrix. Defects are
switched on through CLAIMSVC_DEFECTS, which the service processes the tests start inherit. Needs the built services
(scripts\Build-Services.ps1) and MSMQ. Exit code 0: the clean run passed and every defect made a test fail.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
BIN = Path(os.environ.get("HC_BIN_DIR") or ROOT / "services" / "build" / os.environ.get("HC_BUILD_CONFIG", "Release")
           / "bin")


def known_defects() -> list[str]:
    out = subprocess.run([str(BIN / "hcqtool.exe"), "defects"], capture_output=True, text=True, check=True).stdout
    return [d["name"] for d in json.loads(out)]


def pytest(args: list[str], defect: str) -> tuple[int, str, float]:
    env = {k: v for k, v in os.environ.items() if k != "CLAIMSVC_DEFECTS"}
    if defect:
        env["CLAIMSVC_DEFECTS"] = defect
    started = time.monotonic()
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=TESTS, env=env,
                          capture_output=True, text=True)
    summary = next((line for line in reversed(proc.stdout.splitlines()) if line.strip()), "")
    return proc.returncode, summary.strip("= "), time.monotonic() - started


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("defects", nargs="*", help="only these defects (default: all the services know)")
    parser.add_argument("--full", action="store_true", help="run the whole MSMQ integration suite against each defect")
    options = parser.parse_args()

    known = known_defects()
    defects = options.defects or known
    unknown = sorted(set(defects) - set(known))
    if unknown:
        print(f"unknown defects: {', '.join(unknown)}; known: {', '.join(known)}")
        return 2

    suite = ["-m", "msmq and not admin and not devbox", "integration"]
    ok = True
    code, summary, seconds = pytest(suite if options.full else ["-m", "catches", "integration"], "")
    print(f"{'no defects':32} {'PASS' if code == 0 else 'FAIL':7} {seconds:5.0f} s  {summary}")
    ok &= code == 0
    for defect in defects:
        code, summary, seconds = pytest(suite if options.full else ["--catching", defect, "integration"], defect)
        if code == 5:  # pytest: no tests collected
            verdict, caught = "NO TEST", False
        else:
            caught = code == 1
            verdict = "CAUGHT" if caught else "MISSED"
        ok &= caught
        print(f"{defect:32} {verdict:7} {seconds:5.0f} s  {summary}")
    print("PASSED: the suite passes clean and catches every defect" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
