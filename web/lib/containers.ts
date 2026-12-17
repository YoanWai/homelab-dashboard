import { PALETTE } from "./palette";
import type { Point } from "@/lib/points";

export type ContainerRow = {
  id: string;
  name: string;
  image: string;
  state: string;
  status: string;
  project: string | null;
  created: number;
  network_mode: string;
  cpu_percent: number | null;
  memory_bytes: number | null;
  rx_bytes_per_s: number | null;
  tx_bytes_per_s: number | null;
  ports: PortBinding[];
  extra_ports: number[];
  description: string | null;
  project_description: string | null;
};

export type PortBinding = { private: number; public: number; ip: string; type: string };

export type ContainerEventKind = "created" | "started" | "stopped" | "restarted" | "removed";

export type ContainerEvent = {
  ts: number;
  container_id: string;
  name: string;
  event: ContainerEventKind;
  exit_code: number | null;
};

export type ContainersSnapshot = {
  available: boolean;
  error: string | null;
  error_kind: "docker_unavailable" | "collector_error" | null;
  containers: ContainerRow[];
};

export type SortKey = "cpu" | "memory";
export type ContainerGroup = { project: string | null; rows: ContainerRow[] };
export type StateTone = "running" | "warning" | "alarm" | "stopped";

export function containerSeries(name: string) {
  return {
    cpu: `container:${name}:cpu.percent`,
    memory: `container:${name}:memory.bytes`,
    receive: `container:${name}:net.rx_bytes_per_s`,
    transmit: `container:${name}:net.tx_bytes_per_s`,
  };
}

export const SPARKLINE_SECONDS = 15 * 60;
const CONTAINER_PREFIX = "container:";

export function parseContainerSeries(seriesName: string): string | null {
  if (!seriesName.startsWith(CONTAINER_PREFIX)) return null;
  const rest = seriesName.slice(CONTAINER_PREFIX.length);
  const metricStart = rest.lastIndexOf(":");
  return metricStart > 0 ? rest.slice(0, metricStart) : null;
}

export function seriesWindowSeconds(seriesName: string, windowSeconds: number, expanded: Set<string>): number {
  const container = parseContainerSeries(seriesName);
  return container === null || expanded.has(container) ? windowSeconds : Math.min(SPARKLINE_SECONDS, windowSeconds);
}

export function pruneContainerSeries(data: Record<string, Point[]>, present: Set<string>): Record<string, Point[]> {
  const kept = Object.entries(data).filter(([name, points]) => {
    const container = parseContainerSeries(name);
    return points.length > 0 && (container === null || present.has(container));
  });
  return kept.length === Object.keys(data).length ? data : Object.fromEntries(kept);
}

export function retainPresent(expanded: Set<string>, present: Set<string>): Set<string> {
  const kept = [...expanded].filter((name) => present.has(name));
  return kept.length === expanded.size ? expanded : new Set(kept);
}

export function sharedNetworkLabel(row: ContainerRow): string | null {
  if (row.network_mode === "host") return "Host network";
  return /^(container|service):/.test(row.network_mode) ? "Shared network" : null;
}

export function unavailableHeadline(snapshot: ContainersSnapshot): string {
  if (snapshot.error_kind === "docker_unavailable") return "Docker not reachable";
  if (snapshot.error_kind === "collector_error") return `Container metrics failed: ${snapshot.error}`;
  return "Waiting for the first container reading";
}

export const isRunning = (row: ContainerRow) => row.state === "running";

const snapshotValue = (row: ContainerRow, key: SortKey) => (key === "cpu" ? row.cpu_percent : row.memory_bytes);

/** Splits the groups once into two columns of about equal length, in order apart from trailing groups that even them out, so nothing jumps when a row opens. */
export function splitColumns(groups: ContainerGroup[], leftExtraRows = 0): ContainerGroup[][] {
  const total = leftExtraRows + groups.reduce((sum, group) => sum + group.rows.length, 0);
  let before = leftExtraRows;
  const cut = groups.findIndex((group) => {
    const middle = before + group.rows.length / 2;
    before += group.rows.length;
    return middle > total / 2;
  });
  if (cut <= 0) return [groups];
  const [left, right] = [groups.slice(0, cut), groups.slice(cut)];
  const length = (column: ContainerGroup[]) => column.reduce((sum, group) => sum + group.rows.length, 0);
  while (right.length > 1 && leftExtraRows + length(left) + right[right.length - 1].rows.length < length(right)) left.push(right.pop()!);
  return [left, right];
}

export function groupContainers(
  rows: ContainerRow[],
  sortKey: SortKey,
  liveValue: (row: ContainerRow, key: SortKey) => number | undefined = () => undefined,
): ContainerGroup[] {
  const metric = (row: ContainerRow) => liveValue(row, sortKey) ?? snapshotValue(row, sortKey) ?? -Infinity;
  const byProject = new Map<string | null, ContainerRow[]>();
  for (const row of rows) byProject.set(row.project, [...(byProject.get(row.project) ?? []), row]);
  const groups = [...byProject].map(([project, members]) => ({
    project,
    rows: members.toSorted(
      (a, b) =>
        Number(isRunning(b)) - Number(isRunning(a)) ||
        (isRunning(a) ? metric(b) - metric(a) : 0) ||
        a.name.localeCompare(b.name),
    ),
  }));
  const hasRunning = (group: ContainerGroup) => group.rows.some(isRunning);
  return groups.toSorted(
    (a, b) =>
      Number(hasRunning(b)) - Number(hasRunning(a)) ||
      Number(a.project === null) - Number(b.project === null) ||
      (a.project ?? "").localeCompare(b.project ?? ""),
  );
}

