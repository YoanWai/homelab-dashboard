import { afterEach, expect, test, vi } from "vitest";
import { fetchSeriesWindow } from "./series";

afterEach(() => vi.unstubAllGlobals());

function stubFetch() {
  const fetchMock = vi.fn<(url: string) => Promise<Response>>(async (url) => {
    const names = new URL(url).searchParams.getAll("names");
    return Response.json({ resolution: 60, series: Object.fromEntries(names.map((name) => [name, [[1, 2]]])) });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

test("requests a span equal to the window so 24 hours stays at 1-minute points", async () => {
  const fetchMock = stubFetch();
  for (const windowSeconds of [900, 3600, 86400]) {
    await fetchSeriesWindow("http://python", ["server.cpu.percent"], windowSeconds, undefined, 1000);
    const url = new URL(fetchMock.mock.lastCall![0]);
    const start = Number(url.searchParams.get("start"));
    const end = Number(url.searchParams.get("end"));
    expect(end - start).toBe(windowSeconds);
    expect(end).toBeGreaterThan(Date.now() / 1000);
  }
});

test("loads many series in one batch request and splits past the server limit", async () => {
  const fetchMock = stubFetch();
  const names = Array.from({ length: 68 }, (_, index) => `container:app.${index}:cpu.percent`);
  const data = await fetchSeriesWindow("http://python", names, 3600);
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(new URL(fetchMock.mock.lastCall![0]).pathname).toBe("/api/series/batch");
  expect(Object.keys(data)).toEqual(names);

  fetchMock.mockClear();
  const many = Array.from({ length: 450 }, (_, index) => `s${index}`);
  expect(Object.keys(await fetchSeriesWindow("http://python", many, 3600))).toHaveLength(450);
  expect(fetchMock).toHaveBeenCalledTimes(3);
});

test("asks for nothing when there are no names", async () => {
  const fetchMock = stubFetch();
  expect(await fetchSeriesWindow("http://python", [], 3600)).toEqual({});
  expect(fetchMock).not.toHaveBeenCalled();
});
