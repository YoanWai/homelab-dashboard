import { expect, test } from "vitest";
import {
  containerSeries,
  formatUptime,
  groupContainers,
  satelliteGlow,
  satelliteRadius,
  sparklinePath,
  stateTone,
  type ContainerRow,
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
    cpu_percent: null,
    memory_bytes: null,
    rx_bytes_per_s: null,
    tx_bytes_per_s: null,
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
