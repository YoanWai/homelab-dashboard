import asyncio
import logging
from pathlib import Path

import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from dashboard.alerts.channels import ChannelError
from dashboard.alerts.engine import AlertEngine, container_signals
from dashboard.alerts.rules import AlertSignal, ThresholdRule
from dashboard.app import create_app
from dashboard.live import Hub
from dashboard.points import Point
from dashboard.scheduler import run_scheduler
from dashboard.settings import AlertSettings, Settings
from dashboard.storage import Store


class FakeChannel:
    def __init__(self):
        self.sent = []
        self.failing = False

    def send(self, title, message, priority, tags):
        if self.failing:
            raise ChannelError("ntfy unreachable")
        self.sent.append((title, message, priority, tags))


DISK = ThresholdRule(
    key="disk_high", series="disk", op=">", value=85, sustained=2, severity="warning", message="Disk {value}%"
)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "d.db")


def make_engine(store, channel, silent=False, rules=(DISK,), expected=(), checks_file=Path("checks.json")):
    alerts = AlertSettings(silent=silent, ntfy_topic_file=Path("topic"), rules=list(rules), containers_expected_running=list(expected))
    settings = Settings(
        host="box", db_path=Path("unused.db"), plugins=["server", "containers"], alerts=alerts, checks_file=checks_file
    )
    return AlertEngine(store, None if silent else channel, settings)


def test_sustained_then_fire_once_then_resolve_once(store):
    channel = FakeChannel()
    engine = make_engine(store, channel)
    engine.evaluate(0, {"disk": 90}, [])
    assert channel.sent == []
    engine.evaluate(30, {"disk": 91}, [])
    engine.evaluate(60, {"disk": 92}, [])
    assert channel.sent == [("box: warning", "Disk 91.0%", 3, "warning")]
    engine.evaluate(90, {"disk": 10}, [])
    assert len(channel.sent) == 1
    engine.evaluate(120, {"disk": 10}, [])
    assert channel.sent[1] == ("box: resolved", "Resolved: Disk 91.0%", 2, "white_check_mark")
    engine.evaluate(150, {"disk": 10}, [])
    assert len(channel.sent) == 2


def test_flapping_around_threshold_sends_nothing(store):
    channel = FakeChannel()
    engine = make_engine(store, channel)
    for cycle in range(20):
        engine.evaluate(cycle * 30, {"disk": 90 if cycle % 2 == 0 else 80}, [])
    assert channel.sent == []


def test_flapping_while_firing_does_not_resolve(store):
    channel = FakeChannel()
    engine = make_engine(store, channel)
    engine.evaluate(0, {"disk": 90}, [])
    engine.evaluate(30, {"disk": 90}, [])
    for cycle in range(2, 20):
        engine.evaluate(cycle * 30, {"disk": 80 if cycle % 2 == 0 else 90}, [])
    assert len(channel.sent) == 1


def test_missing_value_holds_state(store):
    channel = FakeChannel()
    engine = make_engine(store, channel)
    engine.evaluate(0, {"disk": 90}, [])
    engine.evaluate(30, {"disk": 90}, [])
    for cycle in range(2, 8):
        engine.evaluate(cycle * 30, {}, [])
    assert len(channel.sent) == 1
    assert len(store.alerts_active()) == 1


def test_restart_mid_alert_no_second_fire_and_resolve_sends_once(store):
    first_channel = FakeChannel()
    engine = make_engine(store, first_channel)
    engine.evaluate(0, {"disk": 90}, [])
    engine.evaluate(30, {"disk": 90}, [])
    assert len(first_channel.sent) == 1

    second_channel = FakeChannel()
    restarted = make_engine(store, second_channel)
    restarted.evaluate(60, {"disk": 90}, [])
    restarted.evaluate(90, {"disk": 90}, [])
    assert second_channel.sent == []
    restarted.evaluate(120, {"disk": 10}, [])
    restarted.evaluate(150, {"disk": 10}, [])
    restarted.evaluate(180, {"disk": 10}, [])
    assert [title for title, *_ in second_channel.sent] == ["box: resolved"]


def test_channel_down_keeps_pending_and_retries(store, caplog):
    channel = FakeChannel()
    channel.failing = True
    engine = make_engine(store, channel)
    with caplog.at_level(logging.WARNING):
        engine.evaluate(0, {"disk": 90}, [])
        engine.evaluate(30, {"disk": 90}, [])
        engine.evaluate(60, {"disk": 90}, [])
        engine.evaluate(90, {"disk": 90}, [])
    assert channel.sent == []
    assert [state.sent_fire for state in store.alerts_active()] == [False]
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    channel.failing = False
    engine.evaluate(120, {"disk": 90}, [])
    assert len(channel.sent) == 1
    engine.evaluate(150, {"disk": 90}, [])
    assert len(channel.sent) == 1


