import errno
import json
import logging
import shutil
from pathlib import Path

import pytest

from dashboard.docker_client import ContainerInfo, DockerUnavailable
from dashboard.plugins import build_plugins
from dashboard.plugins.containers import ContainersPlugin

FIXTURES = Path(__file__).parent / "fixtures"
CONTAINERS_JSON = FIXTURES / "containers" / "containers_json.json"
WEB_ID = "1f0c5a7d9e3b4a6c8d2e1f0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f2a1b0c"
DB_ID = "2a1b0c9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f2a1b"
WEB_SCOPE = f"cgroup/system.slice/docker-{WEB_ID}.scope"


def sample_containers() -> list[ContainerInfo]:
    return [
        ContainerInfo(
            id=raw["Id"],
            name=raw["Names"][0].removeprefix("/"),
            image=raw["Image"],
            state=raw["State"],
            status=raw["Status"],
            project=raw["Labels"].get("com.docker.compose.project"),
            created=raw["Created"],
            network_mode=raw["HostConfig"]["NetworkMode"],
        )
        for raw in json.loads(CONTAINERS_JSON.read_text())
    ]


@pytest.fixture
def docker(monkeypatch):
    state = {"containers": sample_containers(), "down": False}

    def fake_list(socket_path, timeout=5.0):
        if state["down"]:
            raise DockerUnavailable("proxy down")
        return state["containers"]

    monkeypatch.setattr("dashboard.plugins.containers.list_containers", fake_list)
    return state


@pytest.fixture
def host_root(tmp_path):
    root = tmp_path / "host"
    shutil.copytree(FIXTURES / "cgroup" / "a", root)
    return root


@pytest.fixture
def plugin(host_root, docker):
    return ContainersPlugin(Path("/unused.sock"), host_root / "cgroup", host_root / "proc")


def switch_to_b(host_root: Path) -> None:
    shutil.rmtree(host_root)
    shutil.copytree(FIXTURES / "cgroup" / "b", host_root)


def series_values(points) -> dict[str, float]:
    return {p.series: p.value for p in points}


def snapshot_by_name(plugin) -> dict[str, dict]:
    return {c["name"]: c for c in plugin.snapshot()["containers"]}


def test_first_sample_has_memory_but_no_rates(plugin):
    values = series_values(plugin.collect(1000.0))
    assert values == {
        "container:demo-web.1:memory.bytes": 100000000,
        "container:demo.db:memory.bytes": 200000000,
    }


def test_second_sample_has_hand_computed_rates(plugin, host_root):
    plugin.collect(1000.0)
    switch_to_b(host_root)
    values = series_values(plugin.collect(1010.0))
    assert values["container:demo-web.1:cpu.percent"] == pytest.approx(20.0)
    assert values["container:demo-web.1:memory.bytes"] == 110000000
    assert values["container:demo-web.1:net.rx_bytes_per_s"] == pytest.approx(5000.0)
    assert values["container:demo-web.1:net.tx_bytes_per_s"] == pytest.approx(2000.0)
    assert values["container:demo.db:cpu.percent"] == pytest.approx(5.0)
    assert values["container:demo.db:memory.bytes"] == 200000000
    assert values["container:demo.db:net.rx_bytes_per_s"] == pytest.approx(100.0)
    assert values["container:demo.db:net.tx_bytes_per_s"] == pytest.approx(50.0)


def test_snapshot_carries_latest_values_sorted_with_stopped_container(plugin, host_root):
    plugin.collect(1000.0)
    switch_to_b(host_root)
    plugin.collect(1010.0)
    snapshot = plugin.snapshot()
    assert snapshot["available"] is True
    assert snapshot["error"] is None
    assert snapshot["error_kind"] is None
    assert [c["name"] for c in snapshot["containers"]] == ["demo-job", "demo-web.1", "demo.db"]
    by_name = snapshot_by_name(plugin)
    assert by_name["demo-web.1"]["cpu_percent"] == pytest.approx(20.0)
    assert by_name["demo-web.1"]["memory_bytes"] == 110000000
    assert by_name["demo-web.1"]["rx_bytes_per_s"] == pytest.approx(5000.0)
    assert by_name["demo-web.1"]["project"] == "demo"
    stopped = by_name["demo-job"]
    assert stopped["state"] == "exited"
    assert stopped["cpu_percent"] is None
    assert stopped["memory_bytes"] is None
    assert stopped["rx_bytes_per_s"] is None


def test_stopped_container_has_no_series(plugin):
    names = {p.series for p in plugin.collect(1000.0)}
    assert not any("demo-job" in name for name in names)


def test_vanished_cgroup_is_skipped_without_raising(plugin, host_root):
    plugin.collect(1000.0)
    shutil.rmtree(host_root / WEB_SCOPE)
    values = series_values(plugin.collect(1010.0))
    assert not any("demo-web.1" in name for name in values)
    assert "container:demo.db:memory.bytes" in values
    assert snapshot_by_name(plugin)["demo-web.1"]["memory_bytes"] is None


def test_vanished_pid_skips_only_net(plugin, host_root):
    (host_root / WEB_SCOPE / "cgroup.procs").write_text("")
    values = series_values(plugin.collect(1000.0))
    assert "container:demo-web.1:memory.bytes" in values
    shutil.rmtree(host_root / "proc" / "4343")
    values = series_values(plugin.collect(1010.0))
    assert "container:demo.db:memory.bytes" in values
    assert not any(name.startswith("container:demo.db:net") for name in values)


