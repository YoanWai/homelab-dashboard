import { expect, test } from "vitest";
import {
  formatAge,
  freshKeys,
  intervalBars,
  MASKED_PING_PATH,
  pingUrl,
  sortActive,
  watcherLine,
  worstSeverity,
  type Alert,
} from "./alerts";

const alert = (key: string, severity: Alert["severity"], since: number): Alert => ({
  key,
  severity,
  message: key,
  since,
  resolved_at: null,
});

test("sorts critical first, then newest first", () => {
  const sorted = sortActive([alert("old-warning", "warning", 10), alert("critical", "critical", 5), alert("new-warning", "warning", 50)]);
  expect(sorted.map((item) => item.key)).toEqual(["critical", "new-warning", "old-warning"]);
});

test("worst severity is null when nothing is active", () => {
  expect(worstSeverity([])).toBeNull();
  expect(worstSeverity([alert("a", "warning", 1)])).toBe("warning");
  expect(worstSeverity([alert("a", "warning", 1), alert("b", "critical", 1)])).toBe("critical");
});

test("formats ages in the largest whole unit that reads well", () => {
  expect(formatAge(-3)).toBe("0 s");
  expect(formatAge(42.7)).toBe("42 s");
  expect(formatAge(60)).toBe("1 min");
  expect(formatAge(119 * 60)).toBe("119 min");
  expect(formatAge(3 * 3600)).toBe("3 h");
  expect(formatAge(47 * 3600)).toBe("47 h");
  expect(formatAge(5 * 86400)).toBe("5 d");
});

test("finds keys that were not active before", () => {
  expect(freshKeys(new Set(["a"]), [alert("a", "warning", 1), alert("b", "warning", 1)])).toEqual(["b"]);
  expect(freshKeys(new Set(["a", "b"]), [alert("a", "warning", 1)])).toEqual([]);
});

test("ping url uses the page origin and the masked form hides the token", () => {
  expect(pingUrl("https://dash.example", "/ping/secret-token")).toBe("https://dash.example/ping/secret-token");
  expect(MASKED_PING_PATH).not.toMatch(/[A-Za-z0-9_-]{4,}$/);
});

test("interval bars scale against the late limit and keep their tone", () => {
  const bars = intervalBars([30, 60, 75, 200], 60, 30);
  expect(bars.map((bar) => bar.tone)).toEqual(["up", "up", "late", "down"]);
  expect(bars[1].height).toBeCloseTo(60 / 90);
  expect(bars[3].height).toBe(1);
});

test("watcher line reports the last sighting or the failure", () => {
  expect(watcherLine({ configured: false, last_ok: null, last_error: null }, 100)).toBeNull();
  expect(watcherLine({ configured: true, last_ok: 60, last_error: null }, 100)).toEqual({
    tone: "ok",
    text: "Off-site watcher saw us 40 s ago",
  });
  expect(watcherLine({ configured: true, last_ok: 60, last_error: "URLError" }, 100)).toEqual({
    tone: "error",
    text: "Off-site watcher ping failing (URLError). Last success 40 s ago",
  });
  expect(watcherLine({ configured: true, last_ok: null, last_error: null }, 100)?.tone).toBe("waiting");
});
