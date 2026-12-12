import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from dashboard.app import create_app, event_stream
from dashboard.live import Hub
from dashboard.plugins.base import CardSpec
from dashboard.points import Point
from dashboard.settings import Settings
from dashboard.storage import Store


class FakeServerPlugin:
    name = "server"
    every_seconds = 3600
    card = CardSpec(plugin="server", type="timeseries", title="Load", series=["server.load.1m"])

    def collect(self, now: float) -> list[Point]:
        return []


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "d.db")
    yield store


@pytest.fixture
def hub():
    return Hub()


@pytest.fixture
def client(tmp_path, store, hub):
    settings = Settings(host="test-host", db_path=tmp_path / "d.db")
    app = create_app(settings, [FakeServerPlugin()], store, hub)
    with TestClient(app) as client:
        yield client


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok", "host": "test-host"}


def test_cards_lists_server_card(client):
    assert client.get("/api/cards").json()[0]["plugin"] == "server"


def test_series_includes_unflushed_points(client, store):
    store.add([Point("server.load.1m", 60.0, 0.5)])
    body = client.get(
        "/api/series", params={"name": "server.load.1m", "start": 0, "end": 120}
    ).json()
    assert body == {"series": "server.load.1m", "resolution": 60, "points": [[60.0, 0.5]]}


def test_series_buffered_wins_over_flushed(client, store):
    store.add([Point("x", 60.0, 1.0)])
    store.flush()
    store.add([Point("x", 70.0, 3.0)])
    body = client.get("/api/series", params={"name": "x", "start": 0, "end": 120}).json()
    assert body["points"] == [[60.0, 2.0]]


def test_series_rejects_inverted_range(client):
    assert client.get("/api/series", params={"name": "x", "start": 10, "end": 5}).status_code == 422


def test_series_long_span_skips_minute_buffer(client, store):
    store.add([Point("x", 60.0, 1.0)])
    body = client.get("/api/series", params={"name": "x", "start": 0, "end": 90000}).json()
    assert body["resolution"] == 600
    assert body["points"] == []


def test_stream_sends_points(client, hub):
    lines = []

    def publish_when_subscribed():
        deadline = time.monotonic() + 5
        while hub.subscriber_count == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        client.portal.call(hub.publish, [Point("x", 1.0, 2.0)])

    def read_stream():
        with client.stream("GET", "/api/stream") as response:
            assert response.headers["x-accel-buffering"] == "no"
            assert response.headers["content-type"].startswith("text/event-stream")
            for line in response.iter_lines():
                lines.append(line)
                if line.startswith("data:"):
                    break

    publisher = threading.Thread(target=publish_when_subscribed, daemon=True)
    reader = threading.Thread(target=read_stream, daemon=True)
    publisher.start()
    reader.start()
    reader.join(timeout=10)
    assert not reader.is_alive(), "stream produced no data line"
    assert "event: points" in lines
    assert json.loads(lines[-1].removeprefix("data: ")) == [["x", 1.0, 2.0]]


async def test_event_stream_keepalive_and_unsubscribe(hub):
    stream = event_stream(hub, keepalive_seconds=0.01)
    assert await anext(stream) == ": keepalive\n\n"
    assert hub.subscriber_count == 1
    await stream.aclose()
    assert hub.subscriber_count == 0