const plural = (count: number, unit: string) => `${count} ${unit}${count === 1 ? "" : "s"}`;

export function formatUptime(seconds: number): string {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const [major, minor] = days
    ? [plural(days, "day"), hours && plural(hours, "hour")]
    : hours
      ? [plural(hours, "hour"), minutes && plural(minutes, "minute")]
      : [minutes && plural(minutes, "minute"), 0];
  if (!major) return "Up less than a minute";
  return minor ? `Up ${major} ${minor}` : `Up ${major}`;
}

export function sparklinePath(
  points: Point[],
  width: number,
  height: number,
  minimumMax: number,
  fromLowest = false,
): string {
  if (points.length < 2) return "";
  const first = points[0][0];
  const span = points[points.length - 1][0] - first || 1;
  const values = points.map(([, value]) => value);
  const highest = Math.max(...values);
  const bottom = fromLowest ? Math.max(0, Math.min(...values) - (highest - Math.min(...values)) * 0.5) : 0;
  const top = Math.max(bottom + minimumMax, highest);
  const round = (value: number) => Math.round(value * 10) / 10;
  return points
    .map(([timestamp, value], index) => {
      const x = round(((timestamp - first) / span) * width);
      const y = round(height - ((value - bottom) / (top - bottom)) * height);
      return `${index ? "L" : "M"}${x} ${y}`;
    })
    .join(" ");
}

export function stateTone(row: ContainerRow): StateTone {
  if (row.state === "dead" || row.status.includes("(unhealthy)")) return "alarm";
  if (row.state === "restarting" || row.state === "paused") return "warning";
  return isRunning(row) ? "running" : "stopped";
}

export function satelliteRadius(memoryBytes: number | undefined, largestMemoryBytes: number): number {
  if (!memoryBytes || !largestMemoryBytes) return 3;
  return 3 + 8 * Math.sqrt(Math.min(1, memoryBytes / largestMemoryBytes));
}

export function satelliteGlow(cpuPercent: number | undefined): number {
  return 0.15 + 0.85 * Math.min(1, Math.max(0, cpuPercent ?? 0) / 100);
}

const PROJECT_COLORS = [PALETTE.signal, PALETTE.jade, PALETTE.aurora, PALETTE.rose, PALETTE.ember, PALETTE.signalSoft];

export function projectColors(rows: ContainerRow[]): Map<string | null, string> {
  const projects = [...new Set(rows.map((row) => row.project))].filter((project) => project !== null).sort();
  const colors = new Map<string | null, string>([[null, PALETTE.mist]]);
  projects.forEach((project, index) => colors.set(project, PROJECT_COLORS[index % PROJECT_COLORS.length]));
  return colors;
}

const ANY_ADDRESS = new Set(["0.0.0.0", "::"]);
const LOOPBACK_ADDRESS = /^(127\.\d+\.\d+\.\d+|::1)$/;

export function isLoopbackHost(hostname: string): boolean {
  return hostname === "localhost" || hostname === "[::1]" || LOOPBACK_ADDRESS.test(hostname);
}

export function portHref(port: PortBinding, pageHostname: string): string | null {
  if (port.type !== "tcp") return null;
  const reachable = ANY_ADDRESS.has(port.ip) || (LOOPBACK_ADDRESS.test(port.ip) && isLoopbackHost(pageHostname));
  return reachable ? `http://${pageHostname}:${port.public}` : null;
}

export function memoryTotal(rows: ContainerRow[], memoryOf: (row: ContainerRow) => number | undefined): number | undefined {
  const known = rows.filter(isRunning).map(memoryOf).filter((value) => value !== undefined);
  return known.length === 0 ? undefined : known.reduce((sum, value) => sum + value, 0);
}

const EVENT_LABEL: Record<ContainerEventKind, string> = {
  created: "Created",
  started: "Started",
  stopped: "Stopped",
  restarted: "Restarted",
  removed: "Removed",
};

export function eventView(change: ContainerEvent): { label: string; tone: StateTone; exit: { text: string; failed: boolean } | null } {
  const exit = change.exit_code === null ? null : { text: `exit ${change.exit_code}`, failed: change.exit_code !== 0 };
  const tone: StateTone =
    exit?.failed ? "alarm" : change.event === "started" ? "running" : change.event === "restarted" ? "warning" : "stopped";
  return { label: EVENT_LABEL[change.event], tone, exit };
}

export function timelineOffset(timestamp: number, nowSeconds: number, windowSeconds: number): number {
  return Math.min(1, Math.max(0, 1 - (nowSeconds - timestamp) / windowSeconds));
}

export const EVENTS_API_CAP = 500;

export function changesHeadline(count: number): string {
  if (count >= EVENTS_API_CAP) return `Latest ${EVENTS_API_CAP} changes`;
  return `${count === 1 ? "1 change" : `${count} changes`} in the last 24 hours`;
}
