import logging
import os
from pathlib import Path

from dashboard.plugins.base import CardSpec
from dashboard.points import Point

EXCLUDED_INTERFACE_PREFIXES = ("docker", "veth", "br-", "incusbr")
EXCLUDED_BLOCK_PREFIXES = ("loop", "ram", "zram", "dm-")
KIBIBYTE = 1024
SECTOR_BYTES = 512

logger = logging.getLogger(__name__)


def _meminfo_kib(proc_root: Path) -> dict[str, int]:
    values = {}
    for line in (proc_root / "meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        values[key] = int(rest.split()[0])
    return values


def _cpu_totals(proc_root: Path) -> tuple[int, int]:
    first_line = (proc_root / "stat").read_text().splitlines()[0]
    fields = [int(field) for field in first_line.split()[1:9]]
    idle_total = fields[3] + fields[4]
    return sum(fields), idle_total


def _net_totals(proc_root: Path) -> tuple[int, int]:
    rx_total = tx_total = 0
    # /proc/net follows the reader's network namespace, PID 1's is the host's
    for line in (proc_root / "1" / "net" / "dev").read_text().splitlines()[2:]:
        interface, _, counters = line.partition(":")
        name = interface.strip()
        if name == "lo" or name.startswith(EXCLUDED_INTERFACE_PREFIXES):
            continue
        fields = counters.split()
        rx_total += int(fields[0])
        tx_total += int(fields[8])
    return rx_total, tx_total


def _disk_sector_totals(proc_root: Path, sys_root: Path) -> tuple[int, int] | None:
    path = proc_root / "diskstats"
    if not path.exists():
        return None
    read_total = write_total = 0
    for line in path.read_text().splitlines():
        fields = line.split()
        name = fields[2]
        if name.startswith(EXCLUDED_BLOCK_PREFIXES) or not (sys_root / "block" / name).exists():
            continue
        read_total += int(fields[5])
        write_total += int(fields[9])
    return read_total, write_total


def _uptime_seconds(proc_root: Path) -> float:
    return float((proc_root / "uptime").read_text().split()[0])


def _pressure_some_avg10(proc_root: Path) -> float | None:
    path = proc_root / "pressure" / "memory"
    if not path.exists():
        return None
    some_fields = path.read_text().splitlines()[0].split()
    return float(dict(field.split("=") for field in some_fields[1:])["avg10"])


def _max_temperature_celsius(sys_root: Path) -> float | None:
    paths = (sys_root / "class" / "thermal").glob("thermal_zone*/temp")
    millidegrees = []
    for path in paths:
        try:
            millidegrees.append(int(path.read_text()))
        except OSError:
            logger.warning("skipping unreadable thermal zone %s", path)
    return max(millidegrees) / 1000 if millidegrees else None


def _battery_percent(sys_root: Path) -> float | None:
    for path in sorted((sys_root / "class" / "power_supply").glob("BAT*/capacity")):
        try:
            return float(path.read_text())
        except OSError:
            logger.warning("skipping unreadable battery %s", path)
    return None


def _disk_used_percent(disk_root: Path) -> float:
    stats = os.statvfs(disk_root)
    used = stats.f_blocks - stats.f_bfree
    return 100 * used / (used + stats.f_bavail)


class ServerPlugin:
    name = "server"
    every_seconds = 10
    card = CardSpec(
        plugin="server",
        type="timeseries",
        title="Server",
        series=[
            "server.cpu.percent",
            "server.memory.used_bytes",
            "server.memory.total_bytes",
            "server.memory.available_percent",
            "server.swap.used_bytes",
            "server.swap.used_percent",
            "server.disk.root.used_percent",
            "server.net.rx_bytes_per_s",
            "server.net.tx_bytes_per_s",
            "server.disk.read_bytes_per_s",
            "server.disk.write_bytes_per_s",
            "server.uptime_seconds",
            "server.load.1m",
            "server.pressure.memory.some_avg10",
            "server.temperature.celsius",
            "server.battery.percent",
        ],
    )

    def __init__(self, proc_root: Path, sys_root: Path, disk_root: Path):
        self.proc_root = proc_root
        self.sys_root = sys_root
        self.disk_root = disk_root
        self._previous: tuple[float, tuple[int, int], tuple[int, int], tuple[int, int] | None] | None = None

    def collect(self, now: float) -> list[Point]:
        values: dict[str, float] = {}
        meminfo = _meminfo_kib(self.proc_root)
        values["server.memory.used_bytes"] = (meminfo["MemTotal"] - meminfo["MemAvailable"]) * KIBIBYTE
        values["server.memory.total_bytes"] = meminfo["MemTotal"] * KIBIBYTE
        values["server.swap.used_bytes"] = (meminfo["SwapTotal"] - meminfo["SwapFree"]) * KIBIBYTE
        values["server.memory.available_percent"] = 100 * meminfo["MemAvailable"] / meminfo["MemTotal"]
        if meminfo["SwapTotal"] > 0:
            values["server.swap.used_percent"] = 100 * (meminfo["SwapTotal"] - meminfo["SwapFree"]) / meminfo["SwapTotal"]
        values["server.disk.root.used_percent"] = _disk_used_percent(self.disk_root)
        values["server.uptime_seconds"] = _uptime_seconds(self.proc_root)
        values["server.load.1m"] = float((self.proc_root / "loadavg").read_text().split()[0])

        optional = {
            "server.pressure.memory.some_avg10": _pressure_some_avg10(self.proc_root),
            "server.temperature.celsius": _max_temperature_celsius(self.sys_root),
            "server.battery.percent": _battery_percent(self.sys_root),
        }
        values.update({series: value for series, value in optional.items() if value is not None})

        cpu = _cpu_totals(self.proc_root)
        net = _net_totals(self.proc_root)
        disk = _disk_sector_totals(self.proc_root, self.sys_root)
        if self._previous is not None:
            values.update(self._rates(now, cpu, net, disk))
        self._previous = (now, cpu, net, disk)
        return [Point(series, now, value) for series, value in values.items()]

    @staticmethod
    def _disk_counters(disk, previous_disk) -> tuple:
        if disk is None or previous_disk is None:
            return ()
        return (
            ("server.disk.read_bytes_per_s", disk[0] * SECTOR_BYTES, previous_disk[0] * SECTOR_BYTES),
            ("server.disk.write_bytes_per_s", disk[1] * SECTOR_BYTES, previous_disk[1] * SECTOR_BYTES),
        )

    def _rates(self, now: float, cpu: tuple[int, int], net: tuple[int, int], disk: tuple[int, int] | None) -> dict[str, float]:
        previous_now, previous_cpu, previous_net, previous_disk = self._previous
        rates: dict[str, float] = {}
        delta_total = cpu[0] - previous_cpu[0]
        delta_idle = cpu[1] - previous_cpu[1]
        if delta_total > 0:
            rates["server.cpu.percent"] = 100 * (1 - delta_idle / delta_total)
        elapsed = now - previous_now
        if elapsed > 0:
            for series, current, before in (
                ("server.net.rx_bytes_per_s", net[0], previous_net[0]),
                ("server.net.tx_bytes_per_s", net[1], previous_net[1]),
            ) + self._disk_counters(disk, previous_disk):
                if current >= before:
                    rates[series] = (current - before) / elapsed
        return rates
