import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard.alerts.engine import AlertEngine
from dashboard.app import create_app
from dashboard.heartbeats import PING_RETENTION_SECONDS, HeartbeatRegistry, RedactPingTokens
from dashboard.settings import AlertSettings, HeartbeatSpec, Settings
from dashboard.storage import Store

SPEC = HeartbeatSpec(name="backup", period_seconds=300, grace_seconds=60, severity="critical")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "d.db")


@pytest.fixture
def registry(store):
    return HeartbeatRegistry(store, [SPEC])


def state_at(registry, now):
    return registry.states(now)[0].state


def test_new_until_first_ping(registry):
    assert state_at(registry, 1000) == "new"
    assert registry.states(1000)[0].last_ping is None


def test_state_boundaries(registry):
    token = registry.token_for("backup")
    assert registry.record_ping(token, 1000)
    assert state_at(registry, 1300) == "up"
    assert state_at(registry, 1300.01) == "late"
    assert state_at(registry, 1360) == "late"
    assert state_at(registry, 1360.01) == "down"


def test_ping_after_down_returns_to_up(registry):
    token = registry.token_for("backup")
    registry.record_ping(token, 1000)
    assert state_at(registry, 2000) == "down"
    registry.record_ping(token, 2000)
    assert state_at(registry, 2001) == "up"


def test_token_created_once_and_unique(store):
    registry = HeartbeatRegistry(store, [SPEC, HeartbeatSpec(name="other", period_seconds=60, grace_seconds=0)])
    assert registry.token_for("backup") == registry.token_for("backup")
    assert registry.token_for("backup") != registry.token_for("other")
    assert HeartbeatRegistry(store, [SPEC]).token_for("backup") == registry.token_for("backup")


def test_unknown_token_rejected(registry):
    assert registry.record_ping("nope", 1000) is False
    assert state_at(registry, 1001) == "new"


def test_token_of_removed_heartbeat_rejected(store, registry):
    token = registry.token_for("backup")
    assert HeartbeatRegistry(store, []).record_ping(token, 1000) is False


def test_recent_intervals(registry):
    token = registry.token_for("backup")
    for ts in (1000, 1290, 1600):
        registry.record_ping(token, ts)
    assert registry.states(1601)[0].recent_intervals == [290, 310]


def test_signals_fire_only_when_down(registry):
    token = registry.token_for("backup")
    assert [s.firing for s in registry.signals(1000)] == [False]
    registry.record_ping(token, 1000)
    assert registry.signals(1360)[0].firing is False
    signal = registry.signals(1840)[0]
    assert (signal.key, signal.firing, signal.severity) == ("heartbeat:backup", True, "critical")
    assert signal.message == "backup has not checked in for 14 min (expected every 5 min)"


def test_ping_pruning_is_hourly_and_keeps_30_days(registry, store):
    token = registry.token_for("backup")
    now = 100 * 86400.0
    registry.record_ping(token, now - PING_RETENTION_SECONDS - 10)
    registry.record_ping(token, now - 5)
    assert store.pings_recent("backup", 10) == [now - 5]
    registry.record_ping(token, now + 100)
    registry.store.ping_insert("backup", now - PING_RETENTION_SECONDS - 10)
    registry.record_ping(token, now + 200)
    assert len(store.pings_recent("backup", 10)) == 4
    registry.record_ping(token, now + 3601)
    assert len(store.pings_recent("backup", 10)) == 4


@pytest.fixture
def client(tmp_path, store):
    settings = Settings(host="test", db_path=tmp_path / "d.db", heartbeats=[SPEC])
    with TestClient(create_app(settings, [], store)) as client:
        yield client


def test_ping_routes(client):
    token = client.get("/api/heartbeats/backup/url").json()["path"].removeprefix("/ping/")
    for method in ("get", "post"):
        response = getattr(client, method)(f"/ping/{token}")
        assert (response.status_code, response.text) == (200, "ok")
    assert client.head(f"/ping/{token}").status_code == 200
    assert client.get("/api/heartbeats").json()[0]["state"] == "up"


def test_unknown_token_404_generic(client):
    for method in ("get", "post", "head"):
        assert getattr(client, method)("/ping/unknown").status_code == 404
    assert "backup" not in client.get("/ping/unknown").text


def test_list_has_no_tokens(client):
    path = client.get("/api/heartbeats/backup/url").json()["path"]
    body = client.get("/api/heartbeats").text
    assert path.removeprefix("/ping/") not in body
    assert "token" not in body
    assert client.get("/api/heartbeats").json()[0]["name"] == "backup"


