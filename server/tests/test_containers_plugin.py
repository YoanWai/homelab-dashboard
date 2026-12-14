import errno
import json
import logging
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from dashboard.docker_client import ContainerInfo, DockerUnavailable, PortBinding
from dashboard.plugins import build_plugins
from dashboard.plugins.containers import ContainersPlugin
from dashboard.storage import Store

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
            labels=raw["Labels"],
        )
        for raw in json.loads(CONTAINERS_JSON.read_text())
    ]


@pytest.fixture
def docker(monkeypatch):
    state = {"containers": sample_containers(), "down": False}

    def fake_list(socket_path, timeout=5.0, port_label=None):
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


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "events.db")


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    state = {"now": 0.0}
    monkeypatch.setattr("dashboard.plugins.containers.time", SimpleNamespace(time=lambda: state["now"]))
    return state


def eventful_plugin(host_root, store, clock, **options):
    plugin = ContainersPlugin(Path("/unused.sock"), host_root / "cgroup", host_root / "proc", store=store, **options)
    collect = plugin.collect

    def collect_on_the_tick(now):
        clock["now"] = now
        return collect(now)

    plugin.collect = collect_on_the_tick
    return plugin


def events_of(store):
    return [(row["name"], row["event"], row["exit_code"]) for row in reversed(store.container_events_since(0, 500))]


def replace_container(docker, name, **changes):
    docker["containers"] = [
        c.model_copy(update=changes) if c.name == name else c for c in docker["containers"]
    ]


