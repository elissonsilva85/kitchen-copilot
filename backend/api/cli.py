"""``kitchen-copilot`` command line."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import uvicorn

from backend.api.config import LOCAL_HOSTS
from backend.core.sim.scenario import scenario_names

PACKAGE_DIR = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="kitchen-copilot", description="100% local AI cooking assistant")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the API server")
    serve.add_argument("--host", default=None, help="bind address (default: 127.0.0.1, localhost only)")
    serve.add_argument(
        "--port", type=int, default=int(os.environ.get("KC_PORT", "8000")), help="default: $KC_PORT or 8000"
    )
    serve.add_argument("--vision", choices=["real", "sim", "none"], help="detections from (default: real)")
    serve.add_argument("--scenario", help=f"with --vision sim: {', '.join(scenario_names())}, or a YAML file")
    serve.add_argument("--speed", type=float, help="with --vision sim: time factor (default: 1)")
    serve.add_argument("--data-dir", help="settings, zones and recordings (default: ./data)")
    serve.add_argument(
        "--autostart",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="start a session at boot (default: only with --vision sim)",
    )
    serve.add_argument("--reload", action="store_true", help="auto-reload on code changes (dev)")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    # The app is built by uvicorn (in a child process with --reload): hand options over as KC_* variables.
    for name in ("host", "vision", "scenario", "speed", "data_dir", "autostart"):
        if (value := getattr(args, name)) is not None:
            os.environ[f"KC_{name.upper()}"] = str(value)
    host = os.environ.setdefault("KC_HOST", "127.0.0.1")
    if host not in LOCAL_HOSTS:
        logging.getLogger("kitchen-copilot").warning(
            "Binding to %s exposes the API on your network WITHOUT authentication.", host
        )
    uvicorn.run(
        "backend.api.app:create_app",
        factory=True,
        host=host,
        port=args.port,
        reload=args.reload,
        # Not the whole checkout: node_modules and .venv are huge.
        reload_dirs=[str(PACKAGE_DIR)] if args.reload else None,
        timeout_graceful_shutdown=2,  # MJPEG streams never end by themselves
    )


if __name__ == "__main__":
    main()
