import { afterEach, expect, test, vi } from "vitest";
import { fetchSeriesWindow } from "./series";

afterEach(() => vi.unstubAllGlobals());

test("requests a span equal to the window so 24 hours stays at 1-minute points", async () => {
  const fetchMock = vi.fn<(url: string) => Promise<Response>>(async () => Response.json({ points: [] }));
  vi.stubGlobal("fetch", fetchMock);
  for (const windowSeconds of [900, 3600, 86400]) {
    await fetchSeriesWindow("http://python", ["server.cpu.percent"], windowSeconds, undefined, 1000);
    const url = new URL(fetchMock.mock.lastCall![0]);
    const start = Number(url.searchParams.get("start"));
    const end = Number(url.searchParams.get("end"));
    expect(end - start).toBe(windowSeconds);
    expect(end).toBeGreaterThan(Date.now() / 1000);
  }
});
