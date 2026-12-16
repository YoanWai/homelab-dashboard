import os
import signal
import sys
import threading

from dashboard.launcher import log, read_python_port, run_processes

GRACEFUL_SHUTDOWN_SECONDS = 3
BUILT_PYTHON_PORT = 8001
MIN_PASSWORD_CHARS = 10


def main() -> None:
    if sys.argv[1:3] == ["launch", "--config"] and len(sys.argv) == 4:
        with open(sys.argv[3]) as config_file:
            config_text = config_file.read()
        try:
            python_port = read_python_port(config_text)
        except ValueError as error:
            log("ERROR", f"{sys.argv[3]}: {error}")
            sys.exit(1)
        launch_stack(sys.argv[3], python_port)
        return
    if sys.argv[1:] == ["hash-password"]:
        print_password_hash()
        return
    serve()


def print_password_hash() -> None:
    import getpass

    from dashboard.auth import hash_password

    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_CHARS:
        sys.exit(f"use at least {MIN_PASSWORD_CHARS} characters")
    if getpass.getpass("Again: ") != password:
        sys.exit("the passwords differ")
    print(hash_password(password))


def serve() -> None:
    import argparse
    import logging
    from pathlib import Path

    import uvicorn

    from dashboard.app import create_app
    from dashboard.heartbeats import RedactPingTokens
    from dashboard.settings import load_settings

    parser = argparse.ArgumentParser(prog="dashboard")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve").add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("uvicorn.access").addFilter(RedactPingTokens())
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
