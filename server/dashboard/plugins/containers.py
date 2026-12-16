import errno
import logging
import re
import threading
import time
from pathlib import Path

from dashboard.docker_client import ContainerInfo, DockerUnavailable, list_containers
from dashboard.plugins.base import CardSpec
from dashboard.plugins.safe_file import FileContentError, clean_text, read_regular_file
from dashboard.points import Point
from dashboard.storage import Store

logger = logging.getLogger(__name__)

MICROSECONDS_PER_SECOND = 1_000_000

DESCRIPTIONS_REREAD_SECONDS = 60
DESCRIPTIONS_MAX_BYTES = 64 * 1024
DESCRIPTION_CHARS = 160
RESTART_MARGIN_SECONDS = 2
STOPPED_STATES = ("exited", "dead", "restarting")
IDLE_STATES = ("created", "exited", "dead", "restarting")
EXIT_CODE = re.compile(r"^(?:Exited|Restarting) \((-?\d+)\)")
MAX_EXTRA_PORTS = 20
YOUNG_UPTIME = re.compile(r"^Up (?:Less than a second|(\d+) seconds?)(?: |$)")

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


def _young_uptime_seconds(status: str) -> int | None:
    match = YOUNG_UPTIME.match(status)
    if match is None:
        return None
    return int(match.group(1) or 0)


def _parse_extra_ports(value: str, container_name: str, label: str, warned: set[str], container_id: str) -> list[int]:
    ports = []
    for part in value.split(","):
        part = part.strip()
        if part.isascii() and part.isdigit() and 0 < int(part) <= 65535:
            if int(part) not in ports and len(ports) < MAX_EXTRA_PORTS:
                ports.append(int(part))
        elif part and container_id not in warned:
            warned.add(container_id)
            logger.warning("label %s of container %s has an invalid port %r, skipped", label, container_name, part)
    return ports


class DescriptionsFile:
    def __init__(self, path: Path):
        self.path = path
        self._last_read = float("-inf")
        self._entries: dict[str, str] = {}
        self._logged_error: str | None = None

    def entries(self, now: float) -> dict[str, str]:
        if now - self._last_read >= DESCRIPTIONS_REREAD_SECONDS:
            self._last_read = now
            self._reload()
        return self._entries

    def _reload(self) -> None:
        try:
            text = read_regular_file(self.path, DESCRIPTIONS_MAX_BYTES).decode()
        except (OSError, FileContentError, UnicodeDecodeError) as error:
            description = str(error) if isinstance(error, FileContentError) else type(error).__name__
            if self._logged_error != description:
                logger.warning("container descriptions file %s unreadable: %s", self.path, description)
            self._logged_error = description
            return
        self._logged_error = None
        entries = {}
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split(None, 1)
            if len(parts) == 2:
                entries[parts[0]] = clean_text(parts[1], DESCRIPTION_CHARS)
        self._entries = entries


def _rate(current: int, before: int, elapsed: float) -> float | None:
    if elapsed <= 0 or current < before:
        return None
    return (current - before) / elapsed


class ContainersPlugin:
    name = "containers"
    every_seconds = 10
    card = CardSpec(plugin="containers", type="containers", title="Containers", series=[])

    def __init__(
        self,
        socket_path: Path,
        cgroup_root: Path,
        proc_root: Path,
        store: Store | None = None,
        port_label: str | None = None,
        descriptions_file: Path | None = None,
    ):
        self.store = store
        self.port_label = port_label
        self.descriptions = None if descriptions_file is None else DescriptionsFile(descriptions_file)
        self._last_seen: tuple[float, dict[str, ContainerInfo]] | None = None
        self._warned_label: set[str] = set()
        self.socket_path = socket_path
        self.cgroup_root = cgroup_root
        self.proc_root = proc_root
        self._collecting = threading.Lock()
        self._previous: dict[str, Sample] = {}
        self._warned_missing_scope: set[str] = set()
        self._available: bool | None = None
        self._snapshot: dict = {"available": False, "error": "not collected yet", "error_kind": None, "containers": []}

    def collect(self, now: float) -> list[Point]:
        with self._collecting:
            return self._collect(now)

    def _collect(self, now: float) -> list[Point]:
        try:
            containers = list_containers(self.socket_path, port_label=self.port_label)
            observed_at = time.time()
        except DockerUnavailable as error:
            self._record_availability(False, str(error))
            self._snapshot = {"available": False, "error": str(error), "error_kind": "docker_unavailable", "containers": []}
            return []
        self._record_availability(True)
        try:
            points = self._collect_running(containers, now)
            self._record_events(containers, now, observed_at)
            return points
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
        descriptions = {} if self.descriptions is None else self.descriptions.entries(now)
        for container in containers:
            row = {
                **container.model_dump(exclude={"labels"}),
                "extra_ports": self._extra_ports(container),
                "description": descriptions.get(container.name, descriptions.get(container.project)),
                "project_description": descriptions.get(container.project),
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
        current_ids = {container.id for container in containers}
        self._warned_missing_scope &= current_ids
        self._warned_label &= current_ids
        rows.sort(key=lambda row: (row["project"] or "", row["name"]))
        self._snapshot = {"available": True, "error": None, "error_kind": None, "containers": rows}
        return points

    def _extra_ports(self, container: ContainerInfo) -> list[int]:
        value = None if self.port_label is None else container.labels.get(self.port_label)
        if value is None:
            return []
        return _parse_extra_ports(value, container.name, self.port_label, self._warned_label, container.id)

    def _record_events(self, containers: list[ContainerInfo], now: float, observed_at: float) -> None:
        current = {container.id: container for container in containers}
        if self._last_seen is not None and self.store is not None:
            previous_now, previous = self._last_seen
            events = self._diff(previous, current, observed_at - previous_now)
            if events:
                try:
                    self.store.container_events_add([{**event, "ts": now} for event in events], now)
                except Exception:
                    logger.exception("could not store %d container events", len(events))
        self._last_seen = (observed_at, current)

    @staticmethod
    def _diff(previous: dict[str, ContainerInfo], current: dict[str, ContainerInfo], elapsed: float) -> list[dict]:
        def event(container: ContainerInfo, kind: str, exit_code: int | None = None) -> dict:
            return {"container_id": container.id, "name": container.name, "event": kind, "exit_code": exit_code}

        events = []
        for container in current.values():
            before = previous.get(container.id)
            if before is None:
                events.append(event(container, "created"))
                if container.state == "running":
                    events.append(event(container, "started"))
            elif before.state == "running" and container.state in STOPPED_STATES:
                match = EXIT_CODE.match(container.status)
                events.append(event(container, "stopped", int(match.group(1)) if match else None))
            elif before.state in IDLE_STATES and container.state == "running":
                events.append(event(container, "started"))
            elif before.state == "running" == container.state:
                uptime = _young_uptime_seconds(container.status)
                if uptime is not None and uptime + RESTART_MARGIN_SECONDS < elapsed:
                    events.append(event(container, "restarted"))
        events.extend(event(container, "removed") for container_id, container in previous.items() if container_id not in current)
        return events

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
