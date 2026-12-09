"""Whole-stack smoke test: start every agent, the agent registry and the OTel collector, offline, and check them.

    python deploy/smoke.py                 # build, start, check, stop (exit 0 = every check passed)
    python deploy/smoke.py --keep          # leave the stack running afterwards
    python deploy/smoke.py --no-build      # reuse the images already built
    python deploy/smoke.py --no-otel       # without the collector (and its metric checks)

Standard library only. Needs Docker with Compose v2.20+ (include). The stack runs with no LLM and no keys
(deploy/docker-compose.offline.yml: rule-based scripted policies) on its own data under deploy/.smoke-data/, so
the apps' data/ folders are left alone. It uses the same host ports as the apps' own compose files, so stop
anything already on 8000, 8100, 8300, 8700, 8800, 8900, 9100, 9300, 9700, 9800, 4318 and 8889 first.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEPLOY = Path(__file__).resolve().parent
DATA = DEPLOY / ".smoke-data"
PROJECT = "harbor-agents-smoke"
REGISTRY = "http://127.0.0.1:8900"
METRICS = "http://127.0.0.1:8889/metrics"
AGENTS = ("chat", "claims", "desk", "expense", "scriptgen")
DATA_DIRS = ("agent-registry", "chat-assistant", "claims-agent", "expense-agent", "multi-agent-desk",
             "scriptgen-agent")

# event agents, called through the registry's gateway: (event, principal, expected route)
EVENTS = {
    "claims": ({"type": "claim.document_received", "claim_id": "CLM-5003", "document_id": "DOC-78"},
               "adjuster-07", "claims_intake"),
    "expense": ({"type": "expense.submitted", "report_id": "ER-3001"}, "expense-bot", "expense_review"),
    "scriptgen": ({"type": "script.requested", "test_case_id": "TC-089", "language": "python", "release": "v1"},
                  "qa-bot", "generate_script"),
}
DIRECT = {"claims": "http://127.0.0.1:8100", "expense": "http://127.0.0.1:8700",
          "scriptgen": "http://127.0.0.1:8800", "desk": "http://127.0.0.1:8300", "chat": "http://127.0.0.1:8000"}
CARD = "/.well-known/agent-card.json"


class Checks:
    def __init__(self) -> None:
        self.results: list[tuple[bool, str, str]] = []

    def check(self, ok: bool, name: str, detail: str = "") -> bool:
        self.results.append((bool(ok), name, detail))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{'  - ' + detail if detail and not ok else ''}", flush=True)
        return bool(ok)

    @property
    def failed(self) -> int:
        return sum(1 for ok, _, _ in self.results if not ok)


def http(method: str, url: str, body: Any = None, headers: dict[str, str] | None = None,
         timeout: float = 120) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except (urllib.error.URLError, OSError) as e:
        return 0, str(e)
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode("utf-8", "replace")


def compose(files: list[str], *args: str, env: dict[str, str], check: bool = True) -> int:
    cmd = ["docker", "compose", "-p", PROJECT]
    for f in files:
        cmd += ["-f", str(DEPLOY / f)]
    print("$", " ".join(cmd + list(args)), flush=True)
    rc = subprocess.run(cmd + list(args), env=env).returncode
    if check and rc != 0:
        raise SystemExit(f"docker compose {args[0]} failed with exit code {rc}")
    return rc


def fresh_data() -> None:
    """Empty data folders, writable by the containers' non-root user (uid 1000) on Linux too."""
    if DATA.exists():
        shutil.rmtree(DATA, ignore_errors=True)
    for name in DATA_DIRS:
        d = DATA / name
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO)


def wait_for_agents(timeout: float) -> list[dict[str, Any]]:
    """The registry polls every 2 s here; wait until it has seen every agent up (or give up)."""
    rows: list[dict[str, Any]] = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, rows = http("GET", f"{REGISTRY}/agents", timeout=10)
        if status == 200 and len(rows) == len(AGENTS) and all(r["status"] == "up" for r in rows):
            return rows
        time.sleep(2)
    return rows if isinstance(rows, list) else []


def metrics_text() -> str:
    try:
        with urllib.request.urlopen(METRICS, timeout=10) as r:
            return str(r.read().decode())
    except (urllib.error.URLError, OSError):
        return ""


def has_series(text: str, metric: str, **labels: str) -> bool:
    for line in text.splitlines():
        if line.startswith(metric) and all(f'{k}="{v}"' in line for k, v in labels.items()):
            return True
    return False


