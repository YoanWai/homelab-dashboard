import errno
import logging
from pathlib import Path

from dashboard.docker_client import ContainerInfo, DockerUnavailable, list_containers
from dashboard.plugins.base import CardSpec
from dashboard.points import Point

logger = logging.getLogger(__name__)

MICROSECONDS_PER_SECOND = 1_000_000

Sample = tuple[float, int, tuple[int, int] | None]


def _read_cpu_usage_usec(scope: Path) -> int:
    for line in (scope / "cpu.stat").read_text().splitlines():
        key, _, value = line.partition(" ")
        if key == "usage_usec":
            return int(value)
    raise ValueError(f"usage_usec missing in {scope / 'cpu.stat'}")


def _read_memory_bytes(scope: Path) -> int:
    current = int((scope / "memory.current").read_text())
    for line in (scope / "memory.stat").read_text().splitlines():
        key, _, value = line.partition(" ")
        if key == "inactive_file":
            return current - int(value)
    raise ValueError(f"inactive_file missing in {scope / 'memory.stat'}")


def _read_net_totals(scope: Path, proc_root: Path) -> tuple[int, int] | None:
    pids = (scope / "cgroup.procs").read_text().split()
    if not pids:
        return None
    try:
        lines = (proc_root / pids[0] / "net" / "dev").read_text().splitlines()[2:]
    except (FileNotFoundError, ProcessLookupError):
        return None
    rx_total = tx_total = 0
    for line in lines:
        interface, _, counters = line.partition(":")
        if interface.strip() == "lo":
            continue
        fields = counters.split()
        rx_total += int(fields[0])
        tx_total += int(fields[8])
    return rx_total, tx_total


def _has_own_network(network_mode: str) -> bool:
    return network_mode != "host" and not network_mode.startswith(("container:", "service:"))


def _rate(current: int, before: int, elapsed: float) -> float | None:
    if elapsed <= 0 or current < before:
        return None
    return (current - before) / elapsed


class ContainersPlugin:
    name = "containers"
    every_seconds = 10
    card = CardSpec(plugin="containers", type="containers", title="Containers", series=[])

    def __init__(self, socket_path: Path, cgroup_root: Path, proc_root: Path):
        self.socket_path = socket_path
        self.cgroup_root = cgroup_root
        self.proc_root = proc_root
        self._previous: dict[str, Sample] = {}
        self._warned_missing_scope: set[str] = set()
        self._available: bool | None = None
        self._snapshot: dict = {"available": False, "error": "not collected yet", "error_kind": None, "containers": []}

    def collect(self, now: float) -> list[Point]:
        try:
            containers = list_containers(self.socket_path)
        except DockerUnavailable as error:
            self._record_availability(False, str(error))
            self._snapshot = {"available": False, "error": str(error), "error_kind": "docker_unavailable", "containers": []}
            return []
        self._record_availability(True)
        try:
            return self._collect_running(containers, now)
        except Exception as error:
            self._snapshot = {
                "available": False,
                "error": f"{type(error).__name__}: {error}",
                "error_kind": "collector_error",
                "containers": [],
            }
            raise

    def _collect_running(self, containers: list[ContainerInfo], now: float) -> list[Point]:
        points: list[Point] = []
        rows: list[dict] = []
        samples: dict[str, Sample] = {}
        for container in containers:
            row = {
                **container.model_dump(),
                "cpu_percent": None,
                "memory_bytes": None,
                "rx_bytes_per_s": None,
                "tx_bytes_per_s": None,
            }
            rows.append(row)
            if container.state != "running":
                continue
            sample = self._read_sample(container, now, row)
            if sample is not None:
                samples[container.id] = sample
            points.extend(self._points_for(container.name, now, row))
        self._previous = samples
        self._warned_missing_scope &= {container.id for container in containers}
        rows.sort(key=lambda row: (row["project"] or "", row["name"]))
        self._snapshot = {"available": True, "error": None, "error_kind": None, "containers": rows}
        return points

    def snapshot(self) -> dict:
        return {**self._snapshot, "containers": [dict(row) for row in self._snapshot["containers"]]}

    def _record_availability(self, available: bool, error: str | None = None) -> None:
        if available and self._available is False:
            logger.info("docker reachable again")
        elif not available and self._available is not False:
            logger.warning("docker unavailable: %s", error)
        self._available = available

    def _read_sample(self, container: ContainerInfo, now: float, row: dict) -> Sample | None:
        scope = self.cgroup_root / "system.slice" / f"docker-{container.id}.scope"
        try:
            cpu_usec = _read_cpu_usage_usec(scope)
            memory_bytes = _read_memory_bytes(scope)
            net = _read_net_totals(scope, self.proc_root) if _has_own_network(container.network_mode) else None
        except OSError as error:
            if not isinstance(error, FileNotFoundError) and error.errno != errno.ENODEV:
                raise
            self._report_missing_scope(container, scope)
            return None
        row["memory_bytes"] = memory_bytes
        previous = self._previous.get(container.id)
        if previous is not None:
            self._fill_rates(row, previous, now, cpu_usec, net)
        return now, cpu_usec, net

    def _report_missing_scope(self, container: ContainerInfo, scope: Path) -> None:
        first_sight = container.id not in self._previous and container.id not in self._warned_missing_scope
        if first_sight and not scope.is_dir():
            self._warned_missing_scope.add(container.id)
            logger.warning(
                "no cgroup at %s for running container %s; per-container metrics need cgroup v2 with the systemd cgroup driver",
                scope,
                container.name,
            )
        else:
            logger.debug("cgroup of %s vanished, skipping this sample", container.name)

    @staticmethod
    def _fill_rates(row: dict, previous: Sample, now: float, cpu_usec: int, net: tuple[int, int] | None) -> None:
        previous_now, previous_cpu_usec, previous_net = previous
        elapsed = now - previous_now
        cpu_per_second = _rate(cpu_usec, previous_cpu_usec, elapsed)
        if cpu_per_second is not None:
            row["cpu_percent"] = 100 * cpu_per_second / MICROSECONDS_PER_SECOND
        if net is not None and previous_net is not None:
            row["rx_bytes_per_s"] = _rate(net[0], previous_net[0], elapsed)
            row["tx_bytes_per_s"] = _rate(net[1], previous_net[1], elapsed)

    @staticmethod
    def _points_for(name: str, now: float, row: dict) -> list[Point]:
        fields = {
            "cpu.percent": row["cpu_percent"],
            "memory.bytes": row["memory_bytes"],
            "net.rx_bytes_per_s": row["rx_bytes_per_s"],
            "net.tx_bytes_per_s": row["tx_bytes_per_s"],
        }
        return [Point(f"container:{name}:{suffix}", now, value) for suffix, value in fields.items() if value is not None]
