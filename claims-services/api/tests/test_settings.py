"""The API reads the services' config.ini (section 11)."""
from __future__ import annotations

from pathlib import Path

from claimsapi.settings import Settings

INI = """\
[common]
db_path        = D:\\Data\\claims.db
log_level      = INFO
; a comment

[queues]
intake         = .\\private$\\x.intake
error          = .\\private$\\x.error

[test_hooks]
enabled = false
"""


def test_reads_db_path_and_queues_from_the_services_config():
    s = Settings.from_ini_text(INI)
    assert s.db_path == Path(r"D:\Data\claims.db")
    assert s.queues["intake"] == r".\private$\x.intake"
    assert s.queues["error"] == r".\private$\x.error"
    assert s.queues["validate"] == r".\private$\harbor.claims.validate", "missing keys keep the section 3 default"


def test_missing_config_gives_the_defaults(tmp_path):
    s = Settings.load({"CLAIMSAPI_CONFIG": str(tmp_path / "none.ini")})
    assert s.db_path == Path(r"C:\ProgramData\HarborClaims\claims.db")
    assert (s.host, s.port, s.cors_origins, s.stale_after_sec) == ("127.0.0.1", 8740, ("http://localhost:4240",), 15)


def test_environment_overrides(tmp_path):
    cfg = tmp_path / "config.ini"
    cfg.write_bytes(b"\xef\xbb\xbf" + INI.encode())  # tolerate a BOM, like the services do
    s = Settings.load({"CLAIMSAPI_CONFIG": str(cfg), "CLAIMSAPI_PORT": "8123", "CLAIMSAPI_HOST": "0.0.0.0",
                       "CLAIMSAPI_CORS_ORIGINS": "http://a, http://b", "CLAIMSAPI_STALE_AFTER_SEC": "3"})
    assert s.config_path == cfg
    assert s.db_path == Path(r"D:\Data\claims.db")
    assert (s.host, s.port, s.cors_origins, s.stale_after_sec) == ("0.0.0.0", 8123, ("http://a", "http://b"), 3.0)


def test_ui_dir_is_off_unless_set(tmp_path):
    assert Settings.load({"CLAIMSAPI_CONFIG": str(tmp_path / "none.ini")}).ui_dir is None
    s = Settings.load({"CLAIMSAPI_CONFIG": str(tmp_path / "none.ini"), "CLAIMSAPI_UI_DIR": str(tmp_path)})
    assert s.ui_dir == tmp_path
