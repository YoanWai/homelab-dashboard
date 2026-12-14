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


class FakeContainersPlugin:
    name = "containers"
    every_seconds = 3600
    card = CardSpec(plugin="containers", type="containers", title="Containers", series=[])

    def collect(self, now: float) -> list[Point]:
        return []

    def snapshot(self) -> dict:
        return {"available": True, "error": None, "containers": [{"name": "my-app.v2"}]}


@pytest.fixture
def containers_client(tmp_path, store, hub):
    settings = Settings(host="test-host", db_path=tmp_path / "d.db")
    app = create_app(settings, [FakeServerPlugin(), FakeContainersPlugin()], store, hub)
    with TestClient(app) as client:
        yield client


def test_containers_snapshot(containers_client):
    body = containers_client.get("/api/containers").json()
    assert body["containers"] == [{"name": "my-app.v2"}]


def test_containers_card_listed_with_empty_series(containers_client):
    card = next(c for c in containers_client.get("/api/cards").json() if c["plugin"] == "containers")
    assert card["type"] == "containers"
    assert card["series"] == []


def test_containers_disabled_returns_404(client):
    response = client.get("/api/containers")
    assert response.status_code == 404
    assert response.json() == {"detail": "containers plugin disabled"}


def test_series_batch_round_trips_dotted_dashed_names(client, store):
    name = "container:my-app.v2:cpu.percent"
    other = "container:db-1:memory.bytes"
    store.add([Point(name, 60.0, 1.5), Point(other, 60.0, 9.0)])
    body = client.get(
        "/api/series/batch", params={"names": [name, other], "start": 0, "end": 120}
    ).json()
    assert body == {"resolution": 60, "series": {name: [[60.0, 1.5]], other: [[60.0, 9.0]]}}


def test_series_batch_long_span_skips_minute_buffer(client, store):
    store.add([Point("x", 60.0, 1.0)])
    body = client.get("/api/series/batch", params={"names": ["x"], "start": 0, "end": 90000}).json()
    assert body == {"resolution": 600, "series": {"x": []}}


def test_series_batch_rejects_inverted_range(client):
    params = {"names": ["x"], "start": 10, "end": 5}
    assert client.get("/api/series/batch", params=params).status_code == 422


def test_series_batch_caps_names_at_200(client):
    params = {"names": [f"n{i}" for i in range(201)], "start": 0, "end": 120}
    assert client.get("/api/series/batch", params=params).status_code == 422
    params["names"] = params["names"][:200]
    assert client.get("/api/series/batch", params=params).status_code == 200


def test_container_events_endpoint_defaults_to_last_day_newest_first(tmp_path, store, hub):
    now = time.time()
    store.container_events_add(
        [
            {"ts": now - 2 * 86400, "container_id": "a", "name": "old", "event": "started", "exit_code": None},
            {"ts": now - 3600, "container_id": "b", "name": "web", "event": "stopped", "exit_code": 1},
            {"ts": now - 60, "container_id": "b", "name": "web", "event": "started", "exit_code": None},
        ],
        now,
    )
    settings = Settings(host="test-host", db_path=tmp_path / "d.db")
    with TestClient(create_app(settings, [FakeServerPlugin(), FakeContainersPlugin()], store, hub)) as client:
        events = client.get("/api/containers/events").json()["events"]
        assert [(e["name"], e["event"], e["exit_code"]) for e in events] == [("web", "started", None), ("web", "stopped", 1)]
        everything = client.get("/api/containers/events", params={"since": 0}).json()["events"]
        assert len(everything) == 3
        assert client.get("/api/containers/events", params={"since": "x"}).status_code == 422


def test_container_events_disabled_returns_404(client):
    assert client.get("/api/containers/events").status_code == 404
