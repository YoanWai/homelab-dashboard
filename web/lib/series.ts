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
  diskRead: "server.disk.read_bytes_per_s",
  diskWrite: "server.disk.write_bytes_per_s",
  uptime: "server.uptime_seconds",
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

const MAX_BATCH_NAMES = 200;

export async function fetchSeriesWindow(
  baseUrl: string,
  names: string[],
  windowSeconds: number,
  init?: RequestInit,
  newestServerTimestamp = -Infinity,
): Promise<SeriesData> {
  // max with the client clock still covers an outage gap, where the newest known point is stale
  const end = Math.floor(Math.max(newestServerTimestamp, Date.now() / 1000)) + 60;
  const batches = [];
  for (let offset = 0; offset < names.length; offset += MAX_BATCH_NAMES) {
    batches.push(names.slice(offset, offset + MAX_BATCH_NAMES));
  }
  const responses = await Promise.all(
    batches.map(async (batch) => {
      const query = new URLSearchParams(batch.map((name) => ["names", name]));
      // the server picks 1-minute points only when end - start <= 86400
      query.set("start", String(end - windowSeconds));
      query.set("end", String(end));
      const response = await fetch(`${baseUrl}/api/series/batch?${query}`, init);
      if (!response.ok) {
        throw new Error(`series batch of ${batch.length} responded ${response.status}`);
      }
      const body: { series: SeriesData } = await response.json();
      return body.series;
    }),
  );
  return Object.assign({}, ...responses);
}
