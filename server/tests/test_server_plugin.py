import pytest

from dashboard.plugins import build_plugins
from dashboard.plugins.server import ServerPlugin

EXPECTED_CPU_PERCENT = 25.0
EXPECTED_RX_PER_S = 5000.0
EXPECTED_TX_PER_S = 2000.0
EXPECTED_DISK_READ_PER_S = 153600.0
EXPECTED_DISK_WRITE_PER_S = 76800.0
EXPECTED_UPTIME_SECONDS = 12345.67


def test_first_sample_has_no_rates(host_a):
    names = {p.series for p in ServerPlugin(*host_a).collect(1000.0)}
    assert "server.memory.used_bytes" in names
    assert "server.cpu.percent" not in names
    assert "server.net.rx_bytes_per_s" not in names


def test_first_sample_gauges(host_a):
    values = {p.series: p.value for p in ServerPlugin(*host_a).collect(1000.0)}
    assert values["server.memory.used_bytes"] == (16000000 - 6000000) * 1024
    assert values["server.memory.total_bytes"] == 16000000 * 1024
    assert values["server.swap.used_bytes"] == 500000 * 1024
    assert values["server.load.1m"] == 0.52
    assert values["server.pressure.memory.some_avg10"] == 1.25
    assert values["server.temperature.celsius"] == 52.0
    assert values["server.battery.percent"] == 87.0
    assert 0 <= values["server.disk.root.used_percent"] <= 100


def test_second_sample_has_rates(plugin_switching_a_to_b):
    plugin = plugin_switching_a_to_b
    plugin.collect(1000.0)
    plugin.switch_to_b()
    points = plugin.collect(1010.0)
    values = {p.series: p.value for p in points}
    assert values["server.cpu.percent"] == pytest.approx(EXPECTED_CPU_PERCENT)
    assert values["server.net.rx_bytes_per_s"] == pytest.approx(EXPECTED_RX_PER_S)
    assert values["server.net.tx_bytes_per_s"] == pytest.approx(EXPECTED_TX_PER_S)
    assert {p.ts for p in points} == {1010.0}


def test_host_without_sensors_skips_series(host_no_sensors):
    names = {p.series for p in ServerPlugin(*host_no_sensors).collect(1000.0)}
    assert "server.temperature.celsius" not in names
    assert "server.battery.percent" not in names
    assert "server.pressure.memory.some_avg10" not in names


def test_counter_reset_skips_rate(plugin_switching_a_to_reset):
    plugin = plugin_switching_a_to_reset
    plugin.collect(1000.0)
    plugin.switch_to_reset()
    names = {p.series for p in plugin.collect(1010.0)}
    assert "server.net.rx_bytes_per_s" not in names
    assert "server.net.tx_bytes_per_s" not in names
    assert "server.cpu.percent" in names


def test_build_plugins_returns_server_plugin(make_settings):
    plugins = build_plugins(make_settings(plugins=["server"]))
    assert [plugin.name for plugin in plugins] == ["server"]
    assert plugins[0].every_seconds == 10
    assert "server.cpu.percent" in plugins[0].card.series


def test_unknown_plugin_name_raises(make_settings):
    with pytest.raises(ValueError):
        build_plugins(make_settings(plugins=["nope"]))


def test_unreadable_thermal_zone_is_skipped(tmp_path, host_a, caplog):
    sys_root = tmp_path / "sys"
    thermal = sys_root / "class" / "thermal"
    (thermal / "thermal_zone0").mkdir(parents=True)
    (thermal / "thermal_zone0" / "temp").write_text("41000\n")
    (thermal / "thermal_zone1" / "temp").mkdir(parents=True)
    values = {p.series: p.value for p in ServerPlugin(host_a[0], sys_root, host_a[2]).collect(1000.0)}
    assert values["server.temperature.celsius"] == 41.0
    assert "thermal_zone1" in caplog.text


def test_unreadable_battery_is_skipped(tmp_path, host_a, caplog):
    sys_root = tmp_path / "sys"
    (sys_root / "class" / "power_supply" / "BAT0" / "capacity").mkdir(parents=True)
    names = {p.series for p in ServerPlugin(host_a[0], sys_root, host_a[2]).collect(1000.0)}
    assert "server.battery.percent" not in names
    assert "BAT0" in caplog.text


def test_disk_io_rates_count_whole_devices_only(plugin_switching_a_to_b):
    plugin = plugin_switching_a_to_b
    plugin.collect(1000.0)
    plugin.switch_to_b()
    values = {p.series: p.value for p in plugin.collect(1010.0)}
    assert values["server.disk.read_bytes_per_s"] == pytest.approx(EXPECTED_DISK_READ_PER_S)
    assert values["server.disk.write_bytes_per_s"] == pytest.approx(EXPECTED_DISK_WRITE_PER_S)


def test_first_sample_has_uptime_but_no_disk_rates(host_a):
    values = {p.series: p.value for p in ServerPlugin(*host_a).collect(1000.0)}
    assert values["server.uptime_seconds"] == EXPECTED_UPTIME_SECONDS
    assert "server.disk.read_bytes_per_s" not in values


def test_disk_counter_reset_skips_disk_rates(plugin_switching_a_to_reset):
    plugin = plugin_switching_a_to_reset
    plugin.collect(1000.0)
    plugin.switch_to_reset()
    names = {p.series for p in plugin.collect(1010.0)}
    assert "server.disk.read_bytes_per_s" not in names
    assert "server.disk.write_bytes_per_s" not in names
    assert "server.uptime_seconds" in names


def test_missing_diskstats_skips_disk_series(plugin_switching_a_to_b):
    plugin = plugin_switching_a_to_b
    plugin.collect(1000.0)
    (plugin.proc_root / "diskstats").unlink()
    names = {p.series for p in plugin.collect(1010.0)}
    assert "server.disk.read_bytes_per_s" not in names
    assert "server.uptime_seconds" in names


def test_card_lists_new_series(make_settings):
    series = build_plugins(make_settings(plugins=["server"]))[0].card.series
    for name in ("server.disk.read_bytes_per_s", "server.disk.write_bytes_per_s", "server.uptime_seconds"):
        assert name in series


def test_memory_and_swap_percent_series(host_a):
    values = {p.series: p.value for p in ServerPlugin(*host_a).collect(1000.0)}
    assert values["server.swap.used_percent"] == 25.0
    assert 0 < values["server.memory.available_percent"] < 100
