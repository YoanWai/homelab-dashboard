import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from dashboard.alerts.engine import AlertEngine, container_signals
from dashboard.heartbeats import HeartbeatRegistry
from dashboard.live import Hub
from dashboard.plugins.base import Plugin
from dashboard.plugins.checks_file import ChecksFilePlugin
from dashboard.storage import Store
from dashboard.watch_ping import WatchPinger

DOWNSAMPLE_SECONDS = 600
ALERT_EVALUATION_SECONDS = 30

logger = logging.getLogger(__name__)


async def _every(
    seconds: float, stop: asyncio.Event, action: Callable[[], Awaitable[None]]
) -> None:
    while not stop.is_set():
        await action()
        try:
            await asyncio.wait_for(stop.wait(), seconds)
        except TimeoutError:
            pass


async def _guarded(name: str, action: Callable[[], Awaitable[None]]) -> None:
    try:
        await action()
    except Exception:
        logger.exception("%s failed", name)


async def run_scheduler(
    plugins: list[Plugin],
    store: Store,
    hub: Hub,
    flush_seconds: int,
    stop: asyncio.Event,
    engine: AlertEngine | None = None,
    heartbeats: HeartbeatRegistry | None = None,
    checks: ChecksFilePlugin | None = None,
    watch: WatchPinger | None = None,
    watch_seconds: int = 60,
) -> None:
    def collector(plugin: Plugin) -> Callable[[], Awaitable[None]]:
        async def collect_once() -> None:
            points = await asyncio.to_thread(plugin.collect, time.time())
            await asyncio.to_thread(store.add, points)
            if hub.subscriber_count > 0:
                hub.publish(points)

        return lambda: _guarded(f"plugin {plugin.name}", collect_once)

    async def flush() -> None:
        await asyncio.to_thread(store.flush)

    async def downsample() -> None:
        now = time.time()
        await asyncio.to_thread(store.downsample, now)
        await asyncio.to_thread(store.alerts_prune, now)
        await asyncio.to_thread(store.container_events_prune, now)

    def evaluate_alerts(now: float) -> None:
        external = []
        containers = next((plugin for plugin in plugins if plugin.name == "containers"), None)
        if engine.expected_running and containers is not None:
            external = container_signals(getattr(containers, "snapshot")(), engine.expected_running)
        if heartbeats is not None:
            external = [*external, *heartbeats.signals(now)]
        if checks is not None:
            external = [*external, *checks.signals(now)]
        engine.evaluate(now, store.latest(engine.series_names, now), external)

    async def alerts() -> None:
        await asyncio.to_thread(evaluate_alerts, time.time())

    async def watch_ping() -> None:
        await asyncio.to_thread(watch.ping, time.time())

    loops = [_every(plugin.every_seconds, stop, collector(plugin)) for plugin in plugins]
    loops.append(_every(flush_seconds, stop, lambda: _guarded("flush", flush)))
    loops.append(_every(DOWNSAMPLE_SECONDS, stop, lambda: _guarded("downsample", downsample)))
    if engine is not None:
        loops.append(_every(ALERT_EVALUATION_SECONDS, stop, lambda: _guarded("alerts", alerts)))
    if watch is not None:
        loops.append(_every(watch_seconds, stop, lambda: _guarded("watch ping", watch_ping)))
    await asyncio.gather(*loops)
    await asyncio.to_thread(store.flush)
