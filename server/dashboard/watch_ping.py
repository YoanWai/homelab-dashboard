import logging
import urllib.request
from pathlib import Path

from dashboard.alerts.channels import TLS_CONTEXT

PING_TIMEOUT_SECONDS = 10

logger = logging.getLogger(__name__)


class WatchPinger:
    def __init__(self, url_file: Path):
        self._url_file = url_file
        self._last_ok: float | None = None
        self._last_error: str | None = None

    @staticmethod
    def unconfigured_status() -> dict:
        return {"configured": False, "last_ok": None, "last_error": None}

    def ping(self, now: float) -> None:
        try:
            url = self._url_file.read_text().strip()
            # Cloudflare refuses the default Python-urllib agent (error 1010)
            request = urllib.request.Request(url, method="POST", headers={"User-Agent": "homelab-dashboard"})
            with urllib.request.urlopen(request, timeout=PING_TIMEOUT_SECONDS, context=TLS_CONTEXT):
                pass
        except Exception as error:
            self._record_failure(type(error).__name__)
            return
        if self._last_error is not None:
            logger.info("watch ping recovered")
        self._last_ok = now
        self._last_error = None

    def _record_failure(self, error_type: str) -> None:
        if self._last_error is None:
            logger.warning("watch ping failed: %s", error_type)
        self._last_error = error_type

    def status(self) -> dict:
        return {"configured": True, "last_ok": self._last_ok, "last_error": self._last_error}
