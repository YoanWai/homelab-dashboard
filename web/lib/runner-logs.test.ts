import { expect, test } from "vitest";
import { EMPTY_LOG, appendLog, capLog, cleanLog, logText, parseLogText, parseStatus, runnerLogPath, runnerSlot } from "@/lib/runner-logs";

test("finds the host slot of a runner", () => {
  expect(runnerSlot({ id: "github/incus:runner-hamitaperim-1/zenbook-hamitaperim-1", name: "zenbook-hamitaperim-1" })).toBe("hamitaperim-1");
  expect(runnerSlot({ id: "github/incus:runner-wainmann-2/zenbook-wainmann-2", name: "" })).toBe("wainmann-2");
  expect(runnerSlot({ id: "github/123", name: "zenbook-../../etc" })).toBeNull();
  expect(runnerSlot({ id: "github/123", name: "laptop" })).toBeNull();
  expect(runnerLogPath("wainmann-1")).toBe("/api/ci/runners/wainmann-1/logs");
});

test("cleans timestamps, colours and markers", () => {
  const raw = "\ufeff2026-12-21T23:54:31.6352876Z ##[group]Run npm ci\n2026-12-21T23:54:31.7Z \u001b[36;1mnpm ci\u001b[0m\n2026-12-21T23:54:32.1Z ##[endgroup]\n2026-12-21T23:54:33.0Z ##[error]boom\n";
  expect(cleanLog(raw.replace("\ufeff", ""))).toBe("▸ Run npm ci\nnpm ci\nError: boom\n");
  expect(cleanLog("10%\r50%\r100%\n")).toBe("100%\n");
});

test("joins lines split across chunks before cleaning", () => {
  let buffer = appendLog(EMPTY_LOG, "2026-12-21T23:54:31.63");
  buffer = appendLog(buffer, "52876Z hello\nnext");
  expect(buffer.done).toBe("hello\n");
  expect(logText(buffer)).toBe("hello\nnext");
});

test("keeps only the newest lines", () => {
  const text = Array.from({ length: 10 }, (_, index) => `line ${index}\n`).join("");
  expect(capLog(text, 3)).toBe("line 7\nline 8\nline 9\n");
  expect(capLog("aaaa\nbbbb\ncccc\n", 100, 7)).toBe("cccc\n");
});

test("reads helper events defensively", () => {
  expect(parseStatus('{"state":"streaming","slot":"a-1","file":"x.log"}')?.file).toBe("x.log");
  expect(parseStatus('{"state":"rm -rf"}')).toBeNull();
  expect(parseStatus("not json")).toBeNull();
  expect(parseLogText('{"text":"hi"}')).toBe("hi");
  expect(parseLogText('{"text":1}')).toBe("");
});
