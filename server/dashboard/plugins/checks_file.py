import json
import logging
import math
import os
import re
import stat
import threading
from collections.abc import Callable
from pathlib import Path

from dashboard.alerts.rules import AlertSignal

MAX_FILE_BYTES = 1024 * 1024
READ_INTERVAL_SECONDS = 30
CHECK_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
SEVERITIES = ("warning", "critical")
STALE_KEY = "checks:stale"
KEY_PREFIX = "check:"
MAX_FUTURE_SECONDS = 300
MAX_MESSAGE_CHARS = 200
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
WHITESPACE = re.compile(r"\s+")

logger = logging.getLogger(__name__)


class ChecksFileError(Exception):
    pass


def clean_message(message: str) -> str:
    cleaned = WHITESPACE.sub(" ", CONTROL_CHARACTERS.sub(" ", message)).strip()
    return cleaned if len(cleaned) <= MAX_MESSAGE_CHARS else cleaned[: MAX_MESSAGE_CHARS - 3] + "..."


def format_age(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 120 else f"{int(seconds // 60)} min"


class ChecksFilePlugin:
    def __init__(self, path: Path, max_age_seconds: int, active_keys: Callable[[], set[str]]):
        self.path = path
        self.max_age_seconds = max_age_seconds
        self.active_keys = active_keys
        self._last_read = float("-inf")
        self._generated_at: float | None = None
        self._checks: list[dict] = []
        self._error: str | None = None
        self._logged_error: str | None = None
        self._warned_entries: set[str] = set()
        self._invalid_keys: set[str] = set()
        self._lock = threading.Lock()

    def _refresh(self, now: float) -> None:
        if now - self._last_read < READ_INTERVAL_SECONDS:
            return
        self._last_read = now
        try:
            document = self._read_document(now)
        except ChecksFileError as error:
            self._error = str(error)
        except (OSError, ValueError, OverflowError, RecursionError) as error:
            self._error = type(error).__name__
        else:
            self._error = None
            self._generated_at = document["generated_at"]
            self._checks = self._valid_entries(document["checks"])
            return
        if self._error != self._logged_error:
            logger.warning("checks file unreadable: %s", self._error)
        self._logged_error = self._error

    def _read_document(self, now: float) -> dict:
        descriptor = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise ChecksFileError("NotRegularFile")
            raw = handle.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ChecksFileError("FileTooLarge")
        document = json.loads(raw)
        generated_at = document.get("generated_at") if isinstance(document, dict) else None
        if isinstance(generated_at, bool) or not isinstance(generated_at, (int, float)):
            raise ChecksFileError("InvalidDocument")
        if not math.isfinite(generated_at) or generated_at - now > MAX_FUTURE_SECONDS:
            raise ChecksFileError("InvalidDocument")
        if not isinstance(document.get("checks"), list):
            raise ChecksFileError("InvalidDocument")
        return document

    def _valid_entries(self, entries: list) -> list[dict]:
        valid: dict[str, dict] = {}
        self._invalid_keys = set()
        for index, entry in enumerate(entries):
            name = entry.get("key") if isinstance(entry, dict) else None
            label = name if isinstance(name, str) and CHECK_KEY.fullmatch(name) else f"entry {index}"
            severity = entry.get("severity", "warning") if isinstance(entry, dict) else None
            if label != name or not isinstance(entry.get("ok"), bool) or not isinstance(entry.get("message"), str) or severity not in SEVERITIES:
                if label == name:
                    self._invalid_keys.add(name)
                if label not in self._warned_entries:
                    self._warned_entries.add(label)
                    logger.warning("checks file: skipping invalid %s", label)
                continue
            valid[name] = {"key": name, "ok": entry["ok"], "severity": severity, "message": clean_message(entry["message"])}
        return list(valid.values())

    def _is_stale(self, now: float) -> bool:
        return self._error is not None or self._generated_at is None or now - self._generated_at > self.max_age_seconds

    def status(self, now: float) -> dict:
        with self._lock:
            return self._status(now)

    def _status(self, now: float) -> dict:
        self._refresh(now)
        return {
            "configured": True,
            "generated_at": self._generated_at,
            "stale": self._is_stale(now),
            "error": self._error,
            "checks": self._checks,
        }

    def signals(self, now: float) -> list[AlertSignal]:
        with self._lock:
            return self._signals(now)

    def _signals(self, now: float) -> list[AlertSignal]:
        self._refresh(now)
        if self._is_stale(now):
            reason = self._error or f"last updated {format_age(now - self._generated_at)} ago"
            return [AlertSignal(STALE_KEY, True, "warning", f"Checks file is stale ({reason})")]
        signals = [AlertSignal(STALE_KEY, False, "warning", "Checks file is fresh")]
        current = {check["key"] for check in self._checks}
        signals += [
            AlertSignal(f"{KEY_PREFIX}{check['key']}", not check["ok"], check["severity"], check["message"])
            for check in self._checks
        ]
        active = {key.removeprefix(KEY_PREFIX) for key in self.active_keys() if key.startswith(KEY_PREFIX)}
        signals += [
            AlertSignal(f"{KEY_PREFIX}{key}", False, "warning", "Check removed")
            for key in sorted(active - current - self._invalid_keys)
        ]
        return signals
