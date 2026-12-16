import json
import logging
import math
import os
import select
import signal
import subprocess
import threading
import time

from dashboard.plugins.base import CardSpec
from dashboard.plugins.custom_cards import MAX_FILE_BYTES, CardParser
from dashboard.plugins.safe_file import FileContentError
from dashboard.points import Point
from dashboard.settings import ExecPluginSettings

READ_BYTES = 65536
PASSED_ENVIRONMENT = ("PATH", "TZ", "LANG")

logger = logging.getLogger(__name__)


class ExecPlugin:
    """Runs a program on a schedule and reads one JSON card, with optional metrics, from its output."""

    def __init__(self, settings: ExecPluginSettings):
        self.name = f"exec.{settings.name}"
        self.every_seconds = settings.every_seconds
        self.card = CardSpec(
            plugin=self.name,
            type="timeseries",
            title=settings.name,
            series=[f"{self.name}.{metric}" for metric in settings.metrics],
        )
        self._settings = settings
        self._parser = CardParser()
        self._latest: dict | None = None
        self._error: str | None = None
        self._lock = threading.Lock()

    def collect(self, now: float) -> list[Point]:
        error = card = None
        points = []
        try:
            raw = self._run()
            card = self._parser.parse(self.name, raw, now)
            points = self._points(json.loads(raw).get("metrics", {}), now)
        except FileContentError as failure:
            error = str(failure)
        except (TimeoutError, subprocess.TimeoutExpired):
            error = "Timeout"
        except (OSError, ValueError, OverflowError, RecursionError) as failure:
            error = type(failure).__name__
        if error is not None and error != self._error:
            logger.warning("plugin %s failed: %s", self.name, error)
        with self._lock:
            self._error = error
            self._latest = card if error is None else self._latest
        return points

    def status(self, now: float) -> tuple[dict | None, str | None]:
        with self._lock:
            card = self._latest
            stale = card is not None and now - card["generated_at"] > card["max_age_seconds"]
            return card and {**card, "stale": stale}, self._error

    def _run(self) -> bytes:
        environment = {name: os.environ[name] for name in PASSED_ENVIRONMENT if name in os.environ}
        deadline = time.monotonic() + self._settings.timeout_seconds
        with subprocess.Popen(
            self._settings.command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=environment,
            start_new_session=True,
        ) as process:
            try:
                raw = _read_until(process.stdout.fileno(), deadline)
                exit_code = process.wait(max(0, deadline - time.monotonic()))
            finally:
                _kill_group(process.pid)
        if exit_code != 0:
            raise FileContentError(f"ExitCode{exit_code}")
        return raw

    def _points(self, metrics, now: float) -> list[Point]:
        if not isinstance(metrics, dict):
            raise FileContentError("InvalidMetrics")
        points = []
        for metric in self._settings.metrics:
            value = metrics.get(metric)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise FileContentError("InvalidMetrics")
            points.append(Point(f"{self.name}.{metric}", now, float(value)))
        return points


def _read_until(descriptor: int, deadline: float) -> bytes:
    raw = bytearray()
    while True:
        ready, _, _ = select.select([descriptor], [], [], max(0, deadline - time.monotonic()))
        if not ready:
            raise TimeoutError
        chunk = os.read(descriptor, READ_BYTES)
        if not chunk:
            return bytes(raw)
        raw += chunk
        if len(raw) > MAX_FILE_BYTES:
            raise FileContentError("OutputTooLarge")


def _kill_group(group: int) -> None:
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # macOS answers EPERM when the whole group has already exited.
        pass
