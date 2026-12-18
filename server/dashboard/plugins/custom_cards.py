import json
import logging
import os
import threading
from pathlib import Path

from dashboard.plugins.safe_file import FileContentError, clean_text, read_regular_file, require_timestamp

MAX_FILES = 20
MAX_FILE_BYTES = 256 * 1024
MAX_ITEMS = 200
READ_INTERVAL_SECONDS = 15
DEFAULT_MAX_AGE_SECONDS = 600
MAX_AGE_CAP_SECONDS = 86400
STATUSES = ("ok", "warning", "critical", "unknown", "off")
TITLE_CHARS = 60
NAME_CHARS = 64
DETAIL_CHARS = 120
DESCRIPTION_CHARS = 160

logger = logging.getLogger(__name__)


class CardParser:
    def __init__(self) -> None:
        self._warned_items: dict[str, set[int]] = {}

    def forget(self, name: str) -> None:
        self._warned_items.pop(name, None)

    def parse(self, name: str, raw: bytes, now: float) -> dict:
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise FileContentError("InvalidDocument")
        version = document.get("version")
        if type(version) is not int or version != 1:
            raise FileContentError("UnsupportedVersion")
        generated_at = require_timestamp(document.get("generated_at"), now)
        title = document.get("title")
        items = document.get("items")
        if not isinstance(title, str) or not isinstance(items, list) or not (title := clean_text(title, TITLE_CHARS)):
            raise FileContentError("InvalidDocument")
        return {
            "file": name,
            "title": title,
            "generated_at": generated_at,
            "max_age_seconds": self._max_age(document),
            "items": self._valid_items(name, items[:MAX_ITEMS]),
        }

    @staticmethod
    def _max_age(document: dict) -> int:
        if "max_age_seconds" not in document:
            return DEFAULT_MAX_AGE_SECONDS
        max_age = document["max_age_seconds"]
        if type(max_age) is not int or max_age <= 0:
            raise FileContentError("InvalidDocument")
        return min(max_age, MAX_AGE_CAP_SECONDS)

    def _valid_items(self, name: str, items: list) -> list[dict]:
        valid = []
        invalid_indexes = set()
        for index, item in enumerate(items):
            parsed = self._parse_item(item)
            if parsed is not None:
                valid.append(parsed)
            else:
                invalid_indexes.add(index)
        for index in sorted(invalid_indexes - self._warned_items.get(name, set())):
            logger.warning("custom card %s: skipping invalid item %d", name, index)
        self._warned_items[name] = invalid_indexes
        return valid

    @staticmethod
    def _parse_item(item) -> dict | None:
        if not isinstance(item, dict):
            return None
        label, status = item.get("name"), item.get("status")
        detail, description = item.get("detail", ""), item.get("description", "")
        if not all(isinstance(value, str) for value in (label, detail, description)) or status not in STATUSES:
            return None
        label = clean_text(label, NAME_CHARS)
        if not label:
            return None
        return {
            "name": label,
            "status": status,
            "detail": clean_text(detail, DETAIL_CHARS),
            "description": clean_text(description, DESCRIPTION_CHARS),
        }


class CustomCardsPlugin:
    def __init__(self, directory: Path):
        self.directory = directory
        self._last_read = float("-inf")
        self._cards: dict[str, dict] = {}
        self._errors: dict[str, str] = {}
        self._logged_errors: dict[str, str] = {}
        self._parser = CardParser()
        self._lock = threading.Lock()

    def status(self, now: float) -> dict:
        with self._lock:
            self._refresh(now)
            cards = [
                {**card, "stale": now - card["generated_at"] > card["max_age_seconds"]}
                for _, card in sorted(self._cards.items())
            ]
            errors = [{"file": name, "error": error} for name, error in sorted(self._errors.items())]
        return {"configured": True, "cards": cards, "errors": errors}

    def _refresh(self, now: float) -> None:
        if now - self._last_read < READ_INTERVAL_SECONDS:
            return
        self._last_read = now
        try:
            names = sorted(
                entry.name for entry in os.scandir(self.directory) if entry.name.endswith(".json") and not entry.name.startswith(".")
            )
        except OSError as error:
            self._set_errors({".": type(error).__name__})
            return
        errors = {name: "TooManyFiles" for name in names[MAX_FILES:]}
        names = names[:MAX_FILES]
        for gone in set(self._cards) - set(names):
            del self._cards[gone]
            self._parser.forget(gone)
        for name in names:
            try:
                self._cards[name] = self._parser.parse(name, read_regular_file(self.directory / name, MAX_FILE_BYTES), now)
            except FileContentError as error:
                errors[name] = str(error)
            except (OSError, ValueError, OverflowError, RecursionError) as error:
                errors[name] = type(error).__name__
        self._set_errors(errors)

    def _set_errors(self, errors: dict[str, str]) -> None:
        self._errors = errors
        for name, error in errors.items():
            if self._logged_errors.get(name) != error:
                logger.warning("custom card %s unreadable: %s", name, error)
        self._logged_errors = errors.copy()
