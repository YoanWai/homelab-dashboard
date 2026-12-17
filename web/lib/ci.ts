import { formatAge } from "@/lib/alerts";

export type CiConclusion = "success" | "failure" | "cancelled" | "skipped" | "unknown";
export type CiRunnerStatus = "busy" | "idle" | "offline" | "starting" | "unknown";

export type CiStep = {
  name: string;
  status: "completed" | "in_progress" | "pending";
  conclusion: "" | "success" | "failure" | "cancelled" | "skipped";
  duration_seconds: number | null;
};

type CiRef = { repo: string; workflow: string; job: string; branch: string; pr: number; actor: string; title: string; url: string };

export type CiJob = CiRef & {
  job_id: string;
  sha: string;
  run_id: number;
  attempt: number;
  started_at: number | null;
  elapsed_seconds: number | null;
  expected_seconds: number | null;
  steps: CiStep[];
  steps_done: number;
  steps_total: number;
  current_step: string;
};

export type CiResult = CiRef & {
  runner_id: string;
  runner: string;
  scope: string;
  job_id: string;
  run_id: number;
  attempt: number;
  sha: string;
  conclusion: CiConclusion;
  duration_seconds: number;
  finished_at: number;
};

export type CiRunner = { id: string; name: string; scope: string; status: CiRunnerStatus; job: CiJob | null; last: CiResult | null };

export type CiSnapshot = {
  configured: boolean;
  stale: boolean;
  error: string | null;
  taken_at: number | null;
  runners: CiRunner[];
  recent: CiResult[];
};

export type CiDay = { date: string; jobs: number; passed: number; failed: number };
export type CiDuration = { repo: string; workflow: string; job: string; median_seconds: number; p90_seconds: number; runs: number };
export type CiCostlyFailure = CiRef & { runner: string; finished_at: number; duration_seconds: number };
export type CiFlaky = CiRef & { runner: string; sha: string; failures: number; first_failure_at: number; recovered_at: number };
export type CiInsights = { days: CiDay[]; durations: CiDuration[]; costly_failures: CiCostlyFailure[]; flaky: CiFlaky[] };

export type StepSegment = "done" | "failed" | "current" | "pending";

const MAX_SEGMENTS = 48;
const nameOrder = new Intl.Collator("en", { numeric: true });

export function runnerGroups(runners: CiRunner[]): { scope: string; runners: CiRunner[] }[] {
  const groups = new Map<string, CiRunner[]>();
  for (const item of runners) groups.set(item.scope, [...(groups.get(item.scope) ?? []), item]);
  return [...groups]
    .sort(([first], [second]) => nameOrder.compare(first, second))
    .map(([scope, members]) => ({ scope, runners: members.sort((first, second) => nameOrder.compare(first.name, second.name)) }));
}

export function busyHeadline(runners: CiRunner[]): string {
  if (runners.length === 0) return "No runners";
  const busy = runners.filter((item) => item.status === "busy").length;
  const offline = runners.filter((item) => item.status === "offline").length;
  const headline = `${busy} of ${runners.length} ${runners.length === 1 ? "runner" : "runners"} busy`;
  return offline === 0 ? headline : `${headline}, ${offline} offline`;
}

export function liveElapsed(job: CiJob, takenAt: number | null, nowSeconds: number | null, stale: boolean): number | null {
  if (job.elapsed_seconds === null) return null;
  if (stale || takenAt === null || nowSeconds === null) return job.elapsed_seconds;
  return job.elapsed_seconds + Math.max(0, nowSeconds - takenAt);
}

export function formatDuration(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  if (whole < 60) return `${whole} s`;
  const pad = (value: number) => String(value).padStart(2, "0");
  if (whole < 3600) return `${Math.floor(whole / 60)} m ${pad(whole % 60)} s`;
  return `${Math.floor(whole / 3600)} h ${pad(Math.floor((whole % 3600) / 60))} m`;
}

