"use client";

import { useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import { ActionButton, useActions } from "@/components/actions";
import { RunnerLogDrawer } from "@/components/runner-log-drawer";
import { ViewLink } from "@/components/view-nav";
import { canRunCi, cancelAction, rerunAction, type ActionRequest } from "@/lib/actions";
import { formatAge } from "@/lib/alerts";
import {
  busyHeadline,
  formatDuration,
  githubHref,
  liveElapsed,
  dayCounts,
  passRateCaption,
  refLabel,
  resultKey,
  runnerGroups,
  runnerResults,
  snapshotLine,
  stepSegments,
  timeLeft,
  type CiConclusion,
  type CiDay,
  type CiInsights,
  type CiJob,
  type CiResult,
  type CiRunner,
  type CiRunnerStatus,
  type CiSnapshot,
} from "@/lib/ci";
import { runnerSlot } from "@/lib/runner-logs";
import { useNowSeconds, usePolled } from "@/lib/use-live-series";

const INSIGHTS_POLL_MILLISECONDS = 60_000;
const CONCLUSION_LABEL: Record<CiConclusion, string> = { success: "Passed", failure: "Failed", cancelled: "Cancelled", skipped: "Skipped", unknown: "Finished" };
const STATUS_LABEL: Record<CiRunnerStatus, string> = { busy: "Running", idle: "Ready", offline: "Offline", starting: "Starting", unknown: "Unknown" };
const SNAPSHOT_TONE = { fresh: "text-dim", stale: "stale-badge", error: "text-rose", waiting: "text-dim" };
const PIT_LIGHTS = 5;
const SLOWEST_SHOWN = 6;
const LIST_SHOWN = 5;
const BAY_RESULTS = 7;

function JobLink({ url, className, children }: { url: string; className?: string; children: ReactNode }) {
  const href = githubHref(url);
  if (!href) return <span className={className}>{children}</span>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={`ci-link ${className ?? ""}`}>
      {children}
      <span className="sr-only"> (opens on GitHub)</span>
    </a>
  );
}

function CiAction({ repo, request }: { repo: string; request: ActionRequest | null }) {
  const { ci_owners: owners } = useActions();
  return request && canRunCi(owners, repo) ? <ActionButton request={request} /> : null;
}

function JobName({ workflow, job }: { workflow: string; job: string }) {
  return (
    <>
      {workflow && <span className="text-dim">{workflow} </span>}
      {job || "Unnamed job"}
    </>
  );
}

function RefChip({ branch, pr }: { branch: string; pr: number }) {
  const label = refLabel({ branch, pr });
  if (!label) return null;
  return (
    <span className="ci-ref" title={branch || undefined} data-pr={pr > 0 || undefined}>
      {label}
    </span>
  );
}

function Actor({ name }: { name: string }) {
  if (!name) return null;
  return (
    <span className="inline-flex min-w-0 items-center gap-1 text-mist/80" title={`Started by ${name}`}>
      <svg viewBox="0 0 12 12" className="size-3 shrink-0 text-dim" aria-hidden>
        <circle cx="6" cy="3.6" r="2.1" fill="none" stroke="currentColor" strokeWidth="1.2" />
        <path d="M1.8 10.8c.5-2.4 2.1-3.6 4.2-3.6s3.7 1.2 4.2 3.6" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
      </svg>
      <span className="sr-only">Started by </span>
      <span className="truncate">{name}</span>
    </span>
  );
}

function StepTrack({ job }: { job: CiJob }) {
  const segments = stepSegments(job);
  const fraction = job.steps_total === 0 ? 0 : Math.min(1, job.steps_done / job.steps_total);
  return (
    <div className="flex flex-col gap-1.5">
      {segments.length > 0 ? (
        <div className="ci-steps" aria-hidden>
          {segments.map((segment, index) => (
            <span key={index} className="ci-step" data-state={segment} />
          ))}
        </div>
      ) : (
        <div className="ci-steps" aria-hidden>
          <span className="ci-step-fill" style={{ width: `${fraction * 100}%` }} />
        </div>
      )}
      <p className="flex min-w-0 items-baseline gap-2 text-xs text-dim">
        <span className="shrink-0 tabular-nums text-mist">
          {job.steps_total === 0 ? "Steps not reported" : `Step ${Math.min(job.steps_done, job.steps_total)} of ${job.steps_total}`}
        </span>
        {job.current_step && <span className="min-w-0 truncate">{job.current_step}</span>}
      </p>
    </div>
  );
}

