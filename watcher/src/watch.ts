export type Push = "up" | "down";

export interface WatchState {
  status: "new" | "up" | "down";
  lastPingMs: number | null;
  pendingPush: Push | null;
}

export interface Decision {
  newState: WatchState;
  push?: Push;
  alarmAtMs?: number;
}

export const INITIAL_STATE: WatchState = { status: "new", lastPingMs: null, pendingPush: null };

export function decide(
  state: WatchState,
  event: "ping" | "alarm",
  nowMs: number,
  graceSeconds: number,
): Decision {
  const graceMs = graceSeconds * 1000;

  if (event === "ping") {
    const cameBack = state.status === "down" && state.pendingPush === null;
    const newState: WatchState = {
      status: "up",
      lastPingMs: nowMs,
      pendingPush: cameBack ? "up" : null,
    };
    return { newState, push: cameBack ? "up" : undefined, alarmAtMs: nowMs + graceMs };
  }

  const deadlineMs = (state.lastPingMs ?? nowMs) + graceMs;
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
  if (nowMs < deadlineMs) {
    return { newState: state, alarmAtMs: deadlineMs };
  }
  return { newState: { ...state, status: "down", pendingPush: "down" }, push: "down" };
}

export function delivered(state: WatchState): WatchState {
  return { ...state, pendingPush: null };
}