export function timeLeft(elapsed: number | null, expected: number | null): { over: boolean; text: string } | null {
  if (elapsed === null || expected === null) return null;
  const left = expected - elapsed;
  return left >= 0 ? { over: false, text: `about ${formatDuration(left)} left` } : { over: true, text: `${formatDuration(-left)} over usual` };
}

export function stepSegments(job: CiJob): StepSegment[] {
  const total = job.steps_total;
  if (total === 0 || total > MAX_SEGMENTS) return [];
  const current = Math.min(job.steps_done, total) - 1;
  return Array.from({ length: total }, (_, index) => {
    if (job.steps[index]?.conclusion === "failure") return "failed";
    if (index < current) return "done";
    return index === current ? "current" : "pending";
  });
}

export const refLabel = ({ branch, pr }: { branch: string; pr: number }) => (pr > 0 ? `PR #${pr}` : branch);

export function githubHref(url: string): string | null {
  if (!URL.canParse(url)) return null;
  const parsed = new URL(url);
  return parsed.protocol === "https:" && parsed.origin === "https://github.com" ? parsed.href : null;
}

export function passRate(days: { passed: number; failed: number }[]): number | null {
  const passed = days.reduce((sum, day) => sum + day.passed, 0);
  const decided = passed + days.reduce((sum, day) => sum + day.failed, 0);
  return decided === 0 ? null : passed / decided;
}

export function passRateCaption(days: { jobs: number; passed: number; failed: number }[]): string {
  const decided = days.reduce((sum, day) => sum + day.passed + day.failed, 0);
  const other = days.reduce((sum, day) => sum + day.jobs, 0) - decided;
  const rate = passRate(days);
  const otherText = other > 0 ? `${other} cancelled, skipped or unknown` : "";
  if (rate === null) return otherText ? `No passed or failed jobs, ${otherText}` : "No finished jobs yet";
  const caption = `${Math.round(rate * 100)}% of ${decided} decided ${decided === 1 ? "job" : "jobs"}`;
  return otherText ? `${caption}, ${otherText}` : caption;
}

export function dayCounts(day: CiDay): string {
  const other = day.jobs - day.passed - day.failed;
  const counts = `${day.jobs} ${day.jobs === 1 ? "job" : "jobs"}, ${day.passed} passed, ${day.failed} failed`;
  return other > 0 ? `${counts}, ${other} cancelled, skipped or unknown` : counts;
}

export function snapshotLine(snapshot: CiSnapshot, nowSeconds: number | null): { tone: "fresh" | "stale" | "error" | "waiting"; text: string } | null {
  if (snapshot.taken_at === null) {
    return snapshot.error
      ? { tone: "error", text: `The runner snapshot cannot be read (${snapshot.error}).` }
      : { tone: "waiting", text: "Waiting for the first runner snapshot." };
  }
  if (snapshot.error) return { tone: "stale", text: `The runner snapshot cannot be read (${snapshot.error}). Showing the last view.` };
  if (nowSeconds === null) return null;
  const age = formatAge(nowSeconds - snapshot.taken_at);
  if (snapshot.stale) return { tone: "stale", text: `The runner snapshot is ${age} old. Showing the last view. Is runrack still writing it?` };
  return { tone: "fresh", text: `Snapshot ${age} old` };
}

export const resultKey = (result: CiResult) =>
  [result.runner_id, result.job_id, result.run_id, result.attempt, result.job, result.finished_at].join("|");

/** The newest results of one runner slot. A slot keeps its name while the runner behind it, and so its id, changes. */
export function runnerResults(runner: CiRunner, recent: CiResult[], limit: number): CiResult[] {
  const own = recent.filter((result) => result.runner === runner.name && result.scope === runner.scope);
  const results = runner.last && !own.some((result) => resultKey(result) === resultKey(runner.last!)) ? [runner.last, ...own] : own;
  return results.slice(0, limit);
}
