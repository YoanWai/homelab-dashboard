"use client";

import { formatAge } from "@/lib/alerts";
import { changesHeadline, eventView, timelineOffset, type ContainerEvent, type StateTone } from "@/lib/containers";
import { useNowSeconds, usePolled } from "@/lib/use-live-series";

const EVENTS_POLL_MILLISECONDS = 30_000;
const TRACK_SECONDS = 24 * 3600;
const TONE_TEXT: Record<StateTone, string> = { running: "text-jade", warning: "text-ember", alarm: "text-rose", stopped: "text-dim" };

const eventKey = (change: ContainerEvent) => `${change.ts}-${change.container_id}-${change.event}`;
const clockTime = (timestamp: number) => new Date(timestamp * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

function DayTrack({ events, now }: { events: ContainerEvent[]; now: number }) {
  return (
    <div className="day-track" aria-hidden>
      <span className="day-track-sweep" />
      {events.map((change) => {
        const view = eventView(change);
        return (
          <span
            key={eventKey(change)}
            className={`day-track-tick ${TONE_TEXT[view.tone]}`}
            data-failed={view.exit?.failed || undefined}
            style={{ left: `${timelineOffset(change.ts, now, TRACK_SECONDS) * 100}%` }}
            title={`${change.name} ${view.label.toLowerCase()}, ${clockTime(change.ts)}`}
          />
        );
      })}
      <span className="absolute -bottom-5 left-0 text-[0.625rem] text-dim">24 h ago</span>
      <span className="absolute -bottom-5 right-0 text-[0.625rem] text-dim">now</span>
    </div>
  );
}

export function ContainerTimeline() {
  const now = useNowSeconds();
  const polled = usePolled<{ events: ContainerEvent[] }>(
    "/api/containers/events",
    EVENTS_POLL_MILLISECONDS,
    "Could not refresh recent changes. Showing the last known list.",
  );
  if (polled.missing) return null;
  const events = polled.data?.events ?? [];
  return (
    <section aria-labelledby="container-changes-title" className="panel-card fill-panel flex flex-col">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 pb-4">
        <h2 id="container-changes-title" className="text-lg font-medium text-mist">
          Recent changes
        </h2>
        {polled.data && (
          <p className="text-sm text-dim tabular-nums">
            {changesHeadline(events.length)}
          </p>
        )}
      </div>
      {polled.error && <p className="pb-3 text-sm text-ember">{polled.error}</p>}
      {polled.data === null ? (
        <p className="text-sm text-dim">Loading recent changes</p>
      ) : events.length === 0 ? (
        <p className="text-sm text-dim">No container started, stopped or restarted in the last 24 hours.</p>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col gap-8">
          {now !== null && <DayTrack events={events} now={now} />}
          <ol className="alert-timeline" data-fill tabIndex={0} aria-label="Container changes, newest first">
            {events.map((change) => {
              const view = eventView(change);
              return (
                <li key={eventKey(change)} className={`timeline-item ${TONE_TEXT[view.tone]}`}>
                  <span className="timeline-dot" aria-hidden />
                  <span className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
                    <span className="min-w-0 break-words text-sm text-mist [overflow-wrap:anywhere]">{change.name}</span>
                    <span className="text-xs">{view.label}</span>
                    {view.exit && (
                      <span className="exit-chip" data-failed={view.exit.failed || undefined}>
                        {view.exit.text}
                      </span>
                    )}
                    <time dateTime={new Date(change.ts * 1000).toISOString()} title={clockTime(change.ts)} className="ml-auto text-xs text-dim tabular-nums">
                      {now === null ? clockTime(change.ts) : `${formatAge(now - change.ts)} ago`}
                    </time>
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </section>
  );
}
