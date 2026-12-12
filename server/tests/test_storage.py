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
