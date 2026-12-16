import math
import os
import re
import stat

MAX_FUTURE_SECONDS = 300
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
WHITESPACE = re.compile(r"\s+")


class FileContentError(Exception):
    pass


def clean_text(text: str, limit: int) -> str:
    cleaned = WHITESPACE.sub(" ", CONTROL_CHARACTERS.sub(" ", text)).strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."


def read_regular_file(path, max_bytes: int) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FileContentError("NotRegularFile")
        handle = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise FileContentError("FileTooLarge")
    return raw


def require_timestamp(value, now: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FileContentError("InvalidDocument")
    if not math.isfinite(value) or value - now > MAX_FUTURE_SECONDS:
        raise FileContentError("InvalidDocument")
    return value
