from dashboard.alerts.rules import AlertState
from dashboard.points import Point
from dashboard.storage import Store


def test_add_does_not_write_until_flush(tmp_path):
    store = Store(tmp_path / "d.db")
    store.add([Point("cpu", 120.0, 5.0)])
    assert store.query("cpu", 0, 200)[1] == []
    assert store.flush() == 1
    assert store.query("cpu", 0, 200) == (60, [(120.0, 5.0)])


def test_flush_averages_within_minute(tmp_path):
    store = Store(tmp_path / "d.db")
    store.add([Point("cpu", 60.0, 2.0), Point("cpu", 90.0, 4.0)])
    store.flush()
    assert store.query("cpu", 0, 120) == (60, [(60.0, 3.0)])


def test_downsample_keeps_seven_day_range_without_gap(tmp_path):
    store = Store(tmp_path / "d.db")
    now = 40 * 86400.0
    for minute in range(int((now - 7 * 86400) // 60), int(now // 60)):
        store.add([Point("cpu", minute * 60.0, 1.0)])
    store.flush()
    store.downsample(now)
    resolution, points = store.query("cpu", now - 7 * 86400, now)
    assert resolution == 600
    assert len(points) >= 7 * 144 - 2
    assert all(value == 1.0 for _, value in points)


def test_month_range_uses_hourly_points(tmp_path):
    store = Store(tmp_path / "d.db")
    now = 40 * 86400.0
    for minute in range(int((now - 30 * 86400) // 60), int(now // 60), 10):
        store.add([Point("cpu", minute * 60.0, 1.0)])
        store.flush()
    store.downsample(now)
    resolution, points = store.query("cpu", now - 30 * 86400, now)
    assert resolution == 3600
    assert len(points) == 720


def test_downsample_drops_minute_rows_after_a_day(tmp_path):
    store = Store(tmp_path / "d.db")
    store.add([Point("cpu", 0.0, 1.0)])
    store.flush()
    store.downsample(2 * 86400.0)
    assert store.query("cpu", 0, 3600)[1] == []


def test_repeated_flush_in_same_minute_keeps_running_average(tmp_path):
    store = Store(tmp_path / "d.db")
    store.add([Point("cpu", 60.0, 2.0)])
    store.flush()
    store.add([Point("cpu", 90.0, 4.0)])
    assert store.flush() == 1
    assert store.flush() == 0
    assert store.query("cpu", 0, 120) == (60, [(60.0, 3.0)])


def test_buffered_returns_minute_averages_in_range(tmp_path):
    store = Store(tmp_path / "d.db")
    store.add([Point("x", 60.0, 1.0), Point("x", 70.0, 3.0), Point("x", 200.0, 5.0)])
    assert store.buffered("x", 0, 120) == [(60.0, 2.0)]
    assert store.buffered("missing", 0, 120) == []


def test_flush_prunes_series_without_points_for_over_two_minutes(tmp_path):
    store = Store(tmp_path / "d.db")
    store.add([Point("gone", 60.0, 1.0), Point("kept", 60.0, 2.0)])
    store.flush()
    store.add([Point("kept", 180.0, 3.0)])
    store.flush()
    assert store.buffered("gone", 0, 600) == [(60.0, 1.0)]
    store.add([Point("kept", 240.0, 4.0)])
    store.flush()
    assert store.buffered("gone", 0, 600) == []
    assert store.buffered("kept", 0, 600) == [(240.0, 4.0)]
    assert store.query("gone", 0, 600) == (60, [(60.0, 1.0)])


def test_alerts_prune_drops_old_sent_resolves_at_most_daily(tmp_path):
    store = Store(tmp_path / "d.db")
    day = 86400.0
    now = 200 * day
    old_sent = AlertState("old", "warning", "m", 0, resolved_at=now - 91 * day, sent_fire=True, sent_resolve=True)
    old_unsent = AlertState("unsent", "warning", "m", 0, resolved_at=now - 91 * day, sent_fire=True)
    recent = AlertState("recent", "warning", "m", 0, resolved_at=now - 89 * day, sent_fire=True, sent_resolve=True)
    active = AlertState("active", "warning", "m", 0, sent_fire=True)
    for state in (old_sent, old_unsent, recent, active):
        store.alert_insert(state)
    store.alerts_prune(now)
    remaining = {state.key for state in store.alerts_recent(10)} | {state.key for state in store.alerts_active()}
    assert remaining == {"unsent", "recent", "active"}
    store.alert_insert(AlertState("later", "warning", "m", 0, resolved_at=0, sent_fire=True, sent_resolve=True))
    store.alerts_prune(now + day - 1)
    assert "later" in {state.key for state in store.alerts_recent(10)}
    store.alerts_prune(now + day)
    assert "later" not in {state.key for state in store.alerts_recent(10)}


def event(ts, name="web", kind="started"):
    return {"ts": ts, "container_id": "id-" + name, "name": name, "event": kind, "exit_code": None}


def test_container_events_newest_first_and_since_filter(tmp_path):
    store = Store(tmp_path / "d.db")
    store.container_events_add([event(100.0), event(200.0, kind="stopped")], 200.0)
    assert [row["ts"] for row in store.container_events_since(0, 500)] == [200.0, 100.0]
    assert [row["ts"] for row in store.container_events_since(150, 500)] == [200.0]
    assert [row["ts"] for row in store.container_events_since(0, 1)] == [200.0]


def test_container_events_drop_after_seven_days(tmp_path):
    store = Store(tmp_path / "d.db")
    day = 86400.0
    store.container_events_add([event(0.0), event(5 * day)], 5 * day)
    store.container_events_add([event(8 * day)], 8 * day)
    assert [row["ts"] for row in store.container_events_since(0, 500)] == [8 * day, 5 * day]


def test_container_events_capped_at_2000_rows(tmp_path):
    store = Store(tmp_path / "d.db")
    store.container_events_add([event(float(n)) for n in range(2500)], 2500.0)
    rows = store.container_events_since(0, 5000)
    assert len(rows) == 2000
    assert rows[0]["ts"] == 2499.0 and rows[-1]["ts"] == 500.0


def test_container_events_prune_runs_at_most_hourly(tmp_path):
    store = Store(tmp_path / "d.db")
    store.container_events_add([event(0.0)], 0.0)
    store.container_events_add([event(8 * 86400.0)], 8 * 86400.0)
    store.container_events_add([event(1.0)], 8 * 86400.0 + 60)
    assert [row["ts"] for row in store.container_events_since(0, 500)] == [8 * 86400.0, 1.0]


def test_container_events_prune_by_itself_on_a_quiet_host(tmp_path):
    store = Store(tmp_path / "d.db")
    store.container_events_add([event(0.0)], 0.0)
    store.container_events_prune(8 * 86400.0)
    assert store.container_events_since(0, 500) == []
