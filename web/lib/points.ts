export type Point = [number, number];
export type StreamRow = [string, number, number];

function isAppendable(current: Point[], incoming: Point[]): boolean {
  let previous = current.at(-1)?.[0] ?? -Infinity;
  for (const [timestamp] of incoming) {
    if (timestamp <= previous) return false;
    previous = timestamp;
  }
  return true;
}

export function mergePoints(
  current: Point[],
  incoming: Point[],
  windowSeconds: number,
  now: number,
): Point[] {
  const oldest = now - windowSeconds;
  if (isAppendable(current, incoming)) {
    const combined = incoming.length ? current.concat(incoming) : current;
    const start = combined.findIndex(([timestamp]) => timestamp >= oldest);
    if (start === 0) return combined;
    return start === -1 ? [] : combined.slice(start);
  }
  const byTimestamp = new Map<number, number>();
  for (const [timestamp, value] of current) byTimestamp.set(timestamp, value);
  for (const [timestamp, value] of incoming) byTimestamp.set(timestamp, value);
  return [...byTimestamp]
    .filter(([timestamp]) => timestamp >= oldest)
    .sort((a, b) => a[0] - b[0]);
}

export function groupRows(rows: StreamRow[]): Record<string, Point[]> {
  const bySeries: Record<string, Point[]> = {};
  for (const [name, timestamp, value] of rows) {
    (bySeries[name] ??= []).push([timestamp, value]);
  }
  return bySeries;
}

export function newestTimestamp(series: Record<string, Point[]>): number {
  return Math.max(...Object.values(series).map((points) => points.at(-1)?.[0] ?? -Infinity));
}

export function mergeSeries(
  current: Record<string, Point[]>,
  incoming: Record<string, Point[]>,
  windowSeconds: number,
  windowFor: (name: string) => number = () => windowSeconds,
): Record<string, Point[]> {
  const newest = Math.max(newestTimestamp(current), newestTimestamp(incoming));
  const names = new Set([...Object.keys(current), ...Object.keys(incoming)]);
  return Object.fromEntries(
    [...names].map((name) => [
      name,
      mergePoints(current[name] ?? [], incoming[name] ?? [], windowFor(name), newest),
    ]),
  );
}

export function dropReplaced(
  current: Record<string, Point[]>,
  history: Record<string, Point[]>,
  keepRecentSeconds: number,
): Record<string, Point[]> {
  const recentStart = newestTimestamp(current) - keepRecentSeconds;
  return Object.fromEntries(
    Object.entries(current).map(([name, points]) => {
      const replacedUntil = Math.min(history[name]?.at(-1)?.[0] ?? -Infinity, recentStart);
      return [name, points.filter(([timestamp]) => timestamp > replacedUntil)];
    }),
  );
}

export function alignSeries(
  seriesPoints: Point[][],
): [number[], ...(number | null)[][]] {
  const timestamps = [
    ...new Set(seriesPoints.flatMap((points) => points.map(([ts]) => ts))),
  ].sort((a, b) => a - b);
  const columns = seriesPoints.map((points) => {
    const byTimestamp = new Map(points);
    return timestamps.map((ts) => byTimestamp.get(ts) ?? null);
  });
  return [timestamps, ...columns];
}
