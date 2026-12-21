"""API settings: the services' own config.ini (section 11) plus CLAIMSAPI_* environment overrides.

The API reads the same config.ini as the services, so it always looks at the same database
and queues they use:

    CLAIMSAPI_CONFIG          config.ini path (default C:\\ProgramData\\HarborClaims\\config.ini)
    CLAIMSAPI_HOST / CLAIMSAPI_PORT   where to listen (default 127.0.0.1:8740)
    CLAIMSAPI_CORS_ORIGINS    comma-separated (default http://localhost:4240, the Angular dev server)
    CLAIMSAPI_STALE_AFTER_SEC heartbeat age that marks a running service as stale (default 15)
    CLAIMSAPI_UI_DIR          a built Angular UI (ui/dist/claimsui/browser) to serve at / (default: none)

The [file_ingest] section (step 13) tells the API where ClaimFileIngestSvc keeps its files:
the demo upload (POST /api/files) writes into inbox_dir, and a file's ack is read from
archive_dir or rejected_dir.
"""
from __future__ import annotations

import configparser
import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG = Path(r"C:\ProgramData\HarborClaims\config.ini")


@dataclass(frozen=True)
class ServiceInfo:
    key: str           # "intake"
    short_name: str    # "Intake": service_heartbeats.service_name
    scm_name: str      # "HarborClaimIntake"
    display_name: str


# Section 11, in pipeline order: the file drop (step 13) feeds harbor.claims.intake.
SERVICES = (
    ServiceInfo("file_ingest", "FileIngest", "HarborClaimFileIngest", "Harbor Claim File Ingest"),
    ServiceInfo("intake", "Intake", "HarborClaimIntake", "Harbor Claim Intake"),
    ServiceInfo("validator", "Validator", "HarborClaimValidator", "Harbor Claim Validator"),
    ServiceInfo("adjudicator", "Adjudicator", "HarborClaimAdjudicator", "Harbor Claim Adjudicator"),
)

QUEUE_KEYS = ("intake", "validate", "adjudicate", "result", "error")


def _default_queues() -> dict[str, str]:
    return {k: rf".\private$\harbor.claims.{k}" for k in QUEUE_KEYS}


EDI_ROOT = Path(r"C:\ProgramData\HarborClaims\edi")


@dataclass(frozen=True)
class FileIngestSettings:
    """Section 11 [file_ingest], the parts the API needs."""

    inbox_dir: Path = EDI_ROOT / "inbox"
    archive_dir: Path = EDI_ROOT / "archive"
    rejected_dir: Path = EDI_ROOT / "rejected"
    file_patterns: tuple[str, ...] = ("*.837", "*.x12", "*.edi")
    max_file_bytes: int = 10_485_760

    def matches(self, name: str) -> bool:
        """The service's own rule: a case-insensitive wildcard match on any pattern."""
        return any(fnmatch.fnmatchcase(name.lower(), p.lower()) for p in self.file_patterns)

    @classmethod
    def from_ini(cls, ini: configparser.ConfigParser) -> FileIngestSettings:
        if not ini.has_section("file_ingest"):
            return cls()
        kwargs: dict[str, object] = {}
        for key in ("inbox_dir", "archive_dir", "rejected_dir"):
            if ini.has_option("file_ingest", key):
                kwargs[key] = Path(ini.get("file_ingest", key).strip())
        if ini.has_option("file_ingest", "file_patterns"):
            kwargs["file_patterns"] = tuple(
                p.strip() for p in ini.get("file_ingest", "file_patterns").split(";") if p.strip())
        if ini.has_option("file_ingest", "max_file_bytes"):
            kwargs["max_file_bytes"] = int(ini.get("file_ingest", "max_file_bytes").strip())
        return cls(**kwargs)  # type: ignore[arg-type]


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path(r"C:\ProgramData\HarborClaims\claims.db")
    queues: dict[str, str] = field(default_factory=_default_queues)
    host: str = "127.0.0.1"
    port: int = 8740
    cors_origins: tuple[str, ...] = ("http://localhost:4240",)
    stale_after_sec: float = 15.0
    config_path: Path | None = None
    ui_dir: Path | None = None
    file_ingest: FileIngestSettings = field(default_factory=FileIngestSettings)

    @classmethod
    def from_ini_text(cls, text: str, **overrides: object) -> Settings:
        ini = configparser.ConfigParser(interpolation=None, comment_prefixes=(";", "#"), inline_comment_prefixes=None)
        ini.read_string(text)
        queues = _default_queues()
        if ini.has_section("queues"):
            for k in QUEUE_KEYS:
                if ini.has_option("queues", k):
                    queues[k] = ini.get("queues", k).strip()
        kwargs: dict[str, object] = {"queues": queues, "file_ingest": FileIngestSettings.from_ini(ini)}
        if ini.has_option("common", "db_path"):
            kwargs["db_path"] = Path(ini.get("common", "db_path").strip())
        kwargs.update(overrides)
        return cls(**kwargs)  # type: ignore[arg-type]

    @classmethod
    def load(cls, environ: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if environ is None else environ)
        config = Path(env.get("CLAIMSAPI_CONFIG", str(DEFAULT_CONFIG)))
        overrides: dict[str, object] = {"config_path": config}
        if "CLAIMSAPI_HOST" in env:
            overrides["host"] = env["CLAIMSAPI_HOST"]
        if "CLAIMSAPI_PORT" in env:
            overrides["port"] = int(env["CLAIMSAPI_PORT"])
        if "CLAIMSAPI_CORS_ORIGINS" in env:
            overrides["cors_origins"] = tuple(o.strip() for o in env["CLAIMSAPI_CORS_ORIGINS"].split(",") if o.strip())
        if "CLAIMSAPI_STALE_AFTER_SEC" in env:
            overrides["stale_after_sec"] = float(env["CLAIMSAPI_STALE_AFTER_SEC"])
        if env.get("CLAIMSAPI_UI_DIR"):
            overrides["ui_dir"] = Path(env["CLAIMSAPI_UI_DIR"])
        text = config.read_text(encoding="utf-8-sig") if config.is_file() else ""
        return cls.from_ini_text(text, **overrides)