def run_checks(c: Checks, token: str, otel: bool, wait: float) -> None:
    auth = {"Authorization": f"Bearer {token}"}

    print("\nregistry catalogue", flush=True)
    rows = {r["name"]: r for r in wait_for_agents(wait)}
    c.check(sorted(rows) == list(AGENTS), "registry lists the five agents", str(sorted(rows)))
    for name in AGENTS:
        row = rows.get(name, {})
        c.check(row.get("status") == "up" and not row.get("problem"), f"{name} is up with a valid card",
                f"{row.get('status')}: {row.get('problem')}")
        status, card = http("GET", DIRECT[name] + CARD, timeout=10)
        _, listed = http("GET", f"{REGISTRY}/agents/{name}/card", timeout=10)
        c.check(status == 200 and card == listed, f"{name}: the registry's copy of the card is the agent's own")

    print("\ngateway", flush=True)
    c.check(http("POST", f"{REGISTRY}/agents/claims/events", {"event": {"type": "x"}})[0] == 401,
            "gateway refuses a call without the registry token")
    trace_id = secrets.token_hex(16)
    for name, (event, principal, route) in EVENTS.items():
        tp = f"00-{trace_id}-{secrets.token_hex(8)}-01"
        status, ep = http("POST", f"{REGISTRY}/agents/{name}/events", {"event": event},
                          {**auth, "X-Principal": principal, "traceparent": tp})
        ok = status == 200 and isinstance(ep, dict)
        c.check(ok and ep.get("route") == route and ep.get("outcome") == "finished",
                f"{name}: event through the gateway is handled ({route})",
                f"HTTP {status}: {str(ep)[:300]}")
        if ok:
            got = http("GET", f"{REGISTRY}/agents/{name}/episodes/{ep['episode_id']}", headers=auth)
            c.check(got == (200, ep), f"{name}: episode fetched through the gateway matches")
            c.check(http("GET", f"{DIRECT[name]}/episodes/{ep['episode_id']}")[1] == ep,
                    f"{name}: the same episode is on the agent itself")
    for name in ("desk", "chat"):
        c.check(http("POST", f"{REGISTRY}/agents/{name}/events", {"event": {"type": "x"}}, auth)[0] == 409,
                f"gateway does not forward to {name} (not an event agent)")

    print("\nagents called directly", flush=True)
    status, ep = http("POST", f"{DIRECT['desk']}/requests", {"message": "How much do I owe on POL-1002?"},
                      {"X-Principal": "M-1001"})
    c.check(status == 200 and isinstance(ep, dict) and ep.get("done") is True, "desk answers a member request",
            f"HTTP {status}: {str(ep)[:300]}")
    c.check(http("GET", f"{DIRECT['chat']}/healthz", timeout=10)[0] == 200, "chat assistant is healthy")

    print("\ntelemetry", flush=True)
    spans_file = DATA / "agent-registry" / "otel" / "spans.jsonl"
    text = spans_file.read_text(encoding="utf-8") if spans_file.exists() else ""
    c.check(text.count(trace_id) >= len(EVENTS), "gateway wrote a span per event, in the caller's trace")
    claims_file = DATA / "claims-agent" / "otel" / "spans.jsonl"
    text = claims_file.read_text(encoding="utf-8") if claims_file.exists() else ""
    c.check(trace_id in text, "claims-agent's own spans joined the same trace (traceparent forwarded)")
    if not otel:
        return
    want = [("harbor_agent_calls_total", {"service_name": "harbor-agent-registry", "gen_ai_agent_name": n})
            for n in EVENTS]
    want += [("harbor_agent_calls_total", {"service_name": "harbor-claims-agent"}),
             ("harbor_agent_duration_milliseconds_bucket", {"service_name": "harbor-agent-registry"}),
             ("harbor_gen_ai_input_tokens", {"gen_ai_agent_name": "expense", "gen_ai_provider_name": "SCRIPTED"}),
             ("harbor_gen_ai_output_tokens", {"gen_ai_agent_name": "scriptgen"}),
             ("harbor_gen_ai_cost", {"gen_ai_agent_name": "claims", "harbor_price_table_version": "example-1"})]
    deadline, metrics = time.time() + 60, ""
    while time.time() < deadline:            # spanmetrics flushes every 5 s
        metrics = metrics_text()
        if all(has_series(metrics, m, **lab) for m, lab in want):
            break
        time.sleep(3)
    for m, lab in want:
        c.check(has_series(metrics, m, **lab), f"collector metric {m} {lab}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep", action="store_true", help="leave the stack running")
    ap.add_argument("--no-build", action="store_true", help="do not rebuild the images")
    ap.add_argument("--no-otel", action="store_true", help="without the OTel collector")
    ap.add_argument("--wait", type=float, default=180, help="seconds to wait for the stack to come up")
    args = ap.parse_args(argv)

    files = ["docker-compose.yml", "docker-compose.offline.yml"] + ([] if args.no_otel else ["docker-compose.otel.yml"])
    token = secrets.token_hex(16)
    env = {**os.environ, "REGISTRY_TOKEN": token,
           "SUT_ENV_FILE": str(DEPLOY / ".smoke-data" / "none.env")}   # no root .env: no keys, no LLM settings
    compose(files, "down", "--remove-orphans", env=env, check=False)
    fresh_data()
    up = ["up", "-d", "--wait", "--wait-timeout", str(int(args.wait))] + ([] if args.no_build else ["--build"])
    c = Checks()
    try:
        compose(files, *up, env=env)
        run_checks(c, token, not args.no_otel, args.wait)
    finally:
        if c.failed or not c.results:
            compose(files, "ps", "-a", env=env, check=False)
            compose(files, "logs", "--tail", "40", env=env, check=False)
        if not args.keep:
            compose(files, "down", "--remove-orphans", env=env, check=False)
    print(f"\n{len(c.results) - c.failed} passed, {c.failed} failed", flush=True)
    return 1 if c.failed or not c.results else 0


if __name__ == "__main__":
    sys.exit(main())
