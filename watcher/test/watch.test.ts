import { describe, expect, it } from "vitest";
import { INITIAL_STATE, WatchState, decide, delivered } from "../src/watch";

const GRACE = 180;
const NOW = 1_000_000;
const up: WatchState = { status: "up", lastPingMs: NOW, pendingPush: null };
const down: WatchState = { status: "down", lastPingMs: NOW, pendingPush: null };

describe("decide ping", () => {
  it("first ping goes up without a push and arms the alarm", () => {
    const decision = decide(INITIAL_STATE, "ping", NOW, GRACE);
    expect(decision.newState).toEqual({ status: "up", lastPingMs: NOW, pendingPush: null });
    expect(decision.push).toBeUndefined();
    expect(decision.alarmAtMs).toBe(NOW + GRACE * 1000);
  });

  it("a ping after down sends exactly one up", () => {
    const decision = decide(down, "ping", NOW + 500_000, GRACE);
    expect(decision.push).toBe("up");
    expect(decision.newState.status).toBe("up");
    const afterDelivery = delivered(decision.newState, "up");
    const repeat = decide(afterDelivery, "ping", NOW + 560_000, GRACE);
    expect(repeat.push).toBeUndefined();
  });

  it("repeated pings while up send nothing", () => {
    let state = up;
    for (let second = 1; second <= 5; second++) {
      const decision = decide(state, "ping", NOW + second * 60_000, GRACE);
      expect(decision.push).toBeUndefined();
      state = decision.newState;
    }
  });

  it("a pending up survives later pings and is sent once by the alarm", () => {
    const pending: WatchState = { status: "up", lastPingMs: NOW, pendingPush: "up" };
    const decision = decide(pending, "ping", NOW + 60_000, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.newState.pendingPush).toBe("up");
    expect(decision.alarmAtMs).toBe(NOW + 120_000);
    const retry = decide(decision.newState, "alarm", NOW + 120_000, GRACE);
    expect(retry.push).toBe("up");
    expect(delivered(retry.newState, "up").pendingPush).toBeNull();
  });

  it("a ping before an undelivered down push cancels it without an up", () => {
    const pending: WatchState = { status: "down", lastPingMs: NOW, pendingPush: "down" };
    const decision = decide(pending, "ping", NOW + 300_000, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.newState).toEqual({ status: "up", lastPingMs: NOW + 300_000, pendingPush: null });
  });
});

describe("decide alarm", () => {
  it("fires down once the grace has elapsed", () => {
    const decision = decide(up, "alarm", NOW + GRACE * 1000, GRACE);
    expect(decision.push).toBe("down");
    expect(decision.newState.status).toBe("down");
    expect(decision.newState.pendingPush).toBe("down");
  });

  it("re-arms for the deadline when the alarm is early", () => {
    const decision = decide(up, "alarm", NOW + 10_000, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.alarmAtMs).toBe(NOW + GRACE * 1000);
  });

  it("sends nothing when already down and delivered", () => {
    const decision = decide(down, "alarm", NOW + 900_000, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.alarmAtMs).toBeUndefined();
  });

  it("retries an undelivered push without losing state", () => {
    const failed = decide(up, "alarm", NOW + GRACE * 1000, GRACE).newState;
    const retry = decide(failed, "alarm", NOW + GRACE * 1000 + 60_000, GRACE);
    expect(retry.push).toBe("down");
    expect(retry.newState).toEqual(failed);
  });

  it("does nothing before the first ping", () => {
    const decision = decide(INITIAL_STATE, "alarm", NOW, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.newState).toEqual(INITIAL_STATE);
  });
});

describe("delivered", () => {
  it("clears only the push that was sent", () => {
    const state: WatchState = { status: "up", lastPingMs: NOW, pendingPush: "up" };
    expect(delivered(state, "down")).toEqual(state);
    expect(delivered(state, "up").pendingPush).toBeNull();
  });
});
