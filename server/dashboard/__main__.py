import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

from dashboard.launcher import run_processes
from dashboard.settings import load_settings

GRACEFUL_SHUTDOWN_SECONDS = 3
BUILT_PYTHON_PORT = 8001

logger = logging.getLogger("dashboard")


def main() -> None:
    parser = argparse.ArgumentParser(prog="dashboard")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--config", type=Path, required=True)
    launch = commands.add_parser("launch")
    launch.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()

    settings = load_settings(args.config)
    if args.command == "launch":
        launch_stack(args.config, settings.python_port)
        return
    import uvicorn

    from dashboard.app import create_app

    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=settings.python_port,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


def launch_stack(config: Path, python_port: int) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if python_port != BUILT_PYTHON_PORT:
        logger.error("python_port %s differs from %s baked into the web build", python_port, BUILT_PYTHON_PORT)
        sys.exit(1)
    stop = threading.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stop.set())
    environment = {
        **os.environ,
        "PYTHON_URL": f"http://127.0.0.1:{python_port}",
        "PORT": "3000",
        "HOSTNAME": "0.0.0.0",
    }
    run_processes(
        {
            "python": [sys.executable, "-m", "dashboard", "serve", "--config", str(config)],
            "web": ["node", "/app/web/server.js"],
        },
        stop,
        env=environment,
    )


if __name__ == "__main__":
    main()
