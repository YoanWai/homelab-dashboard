import { describe, expect, it } from "vitest";
import {
  Channel,
  INITIAL_STATE,
  WatchState,
  channelsDue,
  decide,
  nextRetryAtMs,
  recordAttempt,
  retryDelayMs,
} from "../src/watch";

const GRACE = 180;
const NOW = 1_000_000;
const BOTH: Channel[] = ["email", "ntfy"];
const EMAIL_ONLY: Channel[] = ["email"];
const up: WatchState = { ...INITIAL_STATE, status: "up", lastPingMs: NOW };
const down: WatchState = { ...INITIAL_STATE, status: "down", lastPingMs: NOW, lastDelivered: "down" };
const sentAll = (channels: Channel[]) => ({ sent: channels, failed: {} });

describe("decide ping", () => {
  it("first ping goes up without a push and arms the alarm", () => {
    const decision = decide(INITIAL_STATE, "ping", NOW, GRACE);
    expect(decision.newState).toEqual({ ...INITIAL_STATE, status: "up", lastPingMs: NOW });
    expect(decision.push).toBeUndefined();
    expect(decision.alarmAtMs).toBe(NOW + GRACE * 1000);
  });

  it("a ping after a delivered down sends exactly one up", () => {
    const decision = decide(down, "ping", NOW + 500_000, GRACE);
    expect(decision.push).toBe("up");
    expect(decision.newState.status).toBe("up");
    const afterDelivery = recordAttempt(decision.newState, "up", sentAll(EMAIL_ONLY), EMAIL_ONLY);
    expect(afterDelivery.pendingPush).toBeNull();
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
    const pending: WatchState = { ...up, pendingPush: "up" };
    const decision = decide(pending, "ping", NOW + 60_000, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.newState.pendingPush).toBe("up");
    expect(decision.alarmAtMs).toBe(NOW + 120_000);
    const retry = decide(decision.newState, "alarm", NOW + 120_000, GRACE);
    expect(retry.push).toBe("up");
    expect(recordAttempt(retry.newState, "up", sentAll(EMAIL_ONLY), EMAIL_ONLY).pendingPush).toBeNull();
  });

  it("a ping before a down reached any channel cancels it without an up", () => {
    const pending: WatchState = { ...up, status: "down", pendingPush: "down" };
    const decision = decide(pending, "ping", NOW + 300_000, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.newState).toEqual({ ...INITIAL_STATE, status: "up", lastPingMs: NOW + 300_000 });
  });

  it("a ping after a down reached only one channel still sends up", () => {
    const partial = recordAttempt(
      { ...up, status: "down", pendingPush: "down" },
      "down",
      { sent: ["email"], failed: { ntfy: NOW + 60_000 } },
      BOTH,
    );
    expect(partial.pendingPush).toBe("down");
    const decision = decide(partial, "ping", NOW + 300_000, GRACE);
    expect(decision.push).toBe("up");
    expect(decision.newState.sentVia).toEqual([]);
    expect(decision.newState.retryAtMs).toEqual({});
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

  it("an up stuck on a failing channel does not hide the next outage", () => {
    const stuck: WatchState = { ...up, pendingPush: "up", sentVia: ["email"], lastDelivered: "up" };
    const decision = decide(stuck, "alarm", NOW + GRACE * 1000, GRACE);
    expect(decision.push).toBe("down");
    expect(decision.newState).toMatchObject({ status: "down", pendingPush: "down", sentVia: [] });
  });

  it("does nothing before the first ping", () => {
    const decision = decide(INITIAL_STATE, "alarm", NOW, GRACE);
    expect(decision.push).toBeUndefined();
    expect(decision.newState).toEqual(INITIAL_STATE);
  });
});

describe("recordAttempt", () => {
  const pendingDown: WatchState = { ...up, status: "down", pendingPush: "down" };

  it("keeps the push pending for the channel that failed and never resends the one that worked", () => {
    const state = recordAttempt(pendingDown, "down", { sent: ["email"], failed: { ntfy: NOW + 300_000 } }, BOTH);
    expect(state.pendingPush).toBe("down");
    expect(state.lastDelivered).toBe("down");
    expect(channelsDue(state, BOTH, NOW + 60_000)).toEqual([]);
    expect(channelsDue(state, BOTH, NOW + 300_000)).toEqual(["ntfy"]);
    expect(nextRetryAtMs(state, BOTH, NOW)).toBe(NOW + 300_000);
    const done = recordAttempt(state, "down", sentAll(["ntfy"]), BOTH);
    expect(done.pendingPush).toBeNull();
    expect(nextRetryAtMs(done, BOTH, NOW)).toBeUndefined();
  });

  it("a failure on every channel leaves the last delivered push unchanged", () => {
    const state = recordAttempt(pendingDown, "down", { sent: [], failed: { email: NOW + 60_000 } }, EMAIL_ONLY);
    expect(state.lastDelivered).toBeNull();
    expect(state.pendingPush).toBe("down");
  });

  it("a down delivered after a ping already arrived queues the back up", () => {
    const pingedWhileSending = decide(pendingDown, "ping", NOW + 200_000, GRACE).newState;
    expect(pingedWhileSending.pendingPush).toBeNull();
    const state = recordAttempt(pingedWhileSending, "down", sentAll(EMAIL_ONLY), EMAIL_ONLY);
    expect(state.lastDelivered).toBe("down");
    expect(state.pendingPush).toBe("up");
    expect(nextRetryAtMs(state, EMAIL_ONLY, NOW)).toBe(NOW);
  });
});

describe("retryDelayMs", () => {
  it("waits at least 60 s, honours Retry-After and caps at 10 min", () => {
    expect(retryDelayMs(null)).toBe(60_000);
    expect(retryDelayMs(5)).toBe(60_000);
    expect(retryDelayMs(240)).toBe(240_000);
    expect(retryDelayMs(3600)).toBe(600_000);
  });
});
