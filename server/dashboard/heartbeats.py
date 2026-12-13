import logging
import secrets
import threading
from dataclasses import dataclass
from typing import Literal

from dashboard.alerts.rules import AlertSignal
from dashboard.settings import HeartbeatSpec
from dashboard.storage import Store

PING_RETENTION_SECONDS = 30 * 86400
PRUNE_EVERY_SECONDS = 3600
RECENT_INTERVAL_PINGS = 21
MIN_PING_GAP_SECONDS = 1

HeartbeatState = Literal["new", "up", "late", "down"]

logger = logging.getLogger(__name__)


@dataclass
class HeartbeatStatus:
    name: str
    state: HeartbeatState
    last_ping: float | None
    period_seconds: int
    grace_seconds: int
    recent_intervals: list[float]


def format_duration(seconds: float) -> str:
    return f"{int(seconds)} s" if seconds < 120 else f"{int(seconds // 60)} min"


class HeartbeatRegistry:
    def __init__(self, store: Store, specs: list[HeartbeatSpec]):
        self.store = store
        self.specs = {spec.name: spec for spec in specs}
        self._last_prune = 0.0
        self._prune_lock = threading.Lock()

    def token_for(self, name: str) -> str:
        return self.store.heartbeat_token(name, secrets.token_urlsafe(24))

    def record_ping(self, token: str, now: float) -> bool:
        name = self.store.heartbeat_name_for_token(token)
        if name is None or name not in self.specs:
            return False
        latest = self.store.pings_recent(name, 1)
        if not latest or now - latest[0] >= MIN_PING_GAP_SECONDS:
            self.store.ping_insert(name, now)
            logger.debug("heartbeat %s checked in", name)
        self._prune(now)
        return True

    def _prune(self, now: float) -> None:
        if not self._prune_lock.acquire(blocking=False):
            return
        try:
            if now - self._last_prune < PRUNE_EVERY_SECONDS:
                return
            self.store.pings_prune(now - PING_RETENTION_SECONDS, list(self.specs))
            self._last_prune = now
        except Exception:
            logger.warning("ping prune failed, retrying on a later ping", exc_info=True)
        finally:
            self._prune_lock.release()

    def states(self, now: float) -> list[HeartbeatStatus]:
        return [self._status(spec, now) for spec in self.specs.values()]

    def _status(self, spec: HeartbeatSpec, now: float) -> HeartbeatStatus:
        pings = self.store.pings_recent(spec.name, RECENT_INTERVAL_PINGS)
        last_ping = pings[-1] if pings else None
        if last_ping is None:
            state: HeartbeatState = "new"
        elif now - last_ping <= spec.period_seconds:
            state = "up"
        elif now - last_ping <= spec.period_seconds + spec.grace_seconds:
            state = "late"
        else:
            state = "down"
        intervals = [later - earlier for earlier, later in zip(pings, pings[1:])]
        return HeartbeatStatus(spec.name, state, last_ping, spec.period_seconds, spec.grace_seconds, intervals)

    def signals(self, now: float) -> list[AlertSignal]:
        signals = []
        for status in self.states(now):
            message = (
                f"{status.name} has not checked in for {format_duration(now - status.last_ping)} "
                f"(expected every {format_duration(status.period_seconds)})"
                if status.last_ping is not None
                else f"{status.name} has not checked in"
            )
            signals.append(
                AlertSignal(f"heartbeat:{status.name}", status.state == "down", self.specs[status.name].severity, message)
            )
        return signals


class RedactPingTokens(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                "/ping/<redacted>" if isinstance(arg, str) and arg.startswith("/ping/") else arg
                for arg in record.args
            )
        return True
