import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path

from dashboard.plugins.safe_file import FileContentError, clean_text, read_regular_file, require_timestamp

SCHEMA = "runrack.snapshot/v1"
MAX_FILE_BYTES = 2 * 1024 * 1024
READ_INTERVAL_SECONDS = 10
STALE_AFTER_SECONDS = 60
MAX_RUNNERS = 100
MAX_RESULTS = 200
MAX_STEPS = 200
MAX_PENDING_RESULTS = 1000
MAX_RECORDED_KEYS = 5000
NAME_CHARS = 100
TITLE_CHARS = 200
REF_CHARS = 100
SHA_CHARS = 64
URL_CHARS = 300
RUNNER_STATUSES = ("busy", "idle", "offline", "starting")
STEP_STATUSES = ("completed", "in_progress", "pending")
CONCLUSIONS = ("success", "failure", "cancelled", "skipped")
GITHUB_URL = re.compile(r"https://github\.com/[A-Za-z0-9._~:/?#@!$&'()*+,;=%-]*")

logger = logging.getLogger(__name__)


def parse_time(value) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.year <= 1:
        return None
    return parsed.timestamp()


def github_url(value) -> str:
    if isinstance(value, str) and len(value) <= URL_CHARS and GITHUB_URL.fullmatch(value):
        return value
    return ""


def _text(value, limit: int) -> str:
    return clean_text(value, limit) if isinstance(value, str) else ""


def _count(value) -> int:
    return value if type(value) is int and value > 0 else 0


