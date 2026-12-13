import logging
from typing import Protocol

from dashboard.alerts.channels import ChannelError, NtfyChannel
from dashboard.alerts.rules import (
    DEFAULT_RULES,
    AlertEvent,
    AlertSignal,
    AlertState,
    Severity,
    ThresholdRule,
    evaluate_rule,
)
from dashboard.settings import Settings
from dashboard.storage import Store

PRIORITY = {"warning": 3, "critical": 5}
TAGS = {"warning": "warning", "critical": "rotating_light"}
RESOLVE_PRIORITY = 2
RESOLVE_TAGS = "white_check_mark"

logger = logging.getLogger(__name__)


class Channel(Protocol):
    def send(self, title: str, message: str, priority: int, tags: str) -> None: ...


def container_signals(snapshot: dict, expected_running: list[str]) -> list[AlertSignal]:
    if not snapshot["available"]:
        return []
    running = {row["name"] for row in snapshot["containers"] if row["state"] == "running"}
    return [
        AlertSignal(f"container:{name}:down", name not in running, "critical", f"Container {name} is not running")
        for name in expected_running
    ]


class AlertEngine:
    def __init__(self, store: Store, channel: Channel | None, settings: Settings):
        self.store = store
        self.channel = channel
        self.host = settings.host
        self.silent = settings.alerts.silent
        self.expected_running = settings.alerts.containers_expected_running
        self.expected_heartbeats = {spec.name for spec in settings.heartbeats}
        self.checks_configured = settings.checks_file is not None
        self.rules = DEFAULT_RULES if settings.alerts.rules is None else settings.alerts.rules
        self.series_names = sorted(
            {rule.series for rule in self.rules} | {rule.when_series for rule in self.rules if rule.when_series}
        )
        self._breach_streak: dict[str, int] = {}
        self._clear_streak: dict[str, int] = {}
        self._failing_keys: set[str] = set()

    def evaluate(self, now: float, latest: dict[str, float], external: list[AlertSignal]) -> list[AlertEvent]:
        active = {state.key: state for state in self.store.alerts_active()}
        events: list[AlertEvent] = []
        self._resolve_orphans(now, active, events)
        for rule in self.rules:
            try:
                breaching = evaluate_rule(rule, latest)
                message = rule.render(latest[rule.series]) if breaching else rule.message
                self._observe(rule.key, breaching, rule.severity, message, rule.sustained, now, active, events)
            except Exception:
                logger.exception("rule %s skipped this cycle", rule.key)
        for signal in external:
            self._observe(signal.key, signal.firing, signal.severity, signal.message, 1, now, active, events)
        self._send_pending()
        return events

    def _resolve_orphans(self, now: float, active: dict[str, AlertState], events: list[AlertEvent]) -> None:
        rule_keys = {rule.key for rule in self.rules}
        container_keys = {f"container:{name}:down" for name in self.expected_running}
        heartbeat_keys = {f"heartbeat:{name}" for name in self.expected_heartbeats}
        for key in list(active):
            rule_owned = ":" not in key and key not in rule_keys
            container_owned = key.startswith("container:") and key not in container_keys
            heartbeat_owned = key.startswith("heartbeat:") and key not in heartbeat_keys
            checks_owned = (key.startswith("check:") or key == "checks:stale") and not self.checks_configured
            if rule_owned or container_owned or heartbeat_owned or checks_owned:
                state = active.pop(key)
                state.resolved_at = now
                self.store.alert_update(state)
                events.append(AlertEvent("resolve", state))

    def _observe(
        self,
        key: str,
        breaching: bool | None,
        severity: Severity,
        message: str,
        sustained: int,
        now: float,
        active: dict[str, AlertState],
        events: list[AlertEvent],
    ) -> None:
        if breaching is None:
            return
        if breaching:
            self._clear_streak[key] = 0
            self._breach_streak[key] = self._breach_streak.get(key, 0) + 1
            if key not in active and self._breach_streak[key] >= sustained:
                state = AlertState(key, severity, message, now)
                self.store.alert_insert(state)
                active[key] = state
                events.append(AlertEvent("fire", state))
            return
        self._breach_streak[key] = 0
        if key not in active:
            return
        self._clear_streak[key] = self._clear_streak.get(key, 0) + 1
        if self._clear_streak[key] >= sustained:
            state = active.pop(key)
            state.resolved_at = now
            self.store.alert_update(state)
            events.append(AlertEvent("resolve", state))

    def _send_pending(self) -> None:
        for state in self.store.alerts_pending():
            try:
                if not state.sent_fire:
                    self._deliver(f"{self.host}: {state.severity}", state.message, PRIORITY[state.severity], TAGS[state.severity])
                    state.sent_fire = True
                    state.fired_silent = self.silent
                    self.store.alert_update(state)
                if state.resolved_at is not None and not state.sent_resolve and state.fired_silent:
                    logger.info("alert %s fired in silent mode, resolve not sent", state.key)
                    state.sent_resolve = True
                    self.store.alert_update(state)
                if state.resolved_at is not None and not state.sent_resolve:
                    self._deliver(f"{self.host}: resolved", f"Resolved: {state.message}", RESOLVE_PRIORITY, RESOLVE_TAGS)
                    state.sent_resolve = True
                    self.store.alert_update(state)
            except ChannelError as error:
                if state.key not in self._failing_keys:
                    logger.warning("alert %s not delivered, will retry: %s", state.key, error)
                    self._failing_keys.add(state.key)
                return
            self._failing_keys.discard(state.key)

    def _deliver(self, title: str, message: str, priority: int, tags: str) -> None:
        if self.silent:
            logger.info("silent mode, would send %r: %s", title, message)
            return
        self.channel.send(title, message, priority, tags)


def build_engine(settings: Settings, store: Store) -> AlertEngine | None:
    alerts = settings.alerts
    if alerts is None:
        return None
    channel = None if alerts.silent else NtfyChannel(alerts.ntfy_url, alerts.ntfy_topic_file, alerts.ntfy_token_file)
    return AlertEngine(store, channel, settings)
