import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { CiInsights, CiJob, CiResult } from "@/lib/ci";
import { CiBadge, CiSection, CostlyFailures, FlakyJobs, SlowestJobs } from "./ci";

const hostile = "<img src=x onerror=alert(1)>";

const result: CiResult = {
  runner_id: "r1",
  runner: hostile,
  scope: hostile,
  job_id: "j1",
  run_id: 1,
  attempt: 1,
  job: hostile,
  repo: "<script>alert(2)</script>",
  workflow: "CI",
  branch: "b".repeat(100),
  pr: 0,
  actor: "<b>octocat</b>",
  sha: "abc",
  title: hostile,
  url: "javascript:alert(3)",
  conclusion: "failure",
  duration_seconds: 61,
  finished_at: 990,
};

const job: CiJob = {
  job_id: "j2",
  job: hostile,
  repo: "acme/widgets",
  workflow: "CI",
  branch: "main",
  pr: 14,
  actor: "<b>octocat</b>",
  sha: "def",
  title: hostile,
  url: "https://github.com/acme/widgets/actions/runs/2",
  run_id: 2,
  attempt: 1,
  started_at: 900,
  elapsed_seconds: 100,
  expected_seconds: 180,
  steps: [{ name: hostile, status: "in_progress", conclusion: "", duration_seconds: null }],
  steps_done: 1,
  steps_total: 1,
  current_step: hostile,
};

test("renders hostile CI text as plain text and links only to GitHub", () => {
  const snapshot = {
    configured: true,
    stale: false,
    error: null,
    taken_at: 1000,
    runners: [
      { id: "r1", name: hostile, scope: hostile, status: "busy" as const, job, last: null },
      { id: "r2", name: "idle", scope: hostile, status: "idle" as const, job: null, last: result },
    ],
    recent: [result],
  };
  const markup = renderToStaticMarkup(
    <>
      <CiBadge snapshot={snapshot} />
      <CiSection snapshot={snapshot} error={null} />
    </>,
  );
  expect(markup).not.toContain("<img");
  expect(markup).not.toContain("<script");
  expect(markup).not.toContain("javascript:");
  expect(markup).toContain("&lt;img src=x onerror=alert(1)&gt;");
  expect(markup).toContain('href="https://github.com/acme/widgets/actions/runs/2" target="_blank" rel="noopener noreferrer"');
  expect(markup).toContain("1 of 2 runners busy");
  expect(markup).toContain("PR #14");
});

test("renders hostile insight text as plain text and drops non GitHub links", () => {
  const ref = { repo: hostile, workflow: "<b>wf</b>", job: hostile, branch: hostile, pr: 0, actor: "octocat", title: hostile, runner: hostile };
  const insights: CiInsights = {
    days: [],
    durations: [{ repo: hostile, workflow: "<b>wf</b>", job: hostile, median_seconds: 60, p90_seconds: 90, runs: 3 }],
    costly_failures: [{ ...ref, url: "javascript:alert(4)", finished_at: 900, duration_seconds: 120 }],
    flaky: [{ ...ref, url: "https://github.com.evil.example/x", sha: "<i>sha</i>", failures: 2, first_failure_at: 800, recovered_at: 900 }],
  };
  const markup = renderToStaticMarkup(
    <>
      <SlowestJobs insights={insights} />
      <CostlyFailures insights={insights} now={1000} />
      <FlakyJobs insights={insights} now={1000} />
    </>,
  );
  expect(markup).not.toContain("<img");
  expect(markup).not.toContain("<b>");
  expect(markup).not.toContain("<i>");
  expect(markup).not.toContain("<a ");
  expect(markup).toContain("&lt;img src=x onerror=alert(1)&gt;");
  expect(markup).toContain("2 failures");
});
