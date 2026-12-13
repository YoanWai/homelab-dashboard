import os
import signal
import sys
import threading
import time

POLL_SECONDS = 1.0
SHUTDOWN_POLL_SECONDS = 0.05
KILL_AFTER_SECONDS = 5
MAX_RESTART_DELAY_SECONDS = 30
STABLE_AFTER_SECONDS = 60


PYTHON_PORT_KEY = "python_port:"
DEFAULT_PYTHON_PORT = 8001


def log(level: str, message: str) -> None:
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {level} dashboard.launcher {message}", file=sys.stderr, flush=True)


def read_python_port(config_text: str) -> int:
    for line in config_text.splitlines():
        if line.startswith(PYTHON_PORT_KEY):
            value = line.removeprefix(PYTHON_PORT_KEY).split("#")[0].strip().strip("\"'")
            if not value.isdigit():
                raise ValueError(f"python_port {value!r} is not a port number")
            return int(value)
    return DEFAULT_PYTHON_PORT


def backoff_delay(failures_in_a_row: int, restart_delay: float) -> float:
    return min(restart_delay * 2**failures_in_a_row, MAX_RESTART_DELAY_SECONDS)


def _spawn(command: list[str], env: dict[str, str]) -> int:
    return os.posix_spawnp(command[0], command, env, setsigdef=[signal.SIGPIPE])


def _exit_code(pid: int) -> int | None:
    finished_pid, status = os.waitpid(pid, os.WNOHANG)
    return os.waitstatus_to_exitcode(status) if finished_pid else None


def run_processes(
    commands: dict[str, list[str]],
    stop: threading.Event,
    restart_delay: float = 1.0,
    env: dict[str, str] | None = None,
    poll_seconds: float = POLL_SECONDS,
) -> None:
    child_env = dict(os.environ) if env is None else env
    running: dict[str, int] = {}
    started_at: dict[str, float] = {}
    exited_at: dict[str, float] = {}
    exit_codes: dict[str, int] = {}
    failures_in_a_row = dict.fromkeys(commands, 0)
    try:
        for name, command in commands.items():
            running[name] = _spawn(command, child_env)
            started_at[name] = time.monotonic()
        while not stop.wait(poll_seconds):
            for name, pid in list(running.items()):
                if name not in exited_at:
                    exit_code = _exit_code(pid)
                    if exit_code is None:
                        continue
                    exit_codes[name] = exit_code
                    exited_at[name] = time.monotonic()
                    if exited_at[name] - started_at[name] >= STABLE_AFTER_SECONDS:
                        failures_in_a_row[name] = 0
                delay = backoff_delay(failures_in_a_row[name], restart_delay)
                if time.monotonic() - exited_at[name] < delay:
                    continue
                log("WARNING", f"restarting {name} after exit code {exit_codes[name]}, waited {delay:.1f}s")
                running[name] = _spawn(commands[name], child_env)
                started_at[name] = time.monotonic()
                failures_in_a_row[name] += 1
                del exited_at[name]
    finally:
        _terminate_all([pid for name, pid in running.items() if name not in exited_at])


def _terminate_all(pids: list[int]) -> None:
    for pid in pids:
        os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + KILL_AFTER_SECONDS
    for pid in pids:
        while _exit_code(pid) is None:
            if time.monotonic() >= deadline:
                log("WARNING", f"killing pid {pid} after {KILL_AFTER_SECONDS}s")
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                break
            time.sleep(SHUTDOWN_POLL_SECONDS)