def test_pending_fire_survives_restart(store):
    channel = FakeChannel()
    channel.failing = True
    engine = make_engine(store, channel)
    engine.evaluate(0, {"disk": 90}, [])
    engine.evaluate(30, {"disk": 90}, [])
    channel.failing = False
    make_engine(store, channel).evaluate(60, {}, [])
    assert len(channel.sent) == 1


def test_resolve_pending_until_channel_returns(store):
    channel = FakeChannel()
    engine = make_engine(store, channel)
    engine.evaluate(0, {"disk": 90}, [])
    engine.evaluate(30, {"disk": 90}, [])
    channel.failing = True
    engine.evaluate(60, {"disk": 10}, [])
    engine.evaluate(90, {"disk": 10}, [])
    assert len(channel.sent) == 1
    channel.failing = False
    engine.evaluate(120, {"disk": 10}, [])
    assert [title for title, *_ in channel.sent] == ["box: warning", "box: resolved"]


def test_silent_never_sends_and_logs(store, caplog):
    channel = FakeChannel()
    engine = make_engine(store, channel, silent=True)
    with caplog.at_level(logging.INFO):
        engine.evaluate(0, {"disk": 90}, [])
        engine.evaluate(30, {"disk": 90}, [])
    assert channel.sent == []
    assert any("would send" in record.message for record in caplog.records)
    assert len(store.alerts_active()) == 1


def test_external_signals_fire_and_resolve_immediately(store):
    channel = FakeChannel()
    engine = make_engine(store, channel, rules=())
    engine.evaluate(0, {}, [AlertSignal("heartbeat:x", True, "critical", "x is down")])
    assert channel.sent == [("box: critical", "x is down", 5, "rotating_light")]
    engine.evaluate(30, {}, [AlertSignal("heartbeat:x", False, "critical", "x is down")])
    assert channel.sent[1][0] == "box: resolved"


def test_alert_without_current_observation_keeps_state(store):
    channel = FakeChannel()
    engine = make_engine(store, channel, rules=())
    engine.evaluate(0, {}, [AlertSignal("check:y", True, "warning", "y failed")])
    engine.evaluate(30, {}, [])
    assert len(store.alerts_active()) == 1
    assert len(channel.sent) == 1


def test_guard_blocks_rule(store):
    guarded = ThresholdRule(
        key="g", series="s", op="<", value=15, severity="warning", message="Low {value}",
        when_series="d", when_op=">", when_value=0,
    )
    channel = FakeChannel()
    engine = make_engine(store, channel, rules=(guarded,))
    engine.evaluate(0, {"s": 5, "d": 0}, [])
    assert channel.sent == []
    engine.evaluate(30, {"s": 5, "d": 1}, [])
    assert len(channel.sent) == 1


def test_container_signals():
    snapshot = {"available": True, "containers": [
        {"name": "web", "state": "running"}, {"name": "db", "state": "exited"},
    ]}
    signals = {s.key: s.firing for s in container_signals(snapshot, ["web", "db", "gone"])}
    assert signals == {"container:web:down": False, "container:db:down": True, "container:gone:down": True}


def test_container_signals_unavailable_docker_yields_nothing():
    assert container_signals({"available": False, "containers": []}, ["web"]) == []


def test_recent_lists_resolved_newest_first(store):
    channel = FakeChannel()
    engine = make_engine(store, channel, rules=())
    for index, name in enumerate(("a", "b")):
        engine.evaluate(index * 100, {}, [AlertSignal(name, True, "warning", name)])
        engine.evaluate(index * 100 + 30, {}, [AlertSignal(name, False, "warning", name)])
    assert [state.key for state in store.alerts_recent(50)] == ["b", "a"]


def test_alerts_endpoint(tmp_path):
    store = Store(tmp_path / "d.db")
    settings = Settings(host="box", db_path=tmp_path / "d.db", alerts=AlertSettings(rules=[DISK]))
    app = create_app(settings, [], store)
    with TestClient(app) as client:
        assert client.get("/api/alerts").json() == {
            "silent": True,
            "active": [],
            "recent": [],
            "watch": {"configured": False, "last_ok": None, "last_error": None},
        }
        engine = app.state.alert_engine
        engine.evaluate(0, {"disk": 90}, [])
        engine.evaluate(30, {"disk": 90}, [])
        body = client.get("/api/alerts").json()
        assert body["active"][0]["key"] == "disk_high"
        assert "sent_fire" not in body["active"][0]


def test_alerts_endpoint_disabled(tmp_path):
    app = create_app(Settings(host="box", db_path=tmp_path / "d.db"), [])
    with TestClient(app) as client:
        assert client.get("/api/alerts").status_code == 404


def test_latest_ignores_stale(store):
    store.add([Point("a", 100.0, 1.0), Point("a", 110.0, 2.0), Point("b", 10.0, 5.0)])
    assert store.latest(["a", "b", "c"], now=150.0) == {"a": 2.0}


def test_not_silent_requires_topic_file():
    with pytest.raises(ValueError):
        AlertSettings(silent=False)


