import { expect, test } from "vitest";
import { formatBytes, formatBytesPerSecond } from "./format";

test("formats bytes with binary units", () => {
  expect(formatBytes(0)).toBe("0 B");
  expect(formatBytes(1536)).toBe("1.5 KiB");
  expect(formatBytes(8 * 1024 ** 3)).toBe("8.0 GiB");
});

test("formats rates", () => {
  expect(formatBytesPerSecond(2048)).toBe("2.0 KiB/s");
});
