export type Push = "up" | "down";
export type Channel = "email" | "ntfy";

export interface WatchState {
  status: "new" | "up" | "down";
  lastPingMs: number | null;
  pendingPush: Push | null;
  sentVia: Channel[];
  retryAtMs: Partial<Record<Channel, number>>;
  lastDelivered: Push | null;
}

export interface Decision {
  newState: WatchState;
  push?: Push;
  alarmAtMs?: number;
}

export const RETRY_MS = 60_000;
export const MAX_RETRY_MS = 600_000;

export const INITIAL_STATE: WatchState = {
  status: "new",
  lastPingMs: null,
  pendingPush: null,
  sentVia: [],
  retryAtMs: {},
  lastDelivered: null,
};

function withPending(state: WatchState, push: Push | null): WatchState {
  return { ...state, pendingPush: push, sentVia: [], retryAtMs: {} };
}

export function decide(
  state: WatchState,
  event: "ping" | "alarm",
  nowMs: number,
  graceSeconds: number,
): Decision {
  const graceMs = graceSeconds * 1000;

  if (event === "ping") {
    const wasDown = state.status === "down";
    const upStillPending = state.pendingPush === "up";
    const pinged = { ...state, status: "up" as const, lastPingMs: nowMs };
    if (wasDown) {
      const cameBack = state.lastDelivered === "down";
      return {
        newState: withPending(pinged, cameBack ? "up" : null),
        push: cameBack ? "up" : undefined,
        alarmAtMs: nowMs + graceMs,
      };
    }
    const alarmAtMs = nowMs + (upStillPending ? Math.min(graceMs, RETRY_MS) : graceMs);
    return { newState: pinged, alarmAtMs };
  }

  const deadlineMs = (state.lastPingMs ?? nowMs) + graceMs;
  if (state.status === "up" && nowMs >= deadlineMs) {
    return { newState: withPending({ ...state, status: "down" }, "down"), push: "down" };
  }
  if (state.pendingPush !== null) {
    return {
      newState: state,
      push: state.pendingPush,
      alarmAtMs: state.status === "up" ? deadlineMs : undefined,
    };
  }
  if (state.status !== "up") {
    return { newState: state };
  }
  return { newState: state, alarmAtMs: deadlineMs };
}

export function channelsDue(state: WatchState, enabled: Channel[], nowMs: number): Channel[] {
  return enabled.filter((channel) => !state.sentVia.includes(channel) && (state.retryAtMs[channel] ?? 0) <= nowMs);
}

export function retryDelayMs(retryAfterSeconds: number | null): number {
  if (retryAfterSeconds === null || !Number.isFinite(retryAfterSeconds)) {
    return RETRY_MS;
  }
  return Math.min(Math.max(RETRY_MS, retryAfterSeconds * 1000), MAX_RETRY_MS);
}

export interface Attempt {
  sent: Channel[];
  failed: Partial<Record<Channel, number>>;
}

export function recordAttempt(state: WatchState, push: Push, attempt: Attempt, enabled: Channel[]): WatchState {
  const lastDelivered = attempt.sent.length > 0 ? push : state.lastDelivered;
  if (state.pendingPush !== push) {
    const downReachedOwnerAfterReturn = push === "down" && attempt.sent.length > 0 && state.status === "up";
    if (downReachedOwnerAfterReturn && state.pendingPush === null) {
      return withPending({ ...state, lastDelivered }, "up");
    }
    return { ...state, lastDelivered };
  }
  const sentVia = [...new Set([...state.sentVia, ...attempt.sent])];
  if (enabled.every((channel) => sentVia.includes(channel))) {
    return withPending({ ...state, lastDelivered }, null);
  }
  return { ...state, lastDelivered, sentVia, retryAtMs: { ...state.retryAtMs, ...attempt.failed } };
}

export function nextRetryAtMs(state: WatchState, enabled: Channel[], nowMs: number): number | undefined {
  if (state.pendingPush === null) {
    return undefined;
  }
  const waiting = enabled.filter((channel) => !state.sentVia.includes(channel));
  if (waiting.length === 0) {
    return undefined;
  }
  return Math.min(...waiting.map((channel) => state.retryAtMs[channel] ?? nowMs));
}