function RaceClock({ job, snapshot, now }: { job: CiJob; snapshot: CiSnapshot; now: number | null }) {
  const elapsed = liveElapsed(job, snapshot.taken_at, now, snapshot.stale);
  const left = timeLeft(elapsed, job.expected_seconds);
  const share = elapsed === null || !job.expected_seconds ? null : Math.min(1, elapsed / job.expected_seconds);
  return (
    <div className="flex flex-col gap-1.5" data-over={left?.over || undefined}>
      <span className="ci-clock whitespace-nowrap tabular-nums">{elapsed === null ? "Timing" : formatDuration(elapsed)}</span>
      {share !== null && (
        <span className="ci-expected" aria-hidden>
          <span style={{ transform: `scaleX(${share})` }} />
        </span>
      )}
      <span className="flex flex-wrap justify-between gap-x-2 whitespace-nowrap text-xs text-dim tabular-nums">
        {left && <span className={left.over ? "text-ember" : undefined}>{left.text}</span>}
        {job.expected_seconds !== null && <span>usually {formatDuration(job.expected_seconds)}</span>}
      </span>
    </div>
  );
}

function LastResult({ result, now }: { result: CiResult; now: number | null }) {
  return (
    <p className="flex min-w-0 items-baseline gap-2 text-xs text-dim">
      <span className="ci-dot shrink-0" data-conclusion={result.conclusion} aria-hidden />
      <span className="min-w-0 truncate" title={result.actor ? `Started by ${result.actor}` : undefined}>
        <span className="ci-conclusion-text" data-conclusion={result.conclusion}>
          {CONCLUSION_LABEL[result.conclusion]}
        </span>{" "}
        <JobLink url={result.url}>
          <JobName workflow={result.workflow} job={result.job} />
        </JobLink>{" "}
        in {formatDuration(result.duration_seconds)}
        {now !== null && `, ${formatAge(now - result.finished_at)} ago`}
      </span>
    </p>
  );
}

