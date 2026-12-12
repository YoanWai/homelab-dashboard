import os
import signal
import sys
import threading

from dashboard.launcher import log, read_python_port, run_processes

GRACEFUL_SHUTDOWN_SECONDS = 3
BUILT_PYTHON_PORT = 8001


def main() -> None:
    if sys.argv[1:3] == ["launch", "--config"] and len(sys.argv) == 4:
        with open(sys.argv[3]) as config_file:
            launch_stack(sys.argv[3], read_python_port(config_file.read()))
        return
    serve()


def serve() -> None:
    import argparse
    from pathlib import Path

    import uvicorn

    from dashboard.app import create_app
    from dashboard.settings import load_settings

    parser = argparse.ArgumentParser(prog="dashboard")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve").add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings(args.config)
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=settings.python_port,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


def launch_stack(config: str, python_port: int) -> None:
    if python_port != BUILT_PYTHON_PORT:
        log("ERROR", f"python_port {python_port} differs from {BUILT_PYTHON_PORT} baked into the web build")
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
            "python": [sys.executable, "-m", "dashboard", "serve", "--config", config],
            "web": ["node", "/app/web/server.js"],
        },
        stop,
        env=environment,
    )


if __name__ == "__main__":
    main()
