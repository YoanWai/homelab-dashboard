import asyncio
import logging

from dashboard.live import Hub
from dashboard.plugins.base import CardSpec
from dashboard.points import Point
from dashboard.scheduler import run_scheduler
from dashboard.storage import Store

CARD = CardSpec(plugin="t", type="timeseries", title="t", series=["x"])


class BrokenPlugin:
    name = "broken"
    every_seconds = 1
    card = CARD

    def collect(self, now: float) -> list[Point]:
        raise RuntimeError("boom")


class CountingPlugin:
    name = "counting"
    every_seconds = 1
    card = CARD
    calls = 0

    def collect(self, now: float) -> list[Point]:
        CountingPlugin.calls += 1
        return [Point("x", now, 1.0)]


async def test_publish_reaches_subscriber():
    hub = Hub()
    queue = hub.subscribe()
    hub.publish([Point("x", 1.0, 2.0)])
    assert await asyncio.wait_for(queue.get(), 1) == [Point("x", 1.0, 2.0)]


async def test_full_queue_drops_oldest():
    hub = Hub()
    queue = hub.subscribe()
    for i in range(101):
        hub.publish([Point("x", float(i), 0.0)])
    assert (await queue.get())[0].ts == 1.0


async def test_unsubscribe_updates_count():
    hub = Hub()
    queue = hub.subscribe()
    assert hub.subscriber_count == 1
    hub.unsubscribe(queue)
    assert hub.subscriber_count == 0


async def test_failing_plugin_does_not_stop_others(tmp_path, caplog):
    CountingPlugin.calls = 0
    store = Store(tmp_path / "d.db")
    stop = asyncio.Event()
    task = asyncio.create_task(
        run_scheduler([BrokenPlugin(), CountingPlugin()], store, Hub(), 1, stop)
    )
    await asyncio.sleep(2.5)
    stop.set()
    await task
    assert CountingPlugin.calls >= 2
    assert "broken" in caplog.text


async def test_publishes_only_with_subscribers_and_flushes_on_stop(tmp_path):
    CountingPlugin.calls = 0
    store = Store(tmp_path / "d.db")
    hub = Hub()
    queue = hub.subscribe()
    stop = asyncio.Event()
    task = asyncio.create_task(run_scheduler([CountingPlugin()], store, hub, 60, stop))
    batch = await asyncio.wait_for(queue.get(), 2)
    stop.set()
    await asyncio.wait_for(task, 2)
    assert batch[0].series == "x"
    _, rows = store.query("x", batch[0].ts - 60, batch[0].ts + 1)
    assert rows != []
