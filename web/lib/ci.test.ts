import { expect, test } from "vitest";
import {
  busyHeadline,
  dayCounts,
  formatDuration,
  githubHref,
  liveElapsed,
  passRate,
  passRateCaption,
  refLabel,
  runnerGroups,
  runnerResults,
  snapshotLine,
  stepSegments,
  timeLeft,
  type CiJob,
  type CiResult,
  type CiRunner,
  type CiSnapshot,
} from "./ci";

const job = (overrides: Partial<CiJob> = {}): CiJob => ({
  job_id: "j",
  job: "check",
  repo: "acme/widgets",
  workflow: "CI",
  branch: "main",
  pr: 0,
  actor: "octocat",
  sha: "abc",
  title: "fix: things",
  url: "",
  run_id: 1,
  attempt: 1,
  started_at: 900,
  elapsed_seconds: 100,
  expected_seconds: 180,
  steps: [],
  steps_done: 0,
  steps_total: 0,
  current_step: "",
  ...overrides,
});

const runner = (name: string, scope: string, status: CiRunner["status"] = "idle"): CiRunner => ({
  id: `id-${name}`,
  name,
  scope,
  status,
  job: null,
  last: null,
});

const snapshot = (overrides: Partial<CiSnapshot> = {}): CiSnapshot => ({
  configured: true,
  stale: false,
  error: null,
  taken_at: 1000,
  runners: [],
  recent: [],
  ...overrides,
});

test("groups runners by scope with natural name order", () => {
  const groups = runnerGroups([runner("acme-10", "acme"), runner("docs", "acme/docs"), runner("acme-2", "acme"), runner("x", "")]);
  expect(groups.map((group) => group.scope)).toEqual(["", "acme", "acme/docs"]);
  expect(groups[1].runners.map((item) => item.name)).toEqual(["acme-2", "acme-10"]);
});

test("counts busy runners for the header", () => {
  expect(busyHeadline([])).toBe("No runners");
  expect(busyHeadline([runner("a", "s", "busy")])).toBe("1 of 1 runner busy");
  expect(busyHeadline([runner("a", "s", "busy"), runner("b", "s", "busy"), runner("c", "s")])).toBe("2 of 3 runners busy");
  expect(busyHeadline([runner("a", "s"), runner("b", "s", "offline")])).toBe("0 of 2 runners busy, 1 offline");
});

test("elapsed keeps counting from the snapshot unless it is stale", () => {
  expect(liveElapsed(job(), 1000, 1012, false)).toBe(112);
  expect(liveElapsed(job(), 1000, 1012, true)).toBe(100);
  expect(liveElapsed(job(), 1000, null, false)).toBe(100);
  expect(liveElapsed(job(), 1000, 990, false)).toBe(100);
  expect(liveElapsed(job({ elapsed_seconds: null }), 1000, 1012, false)).toBeNull();
});

test("time left compares elapsed with the usual duration", () => {
  expect(timeLeft(100, 180)).toEqual({ over: false, text: "about 1 m 20 s left" });
  expect(timeLeft(200, 180)).toEqual({ over: true, text: "20 s over usual" });
  expect(timeLeft(100, null)).toBeNull();
  expect(timeLeft(null, 180)).toBeNull();
});

test("formats durations for a timing board", () => {
  expect(formatDuration(0)).toBe("0 s");
  expect(formatDuration(42.6)).toBe("42 s");
  expect(formatDuration(185)).toBe("3 m 05 s");
  expect(formatDuration(3725)).toBe("1 h 02 m");
  expect(formatDuration(-5)).toBe("0 s");
});

test("step segments mark done, failed, current and pending", () => {
  const steps = [
    { name: "a", status: "completed", conclusion: "success", duration_seconds: 1 },
    { name: "b", status: "completed", conclusion: "failure", duration_seconds: 1 },
    { name: "c", status: "in_progress", conclusion: "", duration_seconds: null },
    { name: "d", status: "pending", conclusion: "", duration_seconds: null },
  ] as CiJob["steps"];
  expect(stepSegments(job({ steps, steps_done: 3, steps_total: 4, current_step: "c" }))).toEqual(["done", "failed", "current", "pending"]);
  expect(stepSegments(job({ steps: [], steps_done: 2, steps_total: 5 }))).toEqual(["done", "current", "pending", "pending", "pending"]);
  expect(stepSegments(job({ steps_done: 0, steps_total: 0 }))).toEqual([]);
  expect(stepSegments(job({ steps_done: 9, steps_total: 4 }))).toEqual(["done", "done", "done", "current"]);
  expect(stepSegments(job({ steps_done: 30, steps_total: 200 }))).toHaveLength(0);
});

