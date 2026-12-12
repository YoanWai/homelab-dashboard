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
  cpu_percent: number | null;
  memory_bytes: number | null;
  rx_bytes_per_s: number | null;
  tx_bytes_per_s: number | null;
};

export type ContainersSnapshot = {
  available: boolean;
  error: string | null;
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

export const isRunning = (row: ContainerRow) => row.state === "running";

const snapshotValue = (row: ContainerRow, key: SortKey) => (key === "cpu" ? row.cpu_percent : row.memory_bytes);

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
