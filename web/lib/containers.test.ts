import { expect, test } from "vitest";
import {
  changesHeadline,
  containerSeries,
  eventView,
  formatUptime,
  groupContainers,
  isLoopbackHost,
  memoryTotal,
  parseContainerSeries,
  portHref,
  pruneContainerSeries,
  retainPresent,
  seriesWindowSeconds,
  satelliteGlow,
  satelliteRadius,
  sharedNetworkLabel,
  unavailableHeadline,
  sparklinePath,
  splitColumns,
  stateTone,
  timelineOffset,
  type ContainerEvent,
  type ContainerRow,
  type PortBinding,
} from "./containers";

function row(name: string, overrides: Partial<ContainerRow> = {}): ContainerRow {
  return {
    id: name,
    name,
    image: "img",
    state: "running",
    status: "Up 2 hours",
    project: null,
    created: 0,
    network_mode: "bridge",
    cpu_percent: null,
    memory_bytes: null,
    rx_bytes_per_s: null,
    tx_bytes_per_s: null,
    ports: [],
    extra_ports: [],
    description: null,
    project_description: null,
    ...overrides,
  };
}

test("builds the four series names and they survive a query string round trip", () => {
  const series = containerSeries("media.jelly-fin_1");
  expect(series).toEqual({
    cpu: "container:media.jelly-fin_1:cpu.percent",
    memory: "container:media.jelly-fin_1:memory.bytes",
    receive: "container:media.jelly-fin_1:net.rx_bytes_per_s",
    transmit: "container:media.jelly-fin_1:net.tx_bytes_per_s",
  });
  const query = new URLSearchParams(Object.values(series).map((name) => ["names", name]));
  expect(new URLSearchParams(query.toString()).getAll("names")).toEqual(Object.values(series));
});

test("groups by project, sorts running by the chosen metric and sinks stopped rows", () => {
  const rows = [
    row("web", { project: "site", cpu_percent: 5, memory_bytes: 900 }),
    row("db", { project: "site", cpu_percent: 40, memory_bytes: 100 }),
    row("old", { project: "site", state: "exited" }),
    row("cache", { project: "site", cpu_percent: null, memory_bytes: 50 }),
    row("lonely", { cpu_percent: 1 }),
    row("gone", { project: "archive", state: "exited" }),
    row("proxy", { project: "edge", cpu_percent: 2 }),
  ];
  const byCpu = groupContainers(rows, "cpu");
  expect(byCpu.map((group) => group.project)).toEqual(["edge", "site", null, "archive"]);
  expect(byCpu[1].rows.map((entry) => entry.name)).toEqual(["db", "web", "cache", "old"]);
  const byMemory = groupContainers(rows, "memory");
  expect(byMemory[1].rows.map((entry) => entry.name)).toEqual(["web", "db", "cache", "old"]);
});

test("sorting prefers live values over the snapshot when given", () => {
  const rows = [row("a", { cpu_percent: 50 }), row("b", { cpu_percent: 10 })];
  const live = (entry: ContainerRow) => (entry.name === "b" ? 90 : undefined);
  expect(groupContainers(rows, "cpu", live)[0].rows.map((entry) => entry.name)).toEqual(["b", "a"]);
});

test("writes uptime in words", () => {
  expect(formatUptime(30)).toBe("Up less than a minute");
  expect(formatUptime(60)).toBe("Up 1 minute");
  expect(formatUptime(45 * 60)).toBe("Up 45 minutes");
  expect(formatUptime(3600 + 120)).toBe("Up 1 hour 2 minutes");
  expect(formatUptime(2 * 3600)).toBe("Up 2 hours");
  expect(formatUptime(86400)).toBe("Up 1 day");
  expect(formatUptime(3 * 86400 + 4 * 3600 + 59 * 60)).toBe("Up 3 days 4 hours");
});

test("draws a sparkline across the box with zero at the bottom", () => {
  expect(sparklinePath([], 100, 20, 1)).toBe("");
  expect(sparklinePath([[10, 5]], 100, 20, 1)).toBe("");
  expect(sparklinePath([[10, 0], [20, 10], [30, 5]], 100, 20, 1)).toBe("M0 20 L50 0 L100 10");
  expect(sparklinePath([[10, 0], [20, 1]], 100, 20, 4)).toBe("M0 20 L100 15");
  expect(sparklinePath([[10, 100], [20, 110], [30, 120]], 100, 20, 1, true)).toBe("M0 13.3 L50 6.7 L100 0");
});

