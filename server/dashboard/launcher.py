import logging
import subprocess
import threading
import time

logger = logging.getLogger("dashboard.launcher")

POLL_SECONDS = 0.1
KILL_AFTER_SECONDS = 5
MAX_RESTART_DELAY_SECONDS = 30
STABLE_AFTER_SECONDS = 60


def backoff_delay(failures_in_a_row: int, restart_delay: float) -> float:
    return min(restart_delay * 2**failures_in_a_row, MAX_RESTART_DELAY_SECONDS)


def run_processes(
    commands: dict[str, list[str]],
    stop: threading.Event,
    restart_delay: float = 1.0,
    env: dict[str, str] | None = None,
) -> None:
    running: dict[str, subprocess.Popen] = {}
    started_at: dict[str, float] = {}
    exited_at: dict[str, float] = {}
    failures_in_a_row = dict.fromkeys(commands, 0)
    try:
        for name, command in commands.items():
            running[name] = subprocess.Popen(command, env=env)
            started_at[name] = time.monotonic()
        while not stop.wait(POLL_SECONDS):
            for name, process in list(running.items()):
                exit_code = process.poll()
                if exit_code is None:
                    continue
                if name not in exited_at:
                    exited_at[name] = time.monotonic()
                    if exited_at[name] - started_at[name] >= STABLE_AFTER_SECONDS:
                        failures_in_a_row[name] = 0
                delay = backoff_delay(failures_in_a_row[name], restart_delay)
                if time.monotonic() - exited_at[name] < delay:
                    continue
                logger.warning("restarting %s after exit code %s, waited %.1fs", name, exit_code, delay)
                running[name] = subprocess.Popen(commands[name], env=env)
                started_at[name] = time.monotonic()
                failures_in_a_row[name] += 1
                del exited_at[name]
    finally:
        _terminate_all(list(running.values()))


def _terminate_all(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is None:
            process.terminate()
    deadline = time.monotonic() + KILL_AFTER_SECONDS
    for process in processes:
        try:
            process.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            logger.warning("killing pid %s after %ss", process.pid, KILL_AFTER_SECONDS)
            process.kill()
            process.wait()
