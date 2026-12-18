import { expect, test } from "vitest";
import { DAY_SECONDS, formatBytes, formatBytesPerSecond, formatCpuShare, formatTimeTick } from "./format";

test("formats bytes with binary units", () => {
  expect(formatBytes(0)).toBe("0 B");
  expect(formatBytes(1536)).toBe("1.5 KiB");
  expect(formatBytes(8 * 1024 ** 3)).toBe("8.0 GiB");
});

test("formats rates", () => {
  expect(formatBytesPerSecond(2048)).toBe("2.0 KiB/s");
});

test("keeps a decimal for small container cpu shares and allows more than one core", () => {
  expect(formatCpuShare(0.42)).toBe("0.4%");
  expect(formatCpuShare(37.6)).toBe("38%");
  expect(formatCpuShare(240)).toBe("240%");
});

test("names the day at midnight only when the chart spans more than a day", () => {
  const midnight = new Date(2026, 11, 14).getTime() / 1000;
  expect(formatTimeTick(midnight, 7 * DAY_SECONDS)).toBe("14 Dec");
  expect(formatTimeTick(midnight + DAY_SECONDS / 2, 7 * DAY_SECONDS)).toBe("12:00");
  expect(formatTimeTick(midnight, DAY_SECONDS)).toBe("00:00");
});
