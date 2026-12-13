import { runInDurableObject } from "cloudflare:test";
import { env, exports } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const TOKEN = "test-token";
const worker = (path: string, method = "GET") =>
  exports.default.fetch(new Request(`https://watch.test${path}`, { method }));

beforeEach(() =>
  runInDurableObject(env.WATCH.getByName("watch"), async (_, state) => {
    await state.storage.deleteAlarm();
    await state.storage.deleteAll();
  }),
);
afterEach(() => vi.restoreAllMocks());

function recordChannels(ntfyResponses: Response[] = [], emailFailures = 0) {
  const ntfy: { title: string; authorization: string | null }[] = [];
  const email: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
    const headers = new Headers(init?.headers);
    ntfy.push({ title: headers.get("Title") ?? "", authorization: headers.get("Authorization") });
    return ntfyResponses.shift() ?? new Response("ok");
  });
  let emailFailuresLeft = emailFailures;
  vi.spyOn(env.EMAIL, "send").mockImplementation(async (message) => {
    if (emailFailuresLeft-- > 0) {
      throw new Error("email refused");
    }
    email.push("subject" in message ? message.subject : "");
    return { messageId: "test" };
  });
  vi.spyOn(console, "log").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
  return { ntfy, email };
}

async function goDown(offsetMs = 200_000) {
  const stub = env.WATCH.getByName("watch");
  await worker(`/ping/${TOKEN}`, "POST");
  const realNow = Date.now();
  vi.spyOn(Date, "now").mockReturnValue(realNow + offsetMs);
  await runInDurableObject(stub, (instance) => instance.alarm());
  return { stub, realNow };
}

describe("watcher worker", () => {
  it("rejects wrong tokens, wrong methods and unknown paths with a generic 404", async () => {
    expect((await worker("/ping/wrong", "POST")).status).toBe(404);
    expect((await worker(`/ping/${TOKEN}`, "GET")).status).toBe(404);
    expect((await worker(`/status/${TOKEN}/extra`)).status).toBe(404);
    expect((await worker("/")).status).toBe(404);
  });

  it("ping returns 204, status reports up, down then back up go out by email and ntfy", async () => {
    const sent = recordChannels();
    expect((await worker(`/ping/${TOKEN}`, "POST")).status).toBe(204);
    const status = await (await worker(`/status/${TOKEN}`)).json<{ state: string; grace_seconds: number }>();
    expect(status.state).toBe("up");
    expect(status.grace_seconds).toBe(180);

    await goDown();
    expect(sent.email).toEqual(["homelab is down"]);
    expect(sent.ntfy).toEqual([{ title: "homelab is down", authorization: "Bearer test-ntfy-token" }]);

    await worker(`/ping/${TOKEN}`, "POST");
    await worker(`/ping/${TOKEN}`, "POST");
    expect(sent.email).toEqual(["homelab is down", "homelab is back up"]);
    expect(sent.ntfy.map((push) => push.title)).toEqual(["homelab is down", "homelab is back up"]);
  });

  it("a failing email does not block ntfy and is retried alone on the next alarm", async () => {
    const sent = recordChannels([], 1);
    const { stub, realNow } = await goDown();
    expect(sent.email).toEqual([]);
    expect(sent.ntfy.length).toBe(1);
    expect(await runInDurableObject(stub, (_, state) => state.storage.getAlarm())).toBe(realNow + 260_000);
    vi.spyOn(Date, "now").mockReturnValue(realNow + 260_000);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(sent.email).toEqual(["homelab is down"]);
    expect(sent.ntfy.length).toBe(1);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(sent.email.length).toBe(1);
  });

  it("ntfy 429 waits for Retry-After before trying ntfy again", async () => {
    const limited = new Response("slow down", { status: 429, headers: { "Retry-After": "300" } });
    const sent = recordChannels([limited]);
    const { stub, realNow } = await goDown();
    expect(sent.email).toEqual(["homelab is down"]);
    const alarmAtMs = await runInDurableObject(stub, (_, state) => state.storage.getAlarm());
    expect(alarmAtMs).toBe(realNow + 200_000 + 300_000);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(sent.ntfy.length).toBe(1);
    vi.spyOn(Date, "now").mockReturnValue(realNow + 500_000);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(sent.ntfy.length).toBe(2);
    expect(sent.email).toEqual(["homelab is down"]);
  });
});