test("tones a container by state and health", () => {
  expect(stateTone(row("a"))).toBe("running");
  expect(stateTone(row("a", { status: "Up 3 hours (unhealthy)" }))).toBe("alarm");
  expect(stateTone(row("a", { state: "restarting" }))).toBe("warning");
  expect(stateTone(row("a", { state: "paused" }))).toBe("warning");
  expect(stateTone(row("a", { state: "dead" }))).toBe("alarm");
  expect(stateTone(row("a", { state: "exited" }))).toBe("stopped");
});

test("sizes satellites by memory share and lights them by cpu", () => {
  expect(satelliteRadius(undefined, 100)).toBe(3);
  expect(satelliteRadius(100, 100)).toBe(11);
  expect(satelliteRadius(25, 100)).toBe(7);
  expect(satelliteGlow(undefined)).toBe(0.15);
  expect(satelliteGlow(0)).toBe(0.15);
  expect(satelliteGlow(250)).toBe(1);
});

test("parses the container out of a series name, dots and dashes included", () => {
  expect(parseContainerSeries("container:media.jelly-fin_1:net.rx_bytes_per_s")).toBe("media.jelly-fin_1");
  expect(parseContainerSeries(containerSeries("app.web").cpu)).toBe("app.web");
  expect(parseContainerSeries("server.cpu.percent")).toBeNull();
  expect(parseContainerSeries("container:broken")).toBeNull();
});

test("keeps the chart window for host and expanded containers and 15 minutes for the rest", () => {
  const expanded = new Set(["db"]);
  expect(seriesWindowSeconds("server.cpu.percent", 86400, expanded)).toBe(86400);
  expect(seriesWindowSeconds(containerSeries("db").memory, 86400, expanded)).toBe(86400);
  expect(seriesWindowSeconds(containerSeries("web").cpu, 86400, expanded)).toBe(900);
  expect(seriesWindowSeconds(containerSeries("web").cpu, 600, expanded)).toBe(600);
});

test("prunes series of removed containers and empty series, and keeps the object when nothing changes", () => {
  const data = {
    "server.cpu.percent": [[1, 2]] as [number, number][],
    "server.battery.percent": [] as [number, number][],
    [containerSeries("web").cpu]: [[1, 2]] as [number, number][],
    [containerSeries("gone").cpu]: [[1, 2]] as [number, number][],
  };
  expect(Object.keys(pruneContainerSeries(data, new Set(["web"])))).toEqual(["server.cpu.percent", containerSeries("web").cpu]);
  const clean = { "server.cpu.percent": [[1, 2]] as [number, number][] };
  expect(pruneContainerSeries(clean, new Set())).toBe(clean);
});

test("drops expanded containers that disappeared and keeps the set when all remain", () => {
  const expanded = new Set(["web", "gone"]);
  expect([...retainPresent(expanded, new Set(["web", "db"]))]).toEqual(["web"]);
  expect(retainPresent(expanded, new Set(["web", "gone"]))).toBe(expanded);
});

test("labels containers that use the host or another container's network", () => {
  expect(sharedNetworkLabel(row("a", { network_mode: "host" }))).toBe("Host network");
  expect(sharedNetworkLabel(row("a", { network_mode: "container:abc123" }))).toBe("Shared network");
  expect(sharedNetworkLabel(row("a", { network_mode: "service:vpn" }))).toBe("Shared network");
  expect(sharedNetworkLabel(row("a", { network_mode: "bridge" }))).toBeNull();
  expect(sharedNetworkLabel(row("a", { network_mode: "demo_default" }))).toBeNull();
});

test("names the failure: Docker unreachable only for a Docker error", () => {
  const down = { available: false, containers: [] };
  expect(unavailableHeadline({ ...down, error: "proxy down", error_kind: "docker_unavailable" })).toBe("Docker not reachable");
  expect(unavailableHeadline({ ...down, error: "ValueError: bad", error_kind: "collector_error" })).toBe(
    "Container metrics failed: ValueError: bad",
  );
  expect(unavailableHeadline({ ...down, error: "not collected yet", error_kind: null })).toBe("Waiting for the first container reading");
});

const port = (ip: string, overrides: Partial<PortBinding> = {}): PortBinding => ({ private: 80, public: 8080, ip, type: "tcp", ...overrides });

test("links ports published on every interface to the page host", () => {
  expect(portHref(port("0.0.0.0"), "homelab.lan")).toBe("http://homelab.lan:8080");
  expect(portHref(port("::"), "192.168.1.20")).toBe("http://192.168.1.20:8080");
  expect(portHref(port("0.0.0.0"), "[fd00::1]")).toBe("http://[fd00::1]:8080");
});

