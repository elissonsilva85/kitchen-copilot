"""``kitchen-copilot`` command line (Phase 1: ``serve`` only; extended in Phase 2)."""

from __future__ import annotations

import argparse
import logging
import os

import uvicorn


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="kitchen-copilot", description="100% local AI cooking assistant")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the API server")
    serve.add_argument("--host", default="127.0.0.1", help="bind address (default: localhost only)")
    serve.add_argument(
        "--port", type=int, default=int(os.environ.get("KC_PORT", "8000")), help="default: $KC_PORT or 8000"
    )
    serve.add_argument("--reload", action="store_true", help="auto-reload on code changes (dev)")
    args = parser.parse_args(argv)

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        logging.getLogger("kitchen-copilot").warning(
            "Binding to %s exposes the API on your network WITHOUT authentication.", args.host
        )
    uvicorn.run(
        "backend.api.app:create_app", factory=True, host=args.host, port=args.port, reload=args.reload
    )


if __name__ == "__main__":
    main()
