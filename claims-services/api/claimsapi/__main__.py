"""python -m claimsapi [--host H] [--port P] [--config PATH] [--ui-dir DIR]"""
from __future__ import annotations

import argparse
import os

import uvicorn

from .app import create_app
from .settings import Settings


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="claimsapi", description="Harbor claims monitoring API (section 8)")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--config", help="the services' config.ini (default: CLAIMSAPI_CONFIG or C:\\ProgramData\\...)")
    p.add_argument("--ui-dir", help="serve this built Angular UI at / (default: CLAIMSAPI_UI_DIR, or no UI)")
    args = p.parse_args(argv)
    if args.config:
        os.environ["CLAIMSAPI_CONFIG"] = args.config
    if args.ui_dir:
        os.environ["CLAIMSAPI_UI_DIR"] = args.ui_dir
    settings = Settings.load()
    host = args.host or settings.host
    port = args.port or settings.port
    print(f"claimsapi: database {settings.db_path}, config {settings.config_path}, http://{host}:{port}/docs",
          flush=True)
    if settings.ui_dir:
        print(f"claimsapi: UI from {settings.ui_dir} at http://{host}:{port}/", flush=True)
    uvicorn.run(create_app(settings), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