def test_restart_reset_skips_rates_for_one_sample(plugin, host_root):
    plugin.collect(1000.0)
    scope = host_root / WEB_SCOPE
    (scope / "cpu.stat").write_text("usage_usec 100\n")
    (host_root / "proc" / "4242" / "net" / "dev").write_text(
        "h\nh\n  eth0: 50 1 0 0 0 0 0 0 20 1 0 0 0 0 0 0\n"
    )
    values = series_values(plugin.collect(1010.0))
    assert "container:demo-web.1:memory.bytes" in values
    assert not any(name.startswith("container:demo-web.1:") and "per_s" in name for name in values)
    assert "container:demo-web.1:cpu.percent" not in values
    (scope / "cpu.stat").write_text("usage_usec 1000100\n")
    (host_root / "proc" / "4242" / "net" / "dev").write_text(
        "h\nh\n  eth0: 10050 1 0 0 0 0 0 0 5020 1 0 0 0 0 0 0\n"
    )
    values = series_values(plugin.collect(1020.0))
    assert values["container:demo-web.1:cpu.percent"] == pytest.approx(10.0)
    assert values["container:demo-web.1:net.rx_bytes_per_s"] == pytest.approx(1000.0)
    assert values["container:demo-web.1:net.tx_bytes_per_s"] == pytest.approx(500.0)


def test_docker_down_reports_unavailable_and_logs_once_per_change(plugin, docker, caplog):
    caplog.set_level(logging.INFO, logger="dashboard.plugins.containers")
    plugin.collect(1000.0)
    docker["down"] = True
    assert plugin.collect(1010.0) == []
    assert plugin.collect(1020.0) == []
    snapshot = plugin.snapshot()
    assert snapshot["available"] is False
    assert "proxy down" in snapshot["error"]
    assert snapshot["error_kind"] == "docker_unavailable"
    assert snapshot["containers"] == []
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    docker["down"] = False
    plugin.collect(1030.0)
    plugin.collect(1040.0)
    assert [r.levelno for r in caplog.records] == [logging.WARNING, logging.INFO]
    assert plugin.snapshot()["available"] is True


def test_snapshot_before_first_collect_is_empty_available_unknown(plugin):
    assert plugin.snapshot() == {"available": False, "error": "not collected yet", "error_kind": None, "containers": []}


def test_build_plugins_requires_docker_socket(make_settings):
    with pytest.raises(ValueError, match="docker_socket"):
        build_plugins(make_settings(plugins=["containers"]))


def test_build_plugins_builds_containers(make_settings):
    settings = make_settings(plugins=["containers"], docker_socket=Path("/x.sock"))
    [built] = build_plugins(settings)
    assert built.name == "containers"
    assert built.card.type == "containers"


def test_unexpected_error_publishes_unavailable_snapshot_then_raises(plugin, host_root):
    plugin.collect(1000.0)
    (host_root / WEB_SCOPE / "cpu.stat").write_text("garbage\n")
    with pytest.raises(ValueError):
        plugin.collect(1010.0)
    snapshot = plugin.snapshot()
    assert snapshot["available"] is False
    assert snapshot["error"].startswith("ValueError: ")
    assert snapshot["error_kind"] == "collector_error"
    assert snapshot["containers"] == []


def test_enodev_while_reading_cgroup_skips_container(plugin, monkeypatch):
    def vanishing_read(scope):
        raise OSError(errno.ENODEV, "No such device")

    monkeypatch.setattr("dashboard.plugins.containers._read_memory_bytes", vanishing_read)
    assert plugin.collect(1000.0) == []
    assert snapshot_by_name(plugin)["demo-web.1"]["memory_bytes"] is None


def test_other_oserror_is_not_swallowed(plugin, monkeypatch):
    def denied(scope):
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr("dashboard.plugins.containers._read_memory_bytes", denied)
    with pytest.raises(PermissionError):
        plugin.collect(1000.0)


def test_failed_net_read_drops_whole_container_row_values(plugin, host_root):
    (host_root / WEB_SCOPE / "cgroup.procs").unlink()
    values = series_values(plugin.collect(1000.0))
    assert not any("demo-web.1" in name for name in values)
    assert snapshot_by_name(plugin)["demo-web.1"]["memory_bytes"] is None
    assert "container:demo.db:memory.bytes" in values


def test_snapshot_is_a_copy(plugin):
    plugin.collect(1000.0)
    plugin.snapshot()["containers"][0]["name"] = "mutated"
    plugin.snapshot()["containers"].clear()
    assert [c["name"] for c in plugin.snapshot()["containers"]] == ["demo-job", "demo-web.1", "demo.db"]


def test_shared_network_modes_have_no_net_series(plugin, host_root, docker):
    modes = {"demo-web.1": "host", "demo.db": "container:abc123"}
    docker["containers"] = [
        container.model_copy(update={"network_mode": modes.get(container.name, container.network_mode)})
        for container in docker["containers"]
    ]
    plugin.collect(1000.0)
    switch_to_b(host_root)
    values = series_values(plugin.collect(1010.0))
    assert not any(":net." in name for name in values)
    assert values["container:demo-web.1:cpu.percent"] == pytest.approx(20.0)
    by_name = snapshot_by_name(plugin)
    assert by_name["demo-web.1"]["network_mode"] == "host"
    assert by_name["demo-web.1"]["rx_bytes_per_s"] is None
    assert by_name["demo.db"]["network_mode"] == "container:abc123"
    assert by_name["demo.db"]["tx_bytes_per_s"] is None


def test_missing_scope_on_first_sight_warns_once_per_container(plugin, host_root, caplog):
    caplog.set_level(logging.WARNING, logger="dashboard.plugins.containers")
    shutil.rmtree(host_root / WEB_SCOPE)
    for now in (1000.0, 1010.0, 1020.0):
        plugin.collect(now)
    [warning] = caplog.records
    assert "demo-web.1" in warning.getMessage()
    assert str(host_root / WEB_SCOPE) in warning.getMessage()
    assert "systemd cgroup driver" in warning.getMessage()
