"""Run one role of the image:

    python -m pharmacy_assist server [--host 127.0.0.1] [--port 8600]
    python -m pharmacy_assist twin   [--host 127.0.0.1] [--port 8610]
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

import uvicorn

ROLES = {
    "server": ("pharmacy_assist.server.app:create_app", 8600),
    "twin": ("pharmacy_assist.twin.app:create_app", 8610),
}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m pharmacy_assist", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("role", choices=sorted(ROLES))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int)
    options = parser.parse_args(argv)
    factory, port = ROLES[options.role]
    uvicorn.run(factory, factory=True, host=options.host, port=options.port or port, log_level="warning")


if __name__ == "__main__":  # pragma: no cover
    main()