test("links loopback ports only when the page itself is on loopback", () => {
  expect(portHref(port("127.0.0.1"), "homelab.lan")).toBeNull();
  expect(portHref(port("127.0.0.1"), "localhost")).toBe("http://localhost:8080");
  expect(portHref(port("::1"), "127.0.0.1")).toBe("http://127.0.0.1:8080");
  expect(portHref(port("127.0.0.1"), "[::1]")).toBe("http://[::1]:8080");
});

test("never links udp ports or ports bound to one specific address", () => {
  expect(portHref(port("0.0.0.0", { type: "udp" }), "homelab.lan")).toBeNull();
  expect(portHref(port("192.168.1.20"), "192.168.1.20")).toBeNull();
});

test("knows loopback host names", () => {
  expect(["localhost", "127.0.0.1", "127.8.0.3", "[::1]"].map(isLoopbackHost)).toEqual([true, true, true, true]);
  expect(["homelab.lan", "10.0.0.1", "127.example.com", "localhost.evil.com"].map(isLoopbackHost)).toEqual([false, false, false, false]);
});

test("sums project memory from running rows and says nothing when none is known", () => {
  const rows = [row("a", { memory_bytes: 100 }), row("b", { memory_bytes: 50 }), row("c", { state: "exited", memory_bytes: 999 })];
  expect(memoryTotal(rows, (item) => item.memory_bytes ?? undefined)).toBe(150);
  expect(memoryTotal(rows, (item) => (item.name === "a" ? 400 : item.memory_bytes ?? undefined))).toBe(450);
  expect(memoryTotal([row("d")], () => undefined)).toBeUndefined();
});

const event = (overrides: Partial<ContainerEvent>): ContainerEvent => ({
  ts: 1000,
  container_id: "id",
  name: "web",
  event: "started",
  exit_code: null,
  ...overrides,
});

test("words each change and highlights failed exits", () => {
  expect(eventView(event({ event: "started" }))).toEqual({ label: "Started", tone: "running", exit: null });
  expect(eventView(event({ event: "stopped", exit_code: 0 }))).toEqual({ label: "Stopped", tone: "stopped", exit: { text: "exit 0", failed: false } });
  expect(eventView(event({ event: "stopped", exit_code: 137 }))).toEqual({ label: "Stopped", tone: "alarm", exit: { text: "exit 137", failed: true } });
  expect(eventView(event({ event: "stopped" }))).toEqual({ label: "Stopped", tone: "stopped", exit: null });
  expect(eventView(event({ event: "restarted" })).tone).toBe("warning");
  expect(eventView(event({ event: "removed" })).label).toBe("Removed");
  expect(eventView(event({ event: "created" })).label).toBe("Created");
});

test("places a change on the 24 hour track, newest at the right edge, clamped", () => {
  expect(timelineOffset(1000, 1000, 86400)).toBe(1);
  expect(timelineOffset(1000 - 43200, 1000, 86400)).toBe(0.5);
  expect(timelineOffset(1000 - 99999, 1000, 86400)).toBe(0);
  expect(timelineOffset(1010, 1000, 86400)).toBe(1);
});

test("changesHeadline names the cap instead of a 24 hour count when the list is full", () => {
  expect(changesHeadline(1)).toBe("1 change in the last 24 hours");
  expect(changesHeadline(499)).toBe("499 changes in the last 24 hours");
  expect(changesHeadline(500)).toBe("Latest 500 changes");
});

test("container groups split into two columns of about equal length, with trailing groups evening them out", () => {
  const group = (project: string, count: number) => ({ project, rows: Array.from({ length: count }, () => ({}) as ContainerRow) });
  const sizes = (counts: number[]) => splitColumns(counts.map((count, index) => group(String(index), count))).map((column) => column.length);
  expect(sizes([3, 2, 1, 4, 8, 1, 1])).toEqual([4, 3]);
  expect(sizes([3, 2, 1, 4, 1, 10, 1, 1, 1])).toEqual([6, 3]);
  expect(sizes([2, 2])).toEqual([1, 1]);
  expect(splitColumns([3, 3, 3].map((count, index) => group(String(index), count)), 4).map((column) => column.length)).toEqual([1, 2]);
  expect(sizes([5])).toEqual([1]);
  expect(sizes([])).toEqual([0]);
});