function Bay({
  runner,
  snapshot,
  now,
  order,
  onOpenLogs,
}: {
  runner: CiRunner;
  snapshot: CiSnapshot;
  now: number | null;
  order: number;
  onOpenLogs?: () => void;
}) {
  const job = runner.status === "busy" ? runner.job : null;
  const results = runnerResults(runner, snapshot.recent, BAY_RESULTS);
  // A click anywhere on the card opens its live log, except on its own links and buttons.
  const openFromCard = (event: MouseEvent<HTMLLIElement>) => {
    if (!onOpenLogs || (event.target as Element).closest("a, button, input, label, dialog")) return;
    onOpenLogs();
  };
  return (
    <li
      className="ci-bay"
      data-status={runner.status}
      data-running={job ? true : undefined}
      data-logs={onOpenLogs ? true : undefined}
      style={{ animationDelay: `${order * 80}ms` }}
      onClick={openFromCard}
    >
      <div className="ci-lights" aria-hidden>
        {Array.from({ length: PIT_LIGHTS }, (_, index) => (
          <span key={index} style={{ "--light": index } as CSSProperties} />
        ))}
      </div>
      <div className="flex items-center justify-between gap-3">
        <h4 className="min-w-0 truncate text-xs text-dim" title={runner.name}>
          {runner.name || runner.id}
        </h4>
        <span className="flex shrink-0 items-center gap-1.5">
          {onOpenLogs && (
            <button
              type="button"
              className="ci-logs-pill"
              onClick={(event) => {
                event.stopPropagation();
                onOpenLogs();
              }}
              aria-label={`Live log of ${runner.name || runner.id}`}
            >
              Logs
            </button>
          )}
          <span className="ci-status">{STATUS_LABEL[runner.status]}</span>
        </span>
      </div>
      {job ? (
        <div className="flex flex-col gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <JobLink url={job.url} className="text-base font-medium text-mist [overflow-wrap:anywhere]">
              <JobName workflow={job.workflow} job={job.job} />
            </JobLink>
            <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-dim">
              <span className="min-w-0 [overflow-wrap:anywhere]">{job.repo}</span>
              <RefChip branch={job.branch} pr={job.pr} />
              <Actor name={job.actor} />
            </p>
            {job.title && <p className="line-clamp-2 text-sm text-mist/80 [overflow-wrap:anywhere]">{job.title}</p>}
          </div>
          <StepTrack job={job} />
          <RaceClock job={job} snapshot={snapshot} now={now} />
          <div className="empty:hidden">
            <CiAction repo={job.repo} request={cancelAction(job)} />
          </div>
        </div>
      ) : (
        <div className="flex flex-1 flex-col justify-between gap-3">
          <p className="text-sm text-dim">
            {runner.status === "offline" ? "Not connected to GitHub." : runner.status === "idle" ? "Waiting for a job." : "No job reported."}
          </p>
          {results.length > 0 && (
            <div className="flex flex-col gap-2">
              {results.map((result) => (
                <LastResult key={resultKey(result)} result={result} now={now} />
              ))}
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function TimingTower({ recent, now }: { recent: CiResult[]; now: number | null }) {
  const longest = Math.max(1, ...recent.map((result) => result.duration_seconds));
  return (
    <section aria-labelledby="ci-recent-title" className="panel-card fill-panel flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h3 id="ci-recent-title" className="text-sm font-medium text-mist">
          Recent results
        </h3>
        <p className="text-xs text-dim tabular-nums">{recent.length === 0 ? "" : `Last ${recent.length}, newest first`}</p>
      </div>
      {recent.length === 0 ? (
        <p className="text-sm text-dim">Finished jobs land here with how long they took.</p>
      ) : (
        <ol className="ci-tower" tabIndex={0} aria-label="Recent CI results, newest first">
          {recent.map((result, index) => (
            <li key={resultKey(result)} className="ci-tower-row" data-conclusion={result.conclusion} style={{ animationDelay: `${Math.min(index, 12) * 40}ms` }}>
              <span className="ci-tower-flag" aria-hidden />
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="min-w-0 truncate text-sm text-mist">
                  <span className="sr-only">{CONCLUSION_LABEL[result.conclusion]}, </span>
                  <JobLink url={result.url}>
                    <JobName workflow={result.workflow} job={result.job} />
                  </JobLink>
                </span>
                <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-dim">
                  <span className="min-w-0 max-w-full truncate">{result.repo}</span>
                  <RefChip branch={result.branch} pr={result.pr} />
                  <Actor name={result.actor} />
                  <CiAction repo={result.repo} request={rerunAction(result)} />
                </span>
              </span>
              <span className="flex flex-col items-end gap-1 text-xs tabular-nums">
                <span className="ci-conclusion-text" data-conclusion={result.conclusion}>
                  {formatDuration(result.duration_seconds)}
                </span>
                <span className="ci-tower-bar" aria-hidden>
                  <span style={{ transform: `scaleX(${result.duration_seconds / longest})` }} />
                </span>
                {now !== null && <span className="text-dim">{formatAge(now - result.finished_at)} ago</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function dayLabel(day: CiDay): string {
  const date = new Date(`${day.date}T12:00:00`);
  return date.toLocaleDateString("en", { month: "short", day: "numeric" });
}

function PassRateBars({ days }: { days: CiDay[] }) {
  const busiest = Math.max(1, ...days.map((day) => day.jobs));
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h4 className="text-sm font-medium text-mist">Pass rate per day</h4>
        <p className="text-xs text-dim tabular-nums">
          {passRateCaption(days)}
        </p>
      </div>
      <ol className="ci-days" aria-label="Jobs per day, passed and failed">
        {days.map((day, index) => {
          const other = day.jobs - day.passed - day.failed;
          return (
            <li
              key={day.date}
              className="ci-day"
              style={{ height: `${Math.max(day.jobs === 0 ? 3 : 10, (day.jobs / busiest) * 100)}%`, animationDelay: `${index * 45}ms` }}
              title={`${dayLabel(day)}: ${dayCounts(day)}`}
            >
              <span className="sr-only">
                {dayLabel(day)}: {dayCounts(day)}
              </span>
              {day.failed > 0 && <span className="bg-rose" style={{ flexGrow: day.failed }} />}
              {other > 0 && <span className="bg-dim/60" style={{ flexGrow: other }} />}
              {day.passed > 0 && <span className="bg-jade" style={{ flexGrow: day.passed }} />}
            </li>
          );
        })}
      </ol>
      {days.length > 0 && (
        <p className="flex justify-between text-xs text-dim" aria-hidden>
          <span>{dayLabel(days[0])}</span>
          <span>Today</span>
        </p>
      )}
    </div>
  );
}

export function SlowestJobs({ insights }: { insights: CiInsights }) {
  const rows = insights.durations.slice(0, SLOWEST_SHOWN);
  const longest = Math.max(1, ...rows.map((row) => row.p90_seconds));
  return (
    <div className="flex flex-col gap-3">
      <h4 className="text-sm font-medium text-mist">Slowest jobs</h4>
      {rows.length === 0 ? (
        <p className="text-sm text-dim">Each job needs three finished runs before it shows here.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {rows.map((row, index) => (
            <li key={`${row.repo}|${row.workflow}|${row.job}`} className="flex flex-col gap-1.5">
              <span className="flex min-w-0 items-baseline justify-between gap-3 text-xs">
                <span className="min-w-0 truncate text-mist">
                  <JobName workflow={row.workflow} job={row.job} />
                  <span className="text-dim"> in {row.repo}</span>
                </span>
                <span className="shrink-0 text-dim tabular-nums">{row.runs} runs</span>
              </span>
              <span
                className="ci-range"
                style={{ "--median": row.median_seconds / longest, "--p90": row.p90_seconds / longest, animationDelay: `${index * 70}ms` } as CSSProperties}
                aria-hidden
              >
                <span />
              </span>
              <span className="text-xs text-dim tabular-nums">
                Median {formatDuration(row.median_seconds)}, slowest tenth {formatDuration(row.p90_seconds)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function CostlyFailures({ insights, now }: { insights: CiInsights; now: number | null }) {
  const rows = insights.costly_failures.slice(0, LIST_SHOWN);
  return (
    <section aria-labelledby="ci-costly-title" className="panel-card flex flex-col gap-3">
      <h3 id="ci-costly-title" className="text-sm font-medium text-mist">
        Failures that cost the most runner time
      </h3>
      {rows.length === 0 ? (
        <p className="text-sm text-dim">No failed jobs in this window.</p>
      ) : (
        <ol className="flex flex-col gap-2.5">
          {rows.map((row) => (
            <li key={`${row.url}|${row.finished_at}|${row.job}`} className="ci-list-row" data-conclusion="failure">
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="min-w-0 truncate text-sm text-mist">
                  <JobLink url={row.url}>
                    <JobName workflow={row.workflow} job={row.job} />
                  </JobLink>
                </span>
                <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-dim">
                  <span className="min-w-0 max-w-full truncate">{row.repo}</span>
                  <RefChip branch={row.branch} pr={row.pr} />
                  <Actor name={row.actor} />
                </span>
              </span>
              <span className="flex shrink-0 flex-col items-end text-xs tabular-nums">
                <span className="text-rose">{formatDuration(row.duration_seconds)}</span>
                {now !== null && <span className="text-dim">{formatAge(now - row.finished_at)} ago</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

export function FlakyJobs({ insights, now }: { insights: CiInsights; now: number | null }) {
  const rows = insights.flaky.slice(0, LIST_SHOWN);
  return (
    <section aria-labelledby="ci-flaky-title" className="panel-card flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h3 id="ci-flaky-title" className="text-sm font-medium text-mist">
          Flaky jobs
        </h3>
        <p className="text-xs text-dim">Failed, then passed on the same commit</p>
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-dim">No job failed and then passed on the same commit.</p>
      ) : (
        <ol className="flex flex-col gap-2.5">
          {rows.map((row) => (
            <li key={`${row.repo}|${row.sha}|${row.job}`} className="ci-list-row" data-conclusion="flaky">
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="min-w-0 truncate text-sm text-mist">
                  <JobLink url={row.url}>
                    <JobName workflow={row.workflow} job={row.job} />
                  </JobLink>
                </span>
                <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-dim">
                  <span className="min-w-0 max-w-full truncate">{row.repo}</span>
                  <code className="shrink-0">{row.sha.slice(0, 7)}</code>
                  <Actor name={row.actor} />
                </span>
              </span>
              <span className="flex shrink-0 flex-col items-end text-xs tabular-nums">
                <span className="text-ember">{row.failures === 1 ? "1 failure" : `${row.failures} failures`}</span>
                {now !== null && <span className="text-dim">passed {formatAge(now - row.recovered_at)} ago</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

export function CiBadge({ snapshot }: { snapshot: CiSnapshot }) {
  const busy = snapshot.runners.some((runner) => runner.status === "busy");
  return (
    <ViewLink view="ci" className="alert-badge ci-badge" data-busy={busy || undefined} data-stale={snapshot.stale || undefined}>
      <span className="ci-badge-wheel" aria-hidden />
      <span className="tabular-nums">{busyHeadline(snapshot.runners)}</span>
    </ViewLink>
  );
}

export function CiSection({ snapshot, error, signedIn = false }: { snapshot: CiSnapshot; error: string | null; signedIn?: boolean }) {
  const now = useNowSeconds();
  const [logSlot, setLogSlot] = useState<string | null>(null);
  const logRunner = logSlot === null ? null : (snapshot.runners.find((runner) => runnerSlot(runner) === logSlot) ?? null);
  const insights = usePolled<CiInsights>("/api/ci/insights", INSIGHTS_POLL_MILLISECONDS, "Could not refresh CI insights. Showing the last ones.");
  const line = snapshotLine(snapshot, now);
  const groups = runnerGroups(snapshot.runners);
  let order = 0;
  return (
    <section aria-labelledby="ci-title" className="flex flex-col gap-5" data-stale={snapshot.stale || undefined}>
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-2">
        <h2 id="ci-title" className="text-lg font-medium text-mist">
          CI runners
        </h2>
        <p className="text-sm text-dim tabular-nums">{busyHeadline(snapshot.runners)}</p>
        {line && (
          <p className={`text-xs tabular-nums ${SNAPSHOT_TONE[line.tone]}`} role={line.tone === "fresh" ? undefined : "status"}>
            {line.text}
          </p>
        )}
      </div>
      {error && <p className="text-sm text-ember">{error}</p>}
      {groups.length === 0 ? (
        <p className="rounded-2xl border border-line bg-deep/60 p-5 text-sm text-dim">
          {snapshot.taken_at === null ? "Runners show here once the first snapshot is read." : "The snapshot lists no runners."}
        </p>
      ) : (
        <div className="flex flex-wrap gap-5">
          {groups.map((group) => (
            <div key={group.scope} className="ci-group" style={{ "--runners": group.runners.length } as CSSProperties}>
              <h3 className="flex items-baseline gap-3 text-sm text-mist">
                <span className="min-w-0 [overflow-wrap:anywhere]">{group.scope || "No scope"}</span>
                <span className="text-xs text-dim tabular-nums">{busyHeadline(group.runners)}</span>
              </h3>
              <ul className="ci-bays">
                {group.runners.map((runner) => {
                  const slot = runnerSlot(runner);
                  return (
                    <Bay
                      key={runner.id}
                      runner={runner}
                      snapshot={snapshot}
                      now={now}
                      order={order++}
                      onOpenLogs={slot === null ? undefined : () => setLogSlot(slot)}
                    />
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      )}
      <div className="ci-columns">
        <div className="panel-column">
          <TimingTower recent={snapshot.recent} now={now} />
          {insights.data && <CostlyFailures insights={insights.data} now={now} />}
        </div>
        <div className="panel-column">
          <section aria-labelledby="ci-insights-title" className="panel-card flex flex-col gap-6">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
              <h3 id="ci-insights-title" className="text-sm font-medium text-mist">
                {insights.data ? `Last ${insights.data.days.length} days` : "Trends"}
              </h3>
              {insights.error && <p className="text-xs text-ember">{insights.error}</p>}
            </div>
            {insights.data ? (
              <>
                <PassRateBars days={insights.data.days} />
                <SlowestJobs insights={insights.data} />
              </>
            ) : (
              <p className="text-sm text-dim">{insights.missing ? "Insights are not available on this server." : "Loading insights."}</p>
            )}
          </section>
          {insights.data && <FlakyJobs insights={insights.data} now={now} />}
        </div>
      </div>
      {logSlot !== null && <RunnerLogDrawer key={logSlot} runner={logRunner} slot={logSlot} signedIn={signedIn} onClose={() => setLogSlot(null)} />}
    </section>
  );
}