def test_url_unknown_name_404(client):
    assert client.get("/api/heartbeats/ghost/url").status_code == 404


def test_ping_logs_name_not_token(client, caplog):
    token = client.get("/api/heartbeats/backup/url").json()["path"].removeprefix("/ping/")
    with caplog.at_level(logging.DEBUG):
        client.get(f"/ping/{token}")
    messages = [record.getMessage() for record in caplog.records if record.name.startswith("dashboard")]
    assert messages == ["heartbeat backup checked in"]


def test_access_log_filter_redacts_path():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("1.2.3.4", "GET", "/ping/secret", "1.1", 200), None)
    RedactPingTokens().filter(record)
    assert "secret" not in record.getMessage()


@pytest.mark.parametrize("name", ["", "a b", "a/b", "x" * 65, "naïve"])
def test_bad_names_rejected(name):
    with pytest.raises(ValidationError):
        HeartbeatSpec(name=name, period_seconds=60, grace_seconds=0)


def test_duplicate_names_rejected(tmp_path):
    with pytest.raises(ValidationError):
        Settings(host="b", db_path=tmp_path / "d.db", heartbeats=[SPEC, SPEC])


def test_engine_fires_and_resolves_heartbeat_alert(tmp_path, store):
    sent = []

    class Channel:
        def send(self, title, message, priority, tags):
            sent.append(message)

    settings = Settings(host="b", db_path=tmp_path / "d.db", heartbeats=[SPEC],
                        alerts=AlertSettings(silent=True, rules=[]))
    engine = AlertEngine(store, Channel(), settings)
    registry = HeartbeatRegistry(store, [SPEC])
    token = registry.token_for("backup")
    registry.record_ping(token, 1000)
    engine.evaluate(1840, {}, registry.signals(1840))
    assert [state.key for state in store.alerts_active()] == ["heartbeat:backup"]
    registry.record_ping(token, 1900)
    engine.evaluate(1910, {}, registry.signals(1910))
    assert store.alerts_active() == []


def test_orphaned_heartbeat_alert_resolves_once(tmp_path, store):
    sent = []

    class Channel:
        def send(self, title, message, priority, tags):
            sent.append(message)

    with_spec = Settings(host="b", db_path=tmp_path / "d.db", heartbeats=[SPEC], alerts=AlertSettings(silent=True, rules=[]))
    registry = HeartbeatRegistry(store, [SPEC])
    registry.record_ping(registry.token_for("backup"), 1000)
    AlertEngine(store, Channel(), with_spec).evaluate(1840, {}, registry.signals(1840))
    assert len(store.alerts_active()) == 1
    without_spec = Settings(host="b", db_path=tmp_path / "d.db", alerts=AlertSettings(silent=True, rules=[]))
    engine = AlertEngine(store, Channel(), without_spec)
    events = engine.evaluate(1850, {}, [])
    assert [event.kind for event in events] == ["resolve"]
    assert store.alerts_active() == []
    assert engine.evaluate(1860, {}, []) == []


def test_ping_flood_stores_one_row(registry, store):
    token = registry.token_for("backup")
    assert all(registry.record_ping(token, 5000 + i / 1000) for i in range(100))
    assert len(store.pings_recent("backup", 200)) == 1
    registry.record_ping(token, 5001)
    assert len(store.pings_recent("backup", 200)) == 2


def test_prune_removes_pings_of_names_not_in_config(store):
    store.ping_insert("gone", 1e9)
    registry = HeartbeatRegistry(store, [SPEC])
    registry.record_ping(registry.token_for("backup"), 1e9)
    assert store.pings_recent("gone", 5) == []


def test_prune_failure_does_not_fail_ping(registry, store, monkeypatch, caplog):
    token = registry.token_for("backup")

    def broken(before, names):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(store, "pings_prune", broken)
    with caplog.at_level(logging.WARNING):
        assert registry.record_ping(token, 10000) is True
    assert "ping prune failed" in caplog.text
    assert registry._last_prune == 0.0


def test_warns_when_heartbeats_without_alerts(tmp_path, store, caplog):
    with caplog.at_level(logging.WARNING):
        create_app(Settings(host="b", db_path=tmp_path / "d.db", heartbeats=[SPEC]), [], store)
    assert "heartbeats are configured but alerts are not" in caplog.text