test("a pull request number wins over the branch", () => {
  expect(refLabel({ branch: "feat/x", pr: 14 })).toBe("PR #14");
  expect(refLabel({ branch: "main", pr: 0 })).toBe("main");
  expect(refLabel({ branch: "", pr: 0 })).toBe("");
});

test("links only to GitHub", () => {
  expect(githubHref("https://github.com/acme/widgets/actions/runs/1")).toBe("https://github.com/acme/widgets/actions/runs/1");
  expect(githubHref("")).toBeNull();
  expect(githubHref("javascript:alert(1)")).toBeNull();
  expect(githubHref("https://github.com.evil.example/x")).toBeNull();
  expect(githubHref("http://github.com/acme")).toBeNull();
  expect(githubHref("https://github.com@evil.example/x")).toBeNull();
  expect(githubHref("https://github.com:8443/acme")).toBeNull();
  expect(githubHref("https://github.com\\acme")).toBe("https://github.com/acme");
  expect(githubHref("not a url")).toBeNull();
});

test("pass rate ignores cancelled runs and empty days", () => {
  expect(passRate([{ passed: 3, failed: 1 }])).toBe(0.75);
  expect(passRate([{ passed: 0, failed: 0 }])).toBeNull();
  expect(passRate([{ passed: 2, failed: 0 }, { passed: 0, failed: 2 }])).toBe(0.5);
});

test("explains the snapshot state", () => {
  expect(snapshotLine(snapshot(), 1004)).toEqual({ tone: "fresh", text: "Snapshot 4 s old" });
  expect(snapshotLine(snapshot(), null)).toBeNull();
  expect(snapshotLine(snapshot({ stale: true }), 1300)).toEqual({
    tone: "stale",
    text: "The runner snapshot is 5 min old. Showing the last view. Is runrack still writing it?",
  });
  expect(snapshotLine(snapshot({ stale: true, error: "UnsupportedSchema" }), 1010)).toEqual({
    tone: "stale",
    text: "The runner snapshot cannot be read (UnsupportedSchema). Showing the last view.",
  });
  expect(snapshotLine(snapshot({ stale: true, error: "FileNotFoundError", taken_at: null }), 1010)).toEqual({
    tone: "error",
    text: "The runner snapshot cannot be read (FileNotFoundError).",
  });
  expect(snapshotLine(snapshot({ stale: true, taken_at: null }), 1010)).toEqual({ tone: "waiting", text: "Waiting for the first runner snapshot." });
});

test("the pass rate caption keeps decided and other jobs apart", () => {
  expect(passRateCaption([{ jobs: 10, passed: 3, failed: 1 }])).toBe("75% of 4 decided jobs, 6 cancelled, skipped or unknown");
  expect(passRateCaption([{ jobs: 4, passed: 3, failed: 1 }])).toBe("75% of 4 decided jobs");
  expect(passRateCaption([{ jobs: 1, passed: 1, failed: 0 }])).toBe("100% of 1 decided job");
  expect(passRateCaption([{ jobs: 2, passed: 0, failed: 0 }])).toBe("No passed or failed jobs, 2 cancelled, skipped or unknown");
  expect(passRateCaption([{ jobs: 0, passed: 0, failed: 0 }])).toBe("No finished jobs yet");
});

test("per day counts add up to the day's jobs", () => {
  expect(dayCounts({ date: "2026-12-15", jobs: 5, passed: 2, failed: 1 })).toBe("5 jobs, 2 passed, 1 failed, 2 cancelled, skipped or unknown");
  expect(dayCounts({ date: "2026-12-15", jobs: 1, passed: 1, failed: 0 })).toBe("1 job, 1 passed, 0 failed");
});

test("a runner slot lists its own newest results once, also when its id changed", () => {
  const result = (job_id: string, name: string, finished_at: number) =>
    ({ job_id, runner_id: `${name}-${job_id}`, runner: name, scope: "acme", run_id: 1, attempt: 1, job: "t", finished_at }) as CiResult;
  const recent = [result("3", "a", 30), result("2", "b", 20), result("1", "a", 10)];
  const slot = { ...runner("a", "acme"), last: result("3", "a", 30) };
  const ids = (results: CiResult[]) => results.map((item) => item.job_id);
  expect(ids(runnerResults(slot, recent, 5))).toEqual(["3", "1"]);
  expect(ids(runnerResults({ ...slot, last: result("4", "a", 40) }, recent, 2))).toEqual(["4", "3"]);
  expect(runnerResults(runner("c", "acme"), recent, 5)).toEqual([]);
});
