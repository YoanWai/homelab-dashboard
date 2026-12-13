export type Severity = "warning" | "critical";

export type Alert = {
  key: string;
  severity: Severity;
  message: string;
  since: number;
  resolved_at: number | null;
};

export type WatchStatus = { configured: boolean; last_ok: number | null; last_error: string | null };

export type AlertsSnapshot = { silent: boolean; active: Alert[]; recent: Alert[]; watch: WatchStatus };

export type HeartbeatState = "new" | "up" | "late" | "down";

export type Heartbeat = {
  name: string;
  state: HeartbeatState;
  last_ping: number | null;
  period_seconds: number;
  grace_seconds: number;
  recent_intervals: number[];
};

export type Check = { key: string; ok: boolean; severity: Severity; message: string };

export type ChecksSnapshot = {
  configured: boolean;
  generated_at: number | null;
  stale: boolean;
  error: string | null;
  checks: Check[];
};

export const MASKED_PING_PATH = "/ping/••••••••";

export function sortActive(alerts: Alert[]): Alert[] {
  return [...alerts].sort((first, second) => {
    if (first.severity !== second.severity) return first.severity === "critical" ? -1 : 1;
    return second.since - first.since;
  });
}

export function worstSeverity(alerts: Alert[]): Severity | null {
  if (alerts.length === 0) return null;
  return alerts.some((item) => item.severity === "critical") ? "critical" : "warning";
}

export function formatAge(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  if (whole < 60) return `${whole} s`;
  if (whole < 120 * 60) return `${Math.floor(whole / 60)} min`;
  if (whole < 48 * 3600) return `${Math.floor(whole / 3600)} h`;
  return `${Math.floor(whole / 86400)} d`;
}

export function freshKeys(previous: Set<string>, active: Alert[]): string[] {
  return active.map((item) => item.key).filter((key) => !previous.has(key));
}

export function pingUrl(origin: string, path: string): string {
  return `${origin}${path}`;
}

export function intervalBars(intervals: number[], periodSeconds: number, graceSeconds: number) {
  const lateLimit = periodSeconds + graceSeconds;
  return intervals.map((seconds) => ({
    seconds,
    height: Math.min(1, seconds / lateLimit),
    tone: (seconds <= periodSeconds ? "up" : seconds <= lateLimit ? "late" : "down") as HeartbeatState,
  }));
}

export function watcherLine(watch: WatchStatus, nowSeconds: number): { tone: "ok" | "error" | "waiting"; text: string } | null {
  if (!watch.configured) return null;
  const lastSeen = watch.last_ok === null ? null : formatAge(nowSeconds - watch.last_ok);
  if (watch.last_error !== null) {
    const suffix = lastSeen === null ? "No success yet" : `Last success ${lastSeen} ago`;
    return { tone: "error", text: `Off-site watcher ping failing (${watch.last_error}). ${suffix}` };
  }
  if (lastSeen === null) return { tone: "waiting", text: "Waiting for the first off-site watcher ping" };
  return { tone: "ok", text: `Off-site watcher saw us ${lastSeen} ago` };
}
