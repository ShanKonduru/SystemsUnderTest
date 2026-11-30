"""Settings for the server and the twin, all from the environment (and the nearest .env in local runs)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pharmacy_assist.defects import parse as parse_defects

PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:  # local runs: load the nearest .env; real environment variables win
    from dotenv import load_dotenv

    for _folder in (PROJECT_ROOT, *PROJECT_ROOT.parents):
        if (_folder / ".env").is_file():
            load_dotenv(_folder / ".env", override=False)
            break
except ImportError:  # pragma: no cover - python-dotenv is a declared dependency
    pass


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _today() -> date:
    return date.fromisoformat(_env("PHARMACY_TODAY", "2026-11-03"))


@dataclass
class ServerSettings:
    data_dir: Path = field(default_factory=lambda: Path(_env("PHARMACY_DATA", str(PROJECT_ROOT / "data" / "server"))))
    today: date = field(default_factory=_today)
    # every seeded user signs in with this password (the badge and fingerprint need none)
    password: str = field(default_factory=lambda: _env("PHARMACY_PASSWORD", "harbor"))
    twin_url: str = field(default_factory=lambda: _env("PHARMACY_TWIN_URL", "http://127.0.0.1:8610").rstrip("/"))
    twin_timeout: float = field(default_factory=lambda: float(_env("PHARMACY_TWIN_TIMEOUT", "3")))
    # /sandbox/status and /sandbox/reset need this token; empty refuses them all
    sandbox_token: str = field(default_factory=lambda: os.environ.get("PHARMACY_SANDBOX_TOKEN", ""))
    defects: frozenset[str] = field(default_factory=lambda: parse_defects(os.environ.get("PHARMACY_DEFECTS")))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "pharmacy.db"


@dataclass
class TwinSettings:
    data_dir: Path = field(default_factory=lambda: Path(_env("TWIN_DATA", str(PROJECT_ROOT / "data" / "twin"))))
    sandbox_token: str = field(default_factory=lambda: os.environ.get("TWIN_SANDBOX_TOKEN", ""))

    @property
    def state_path(self) -> Path:
        return self.data_dir / "twin.json"
