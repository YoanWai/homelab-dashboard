import type { Point } from "@/lib/points";

export const SERIES = {
  cpu: "server.cpu.percent",
  memoryUsed: "server.memory.used_bytes",
  memoryTotal: "server.memory.total_bytes",
  swap: "server.swap.used_bytes",
  disk: "server.disk.root.used_percent",
  receive: "server.net.rx_bytes_per_s",
  transmit: "server.net.tx_bytes_per_s",
  load: "server.load.1m",
  memoryPressure: "server.pressure.memory.some_avg10",
  temperature: "server.temperature.celsius",
  battery: "server.battery.percent",
} as const;

export type SeriesData = Record<string, Point[]>;

export type CardSpec = {
  plugin: string;
  type: string;
  title: string;
  series: string[];
};

export function latestValue(points: Point[] | undefined): number | undefined {
  return points?.length ? points[points.length - 1][1] : undefined;
}

export async function fetchSeriesWindow(
  baseUrl: string,
  names: string[],
  windowSeconds: number,
  init?: RequestInit,
  newestServerTimestamp = -Infinity,
): Promise<SeriesData> {
  // max with the client clock still covers an outage gap, where the newest known point is stale
  const end = Math.floor(Math.max(newestServerTimestamp, Date.now() / 1000)) + 60;
  const entries = await Promise.all(
    names.map(async (name) => {
      const query = new URLSearchParams({
        name,
        // the server picks 1-minute points only when end - start <= 86400
        start: String(end - windowSeconds),
        end: String(end),
      });
      const response = await fetch(`${baseUrl}/api/series?${query}`, init);
      if (!response.ok) {
        throw new Error(`series ${name} responded ${response.status}`);
      }
      const body: { points: Point[] } = await response.json();
      return [name, body.points] as const;
    }),
  );
  return Object.fromEntries(entries);
}
