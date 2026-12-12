import { expect, test } from "vitest";
import { formatBytes, formatBytesPerSecond, formatCpuShare } from "./format";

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
