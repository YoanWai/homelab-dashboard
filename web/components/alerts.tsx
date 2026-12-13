"use client";

import { useState } from "react";
import { formatAge, freshKeys, sortActive, watcherLine, worstSeverity, type Alert, type AlertsSnapshot, type Severity } from "@/lib/alerts";
import { useNowSeconds } from "@/lib/use-live-series";

export const ALERTS_SECTION_ID = "alerts";
const ALERTS_TITLE_ID = "alerts-title";
const SEVERITY_TEXT: Record<Severity, string> = { warning: "text-ember", critical: "text-rose" };
const SEVERITY_LABEL: Record<Severity, string> = { warning: "Warning", critical: "Critical" };
const WATCHER_TONE = { ok: "text-jade", error: "text-rose", waiting: "text-dim" };

function SeverityIcon({ severity }: { severity: Severity }) {
  return (
    <svg viewBox="0 0 20 20" className="size-5" aria-hidden>
      {severity === "critical" ? (
        <path d="M6.5 1.5h7l5 5v7l-5 5h-7l-5-5v-7z" fill="currentColor" fillOpacity="0.18" stroke="currentColor" strokeWidth="1.5" />
      ) : (
        <path d="M10 2l8.5 15h-17z" fill="currentColor" fillOpacity="0.18" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      )}
      <path d="M10 7v4.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      <circle cx="10" cy="14.2" r="1.1" fill="currentColor" />
    </svg>
  );
}

function ActiveAlert({ alert, now }: { alert: Alert; now: number | null }) {
  return (
    <li className={`alert-row ${SEVERITY_TEXT[alert.severity]}`} data-severity={alert.severity}>
      <span className="alert-beacon" aria-hidden>
        <SeverityIcon severity={alert.severity} />
      </span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="break-words font-medium text-mist">{alert.message}</span>
        <span className="text-xs text-dim">
          <span className="sr-only">{SEVERITY_LABEL[alert.severity]}, </span>
          {alert.key}
        </span>
      </span>
      <span className="shrink-0 whitespace-nowrap text-sm tabular-nums">
        {now === null ? "" : `since ${formatAge(now - alert.since)}`}
      </span>
    </li>
  );
}

function RecentTimeline({ recent, now }: { recent: Alert[]; now: number | null }) {
  const durations = recent.map((item) => Math.max(0, (item.resolved_at ?? item.since) - item.since));
  const longest = Math.log1p(Math.max(1, ...durations));
  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-sm font-medium text-mist">
        Recently resolved <span className="font-normal text-dim tabular-nums">{recent.length}</span>
      </h3>
      {recent.length === 0 ? (
        <p className="text-sm text-dim">Nothing has resolved yet. Finished alerts collect here with how long they lasted.</p>
      ) : (
        <ol className="alert-timeline" tabIndex={0} aria-label="Recently resolved alerts, newest first">
          {recent.map((item, index) => (
            <li key={`${item.key}-${item.since}`} className={`timeline-item ${SEVERITY_TEXT[item.severity]}`}>
              <span className="timeline-dot" aria-hidden />
              <span className="flex min-w-0 flex-col gap-1">
                <span className="break-words text-sm text-mist">{item.message}</span>
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-dim tabular-nums">
                  <span>Lasted {formatAge(durations[index])}</span>
                  {now !== null && item.resolved_at !== null && <span>Resolved {formatAge(now - item.resolved_at)} ago</span>}
                </span>
                <span className="timeline-bar" style={{ width: `${Math.max(4, (Math.log1p(durations[index]) / longest) * 100)}%` }} aria-hidden />
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function AlertsPanel({ snapshot, error }: { snapshot: AlertsSnapshot | null; error: string | null }) {
  const now = useNowSeconds();
  const active = snapshot ? sortActive(snapshot.active) : [];
  const watcher = snapshot && now !== null ? watcherLine(snapshot.watch, now) : null;
  return (
    <section id={ALERTS_SECTION_ID} aria-labelledby={ALERTS_TITLE_ID} className="scroll-mt-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2 pb-4">
        <div className="flex items-baseline gap-4">
          <h2 id={ALERTS_TITLE_ID} tabIndex={-1} className="text-lg font-medium text-mist">
            Alerts
          </h2>
          {snapshot && <p className="text-sm text-dim tabular-nums">{active.length === 0 ? "All clear" : `${active.length} active`}</p>}
        </div>
        {watcher && (
          <p className={`flex items-center gap-2 text-sm ${WATCHER_TONE[watcher.tone]}`}>
            <span className="size-1.5 rounded-full bg-current shadow-[0_0_8px_currentColor]" aria-hidden />
            <span className={watcher.tone === "ok" ? "text-dim" : ""}>{watcher.text}</span>
          </p>
        )}
      </div>
      {error && <p className="pb-3 text-sm text-ember">{error}</p>}
      {snapshot?.silent && (
        <p className="silent-banner mb-4">
          <span className="font-medium text-ember">Silent mode is on.</span> Alerts show up here and nothing is pushed to your
          phone. Set <code className="text-mist">alerts.silent: false</code> to send them.
        </p>
      )}
      {snapshot === null ? (
        <p className="rounded-2xl border border-line bg-deep/60 p-5 text-sm text-dim">Loading alerts</p>
      ) : (
        <div className="flex flex-col gap-6">
          {active.length === 0 ? (
            <p className="all-clear">
              <span className="state-dot text-jade" data-tone="running" aria-hidden />
              <span>
                <span className="font-medium text-jade">All clear.</span> Nothing needs you right now.
              </span>
            </p>
          ) : (
            <ul className="flex flex-col gap-2.5">
              {active.map((item) => (
                <ActiveAlert key={item.key} alert={item} now={now} />
              ))}
            </ul>
          )}
          <RecentTimeline recent={snapshot.recent} now={now} />
        </div>
      )}
    </section>
  );
}

export function AlertBadge({ snapshot }: { snapshot: AlertsSnapshot }) {
  const [seen, setSeen] = useState<{ for: AlertsSnapshot; keys: Set<string> } | null>(null);
  const [flare, setFlare] = useState<{ count: number; message: string }>({ count: 0, message: "" });
  if (seen?.for !== snapshot) {
    const fresh = seen ? freshKeys(seen.keys, snapshot.active) : [];
    setSeen({ for: snapshot, keys: new Set(snapshot.active.map((item) => item.key)) });
    if (fresh.length > 0) {
      const newest = snapshot.active.find((item) => item.key === fresh[0]);
      setFlare((current) => ({ count: current.count + 1, message: `New alert: ${newest?.message ?? fresh[0]}` }));
    }
  }
  const worst = worstSeverity(snapshot.active);
  const count = snapshot.active.length;
  const showAlerts = () => {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    document.getElementById(ALERTS_SECTION_ID)?.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
    document.getElementById(ALERTS_TITLE_ID)?.focus({ preventScroll: true });
  };
  return (
    <>
      <button type="button" onClick={showAlerts} className="alert-badge" data-severity={worst ?? "clear"}>
        <span className="alert-badge-core" aria-hidden>
          {flare.count > 0 && <span key={flare.count} className="alert-badge-flare" />}
        </span>
        <span className="tabular-nums">{count === 0 ? "All clear" : `${count} ${count === 1 ? "alert" : "alerts"}`}</span>
        <span className="sr-only">, show alerts</span>
      </button>
      <span className="sr-only" role="status">
        {flare.message}
      </span>
    </>
  );
}
