import { runInDurableObject } from "cloudflare:test";
import { env, exports } from "cloudflare:workers";
import { afterEach, describe, expect, it, vi } from "vitest";

const TOKEN = "test-token";
const worker = (path: string, method = "GET") =>
  exports.default.fetch(new Request(`https://watch.test${path}`, { method }));

afterEach(() => vi.restoreAllMocks());

describe("watcher worker", () => {
  it("rejects wrong tokens, wrong methods and unknown paths with a generic 404", async () => {
    expect((await worker("/ping/wrong", "POST")).status).toBe(404);
    expect((await worker(`/ping/${TOKEN}`, "GET")).status).toBe(404);
    expect((await worker(`/status/${TOKEN}/extra`)).status).toBe(404);
    expect((await worker("/")).status).toBe(404);
  });

  it("ping returns 204, status reports up, and an alarm past grace pushes down then a ping pushes up", async () => {
    const pushes: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      pushes.push(new Headers(init?.headers).get("Title") ?? "");
      return new Response("ok");
    });

    expect((await worker(`/ping/${TOKEN}`, "POST")).status).toBe(204);
    const status = await (await worker(`/status/${TOKEN}`)).json<{ state: string; grace_seconds: number }>();
    expect(status.state).toBe("up");
    expect(status.grace_seconds).toBe(180);

    const stub = env.WATCH.getByName("watch");
    const realNow = Date.now();
    vi.spyOn(Date, "now").mockReturnValue(realNow + 200_000);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(pushes).toEqual(["homelab is down"]);

    await worker(`/ping/${TOKEN}`, "POST");
    await worker(`/ping/${TOKEN}`, "POST");
    expect(pushes).toEqual(["homelab is down", "homelab is back up"]);
  });

  it("keeps the down push pending when ntfy fails and retries on the next alarm", async () => {
    const calls: number[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      calls.push(calls.length);
      return calls.length === 1 ? new Response("boom", { status: 500 }) : new Response("ok");
    });
    vi.spyOn(console, "error").mockImplementation(() => {});
    const stub = env.WATCH.getByName("watch");
    await worker(`/ping/${TOKEN}`, "POST");
    const realNow = Date.now();
    vi.spyOn(Date, "now").mockReturnValue(realNow + 200_000);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(await runInDurableObject(stub, (_, state) => state.storage.getAlarm())).not.toBeNull();
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(calls.length).toBe(2);
    await runInDurableObject(stub, (instance) => instance.alarm());
    expect(calls.length).toBe(2);
  });
});