def test_missing_topic_file_fails_startup(tmp_path):
    alerts = AlertSettings(silent=False, ntfy_topic_file=tmp_path / "absent")
    settings = Settings(host="box", db_path=tmp_path / "d.db", alerts=alerts)
    with pytest.raises(FileNotFoundError):
        create_app(settings, [], Store(tmp_path / "d.db"))


def test_scheduler_evaluates_alerts_with_container_signals(tmp_path):
    class FakeContainers:
        name = "containers"
        every_seconds = 3600

        def collect(self, now):
            return []

        def snapshot(self):
            return {"available": True, "containers": []}

    store = Store(tmp_path / "d.db")
    channel = FakeChannel()
    alerts = AlertSettings(ntfy_topic_file=Path("t"), silent=False, rules=[], containers_expected_running=["web"])
    settings = Settings(host="box", db_path=tmp_path / "d.db", plugins=["server", "containers"], alerts=alerts)
    engine = AlertEngine(store, channel, settings)

    async def run():
        stop = asyncio.Event()
        task = asyncio.create_task(run_scheduler([FakeContainers()], store, Hub(), 60, stop, engine))
        await asyncio.sleep(0.3)
        stop.set()
        await task

    asyncio.run(run())
    assert channel.sent == [("box: critical", "Container web is not running", 5, "rotating_light")]


def test_containers_rule_requires_containers_plugin(tmp_path):
    with pytest.raises(ValueError):
        Settings(host="b", db_path=tmp_path / "d.db", alerts=AlertSettings(containers_expected_running=["web"]))


def test_bad_ntfy_url_rejected_by_settings():
    with pytest.raises(ValidationError):
        AlertSettings(ntfy_url="ntfy.example.org")


def test_duplicate_rule_keys_rejected():
    with pytest.raises(ValidationError):
        AlertSettings(rules=[DISK, DISK])


def test_partial_guard_rejected():
    with pytest.raises(ValidationError):
        ThresholdRule(key="g", series="s", op=">", value=1, severity="warning", message="m", when_series="d")


@pytest.mark.parametrize("message", ["{nope}", "{}", "{value:.2f}", "{value!r}", "{value.real}", "{"])
def test_bad_message_rejected(message):
    with pytest.raises(ValidationError):
        ThresholdRule(key="g", series="s", op=">", value=1, severity="warning", message=message)


def test_broken_rule_is_skipped_others_and_sends_continue(store, caplog):
    broken = ThresholdRule.model_construct(
        key="broken", series="s", op=">", value=1, sustained=1, severity="warning", message="{nope}",
        when_series=None, when_op=None, when_value=None,
    )
    channel = FakeChannel()
    engine = make_engine(store, channel)
    engine.rules = [broken, DISK]
    with caplog.at_level(logging.ERROR):
        engine.evaluate(0, {"s": 5, "disk": 90}, [])
        engine.evaluate(30, {"s": 5, "disk": 90}, [])
    assert [message for _, message, *_ in channel.sent] == ["Disk 90.0%"]
    broken_records = [record for record in caplog.records if "broken" in record.getMessage()]
    assert broken_records and all(record.exc_info is not None for record in broken_records)


def test_orphaned_rule_and_container_alerts_resolve_but_external_keys_stay(store):
    channel = FakeChannel()
    engine = make_engine(store, channel, rules=(DISK,), expected=("web",))
    engine.evaluate(0, {"disk": 90}, [AlertSignal("container:web:down", True, "warning", "web down"),
                                       AlertSignal("check:vpn", True, "warning", "vpn down")])
    engine.evaluate(30, {"disk": 90}, [])
    assert {state.key for state in store.alerts_active()} == {"disk_high", "container:web:down", "check:vpn"}
    reconfigured = make_engine(store, channel, rules=(), expected=())
    reconfigured.evaluate(60, {}, [])
    assert {state.key for state in store.alerts_active()} == {"check:vpn"}


def test_check_alerts_resolve_when_checks_file_is_removed_from_config(store):
    channel = FakeChannel()
    engine = make_engine(store, channel, rules=())
    engine.evaluate(0, {}, [AlertSignal("check:vpn", True, "critical", "vpn down"),
                            AlertSignal("checks:stale", True, "warning", "stale")])
    assert {state.key for state in store.alerts_active()} == {"check:vpn", "checks:stale"}
    without_checks = make_engine(store, channel, rules=(), checks_file=None)
    without_checks.evaluate(30, {}, [])
    assert store.alerts_active() == []
    assert [title for title, *_ in channel.sent].count("box: resolved") == 2


def test_alert_fired_silent_sends_no_resolve_after_silent_turned_off(store):
    channel = FakeChannel()
    quiet = make_engine(store, channel, silent=True)
    quiet.evaluate(0, {"disk": 90}, [])
    quiet.evaluate(30, {"disk": 90}, [])
    loud = make_engine(store, channel)
    loud.evaluate(60, {"disk": 10}, [])
    loud.evaluate(90, {"disk": 10}, [])
    assert channel.sent == []
    assert store.alerts_pending() == []