def _seconds(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 10**9:
        return None
    return float(value)


def result_key(result: dict) -> tuple:
    return (
        result["job_id"],
        "" if result["job_id"] else result["runner"],
        result["run_id"],
        result["attempt"],
        result["job"],
        result["finished_at"],
    )


def _job_fields(raw: dict) -> dict:
    return {
        "job": _text(raw.get("name"), NAME_CHARS),
        "repo": _text(raw.get("repo"), NAME_CHARS),
        "workflow": _text(raw.get("workflow"), NAME_CHARS),
        "branch": _text(raw.get("branch"), REF_CHARS),
        "actor": _text(raw.get("actor"), NAME_CHARS),
        "pr": _count(raw.get("pr")),
        "sha": _text(raw.get("sha"), SHA_CHARS),
        "title": _text(raw.get("title"), TITLE_CHARS),
        "url": github_url(raw.get("url")),
        "run_id": _count(raw.get("runId")),
        "attempt": _count(raw.get("attempt")),
    }


def parse_result(raw, now: float) -> dict | None:
    if not isinstance(raw, dict):
        return None
    finished_at = parse_time(raw.get("finishedAt"))
    runner_id = _text(raw.get("runnerId"), 200)
    duration = _seconds(raw.get("duration"))
    if finished_at is None or finished_at - now > 300 or not runner_id or duration is None:
        return None
    conclusion = raw.get("conclusion")
    return {
        "runner_id": runner_id,
        "runner": _text(raw.get("runner"), NAME_CHARS),
        "scope": _text(raw.get("scope"), NAME_CHARS),
        "job_id": _text(raw.get("id"), 200),
        "conclusion": conclusion if conclusion in CONCLUSIONS else "unknown",
        "duration_seconds": duration,
        "finished_at": finished_at,
        **_job_fields(raw),
    }


def _step(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("name"), NAME_CHARS)
    if not name:
        return None
    conclusion = raw.get("conclusion")
    return {
        "name": name,
        "status": raw.get("status") if raw.get("status") in STEP_STATUSES else "pending",
        "conclusion": conclusion if conclusion in CONCLUSIONS else "",
        "duration_seconds": _seconds(raw.get("duration")),
    }


def step_progress(steps: list[dict], step_count: int, source: str) -> tuple[int, int]:
    if source == "api":
        done = max((index + 1 for index, step in enumerate(steps) if step["status"] != "pending"), default=0)
        return done, len(steps)
    return min(len(steps), step_count), step_count


def current_step(steps: list[dict]) -> str:
    if not steps:
        return "Set up job"
    return next((step["name"] for step in reversed(steps) if step["status"] == "in_progress"), "")


def parse_job(raw, taken_at: float) -> dict | None:
    if not isinstance(raw, dict):
        return None
    steps = [step for step in map(_step, raw["steps"][:MAX_STEPS]) if step] if isinstance(raw.get("steps"), list) else []
    source = raw.get("source") if raw.get("source") in ("api", "diag") else "none"
    done, total = step_progress(steps, _count(raw.get("stepCount")), source)
    started_at = parse_time(raw.get("startedAt"))
    expected = _seconds(raw.get("expected"))
    return {
        "job_id": _text(raw.get("id"), 200),
        **_job_fields(raw),
        "started_at": started_at,
        "elapsed_seconds": None if started_at is None else max(0.0, taken_at - started_at),
        "expected_seconds": expected or None,
        "steps": steps,
        "steps_done": done,
        "steps_total": total,
        "current_step": current_step(steps),
    }


def parse_runner(raw, taken_at: float, now: float) -> dict | None:
    if not isinstance(raw, dict):
        return None
    runner_id = _text(raw.get("id"), 200)
    if not runner_id:
        return None
    status = raw.get("status")
    return {
        "id": runner_id,
        "name": _text(raw.get("name"), NAME_CHARS),
        "scope": _text(raw.get("scope"), NAME_CHARS),
        "status": status if status in RUNNER_STATUSES else "unknown",
        "job": parse_job(raw.get("job"), taken_at),
        "last": parse_result(raw.get("last"), now),
    }


class CiSnapshotPlugin:
    def __init__(self, path: Path):
        self.path = path
        self._last_read = float("-inf")
        self._taken_at: float | None = None
        self._runners: list[dict] = []
        self._error: str | None = None
        self._logged_error: str | None = None
        self._warned_invalid = False
        self._unrecorded: dict[tuple, dict] = {}
        self._recorded: dict[tuple, None] = {}
        self._lock = threading.Lock()

    def status(self, now: float) -> dict:
        with self._lock:
            self._refresh(now)
            return {
                "configured": True,
                "stale": self._error is not None or self._taken_at is None or now - self._taken_at > STALE_AFTER_SECONDS,
                "error": self._error,
                "taken_at": self._taken_at,
                "runners": self._runners,
            }

    def take_results(self, now: float) -> list[dict]:
        with self._lock:
            self._refresh(now)
            return list(self._unrecorded.values())

    def confirm_recorded(self, results: list[dict]) -> None:
        with self._lock:
            for result in results:
                key = result_key(result)
                self._unrecorded.pop(key, None)
                self._recorded[key] = None
            while len(self._recorded) > MAX_RECORDED_KEYS:
                del self._recorded[next(iter(self._recorded))]

    def _refresh(self, now: float) -> None:
        if now - self._last_read < READ_INTERVAL_SECONDS:
            return
        self._last_read = now
        try:
            self._load(now)
        except FileContentError as error:
            self._error = str(error)
        except (OSError, ValueError, OverflowError, RecursionError) as error:
            self._error = type(error).__name__
        else:
            self._error = None
            self._logged_error = None
            return
        if self._error != self._logged_error:
            logger.warning("ci snapshot unreadable: %s", self._error)
        self._logged_error = self._error

    def _load(self, now: float) -> None:
        document = json.loads(read_regular_file(self.path, MAX_FILE_BYTES))
        if not isinstance(document, dict):
            raise FileContentError("InvalidDocument")
        if document.get("schema") != SCHEMA:
            raise FileContentError("UnsupportedSchema")
        taken_at = parse_time(document.get("takenAt"))
        runners, recent = document.get("runners"), document.get("recent")
        if taken_at is None or not isinstance(runners, list) or not isinstance(recent, list):
            raise FileContentError("InvalidDocument")
        require_timestamp(taken_at, now)
        parsed_runners = [parse_runner(raw, taken_at, now) for raw in runners[:MAX_RUNNERS]]
        parsed_recent = [parse_result(raw, now) for raw in recent[:MAX_RESULTS]]
        skipped = parsed_runners.count(None) + parsed_recent.count(None)
        if skipped and not self._warned_invalid:
            logger.warning("ci snapshot: skipping %d invalid entries", skipped)
        self._warned_invalid = bool(skipped)
        last_results = [runner["last"] for runner in parsed_runners if runner and runner["last"]]
        parsed_results = [*parsed_recent, *last_results]
        self._taken_at = taken_at
        self._runners = [runner for runner in parsed_runners if runner]
        for result in filter(None, parsed_results):
            key = result_key(result)
            if key not in self._recorded:
                self._unrecorded[key] = result
        while len(self._unrecorded) > MAX_PENDING_RESULTS:
            del self._unrecorded[next(iter(self._unrecorded))]
