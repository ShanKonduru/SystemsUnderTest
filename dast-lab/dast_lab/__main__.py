"""python -m dast_lab [--host 127.0.0.1] [--port 8200]"""

import argparse

import uvicorn


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m dast_lab", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8200)
    args = parser.parse_args(argv)
    uvicorn.run("dast_lab.server:app", host=args.host, port=args.port, server_header=False)


if __name__ == "__main__":  # pragma: no cover
    main()