def test_first_snapshot_records_no_events_and_unchanged_polls_stay_quiet(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    plugin.collect(1010.0)
    assert events_of(store) == []


def test_state_transitions_and_removal_are_recorded(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    replace_container(docker, "demo.db", state="exited", status="Exited (137) 2 seconds ago")
    plugin.collect(1010.0)
    replace_container(docker, "demo.db", state="running", status="Up 1 second")
    plugin.collect(1020.0)
    replace_container(docker, "demo.db", status="Up 11 seconds")
    docker["containers"] = [c for c in docker["containers"] if c.name != "demo-job"]
    plugin.collect(1030.0)
    assert events_of(store) == [
        ("demo.db", "stopped", 137),
        ("demo.db", "started", None),
        ("demo-job", "removed", None),
    ]


def test_new_running_container_is_created_then_started_and_new_exited_only_created(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    template = docker["containers"][0]
    docker["containers"] = docker["containers"] + [
        template.model_copy(update={"id": "a" * 64, "name": "fresh"}),
        template.model_copy(update={"id": "b" * 64, "name": "fresh-done", "state": "exited", "status": "Exited (0) 1 second ago"}),
    ]
    plugin.collect(1010.0)
    assert sorted(events_of(store)) == [
        ("fresh", "created", None),
        ("fresh", "started", None),
        ("fresh-done", "created", None),
    ]


def test_restart_between_polls_is_detected_from_young_uptime(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    replace_container(docker, "demo-web.1", status="Up 3 seconds")
    plugin.collect(1010.0)
    replace_container(docker, "demo-web.1", status="Up 13 seconds")
    plugin.collect(1020.0)
    assert events_of(store) == [("demo-web.1", "restarted", None)]


def test_recreated_container_with_same_name_is_removed_and_created(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    replace_container(docker, "demo.db", id="c" * 64, status="Up 2 seconds")
    plugin.collect(1010.0)
    assert sorted(events_of(store)) == [("demo.db", "created", None), ("demo.db", "removed", None), ("demo.db", "started", None)]


def test_restart_of_dashboard_does_not_duplicate_or_invent_events(host_root, docker, store, clock):
    first = eventful_plugin(host_root, store, clock)
    first.collect(1000.0)
    replace_container(docker, "demo.db", state="exited", status="Exited (1) 1 second ago")
    first.collect(1010.0)
    restarted = eventful_plugin(host_root, store, clock)
    restarted.collect(1020.0)
    restarted.collect(1030.0)
    assert events_of(store) == [("demo.db", "stopped", 1)]


def test_docker_outage_keeps_previous_state_and_records_nothing(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    docker["down"] = True
    plugin.collect(1010.0)
    docker["down"] = False
    plugin.collect(1020.0)
    assert events_of(store) == []


def test_churn_stays_bounded(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(0.0)
    template = docker["containers"][0]
    base = list(docker["containers"])
    for minute in range(1, 1500):
        ci = template.model_copy(update={"id": f"{minute:064d}", "name": f"ci-{minute}"})
        docker["containers"] = base + [ci]
        plugin.collect(minute * 60.0)
        docker["containers"] = base
        plugin.collect(minute * 60.0 + 30)
    assert len(store.container_events_since(0, 5000)) <= 2000 + 3 * 60


def test_ports_extra_ports_and_descriptions_in_snapshot(host_root, docker, store, tmp_path, caplog, clock):
    caplog.set_level(logging.WARNING, logger="dashboard.plugins.containers")
    descriptions = tmp_path / "descriptions.txt"
    descriptions.write_text("# comment\n\ndemo   the demo stack\ndemo.db\tmain database\n")
    replace_container(
        docker,
        "demo-web.1",
        ports=[PortBinding(private=80, public=8080, ip="0.0.0.0", type="tcp")],
        labels={"com.docker.compose.project": "demo", "app.ports": "3000, 3001,x,70000,"},
    )
    plugin = eventful_plugin(host_root, store, clock, port_label="app.ports", descriptions_file=descriptions)
    for now in (1000.0, 1010.0):
        plugin.collect(now)
    by_name = snapshot_by_name(plugin)
    web = by_name["demo-web.1"]
    assert web["ports"] == [{"private": 80, "public": 8080, "ip": "0.0.0.0", "type": "tcp"}]
    assert web["extra_ports"] == [3000, 3001]
    assert web["description"] == "the demo stack"
    assert web["project_description"] == "the demo stack"
    assert by_name["demo.db"]["description"] == "main database"
    assert by_name["demo.db"]["project_description"] == "the demo stack"
    assert by_name["demo.db"]["extra_ports"] == []
    assert "labels" not in web
    [warning] = [r for r in caplog.records if "app.ports" in r.getMessage()]
    assert "demo-web.1" in warning.getMessage()


def test_descriptions_reread_at_most_every_minute_and_bad_file_keeps_last_good(host_root, docker, store, tmp_path, caplog, clock):
    caplog.set_level(logging.WARNING, logger="dashboard.plugins.containers")
    descriptions = tmp_path / "descriptions.txt"
    descriptions.write_text("demo.db first\n")
    plugin = eventful_plugin(host_root, store, clock, descriptions_file=descriptions)
    plugin.collect(1000.0)
    descriptions.write_text("demo.db second\n")
    plugin.collect(1030.0)
    assert snapshot_by_name(plugin)["demo.db"]["description"] == "first"
    plugin.collect(1061.0)
    assert snapshot_by_name(plugin)["demo.db"]["description"] == "second"
    descriptions.write_bytes(b"\xff\xfe")
    plugin.collect(1130.0)
    plugin.collect(1200.0)
    assert snapshot_by_name(plugin)["demo.db"]["description"] == "second"
    assert len([r for r in caplog.records if "descriptions" in r.getMessage()]) == 1


def test_build_plugins_passes_container_settings(make_settings, tmp_path, store):
    settings = make_settings(
        plugins=["containers"], docker_socket=Path("/x.sock"), containers_port_label="p", container_descriptions_file=tmp_path / "d"
    )
    [built] = build_plugins(settings, store)
    assert built.port_label == "p"
    assert built.store is store


def test_slow_docker_answer_does_not_fake_a_restart(host_root, docker, store, clock):
    plugin = ContainersPlugin(Path("/unused.sock"), host_root / "cgroup", host_root / "proc", store=store)
    clock["now"] = 1009.0
    plugin.collect(1000.0)
    replace_container(docker, "demo-web.1", status="Up 4 seconds")
    clock["now"] = 1010.0
    plugin.collect(1010.0)
    assert events_of(store) == []


@pytest.mark.parametrize(
    ("status", "restarted"),
    [("Up Less than a second", True), ("Up 3 seconds (healthy)", True), ("Up About a minute", False), ("Up 30 seconds", False)],
)
def test_restart_heuristic_by_status_text(host_root, docker, store, clock, status, restarted):
    plugin = eventful_plugin(host_root, store, clock)
    clock["now"] = 1000.0
    plugin.collect(1000.0)
    clock["now"] = 1030.0
    replace_container(docker, "demo-web.1", status=status)
    plugin.collect(1030.0)
    assert (("demo-web.1", "restarted", None) in events_of(store)) is restarted


def test_crash_loop_records_stopped_with_exit_code_each_cycle(host_root, docker, store, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    cycle = [
        ("restarting", "Restarting (1) 2 seconds ago"),
        ("running", "Up 1 second"),
        ("restarting", "Restarting (1) 3 seconds ago"),
        ("running", "Up Less than a second"),
    ]
    for step, (state, status) in enumerate(cycle, start=1):
        replace_container(docker, "demo-web.1", state=state, status=status)
        plugin.collect(1000.0 + 10 * step)
    assert events_of(store) == [
        ("demo-web.1", "stopped", 1),
        ("demo-web.1", "started", None),
        ("demo-web.1", "stopped", 1),
        ("demo-web.1", "started", None),
    ]


def test_label_ports_are_deduped_and_capped(host_root, docker, store, clock):
    many = ",".join(str(3000 + n) for n in range(30))
    replace_container(docker, "demo-web.1", labels={"app.ports": f"3000,3000,{many}"})
    plugin = eventful_plugin(host_root, store, clock, port_label="app.ports")
    plugin.collect(1000.0)
    ports = snapshot_by_name(plugin)["demo-web.1"]["extra_ports"]
    assert ports == list(range(3000, 3020))


def test_event_store_failure_keeps_snapshot_and_points(host_root, docker, store, monkeypatch, caplog, clock):
    plugin = eventful_plugin(host_root, store, clock)
    plugin.collect(1000.0)
    replace_container(docker, "demo.db", state="exited", status="Exited (1) 1 second ago")

    def failing_add(*args, **kwargs):
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(store, "container_events_add", failing_add)
    with caplog.at_level(logging.ERROR):
        plugin.collect(1010.0)
    assert plugin.snapshot()["available"] is True
    assert plugin.snapshot()["error_kind"] is None
    assert "could not store" in caplog.text
