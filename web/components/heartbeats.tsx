"use client";

import { useEffect, useRef, useState } from "react";
import {
  formatAge,
  intervalBars,
  MASKED_PING_PATH,
  pingUrl,
  type ChecksSnapshot,
  type Heartbeat,
  type HeartbeatState,
} from "@/lib/alerts";
import { useNowSeconds } from "@/lib/use-live-series";

const STATE_TEXT: Record<HeartbeatState, string> = { up: "text-jade", late: "text-ember", down: "text-rose", new: "text-dim" };
const STATE_DOT_TONE: Record<HeartbeatState, string> = { up: "running", late: "warning", down: "alarm", new: "stopped" };
const STATE_LABEL: Record<HeartbeatState, string> = { up: "Up", late: "Late", down: "Down", new: "Waiting for the first ping" };
const BAR_COLOR: Record<HeartbeatState, string> = { up: "bg-jade text-jade", late: "bg-ember text-ember", down: "bg-rose text-rose", new: "bg-dim text-dim" };
const COPY_LABEL = { idle: "Copy ping URL", copied: "Copied", failed: "Copy failed" };

async function copyText(text: string) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  // The Clipboard API exists only on secure origins, and a home dashboard is often plain HTTP on the LAN.
  const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.append(area);
  area.select();
  const copied = document.execCommand("copy");
  area.remove();
  previousFocus?.focus();
  if (!copied) throw new Error("copy command was refused");
}

function CopyPingUrl({ name }: { name: string }) {
  const [status, setStatus] = useState<keyof typeof COPY_LABEL>("idle");
  const [copying, setCopying] = useState(false);
  const resetTimer = useRef(0);
  useEffect(() => () => window.clearTimeout(resetTimer.current), []);
  const copy = async () => {
    setCopying(true);
    window.clearTimeout(resetTimer.current);
    try {
      const response = await fetch(`/api/heartbeats/${encodeURIComponent(name)}/url`, { cache: "no-store" });
      if (!response.ok) throw new Error(`ping url responded ${response.status}`);
      const { path }: { path: string } = await response.json();
      await copyText(pingUrl(window.location.origin, path));
      setStatus("copied");
    } catch (error) {
      console.error("copying the ping url failed", error);
      setStatus("failed");
    } finally {
      setCopying(false);
    }
    resetTimer.current = window.setTimeout(() => setStatus("idle"), 2500);
  };
  return (
    <button
      type="button"
      onClick={copy}
      disabled={copying}
      className="copy-button"
      data-status={status}
      aria-label={status === "idle" ? `Copy ping URL for ${name}` : COPY_LABEL[status]}
    >
      <svg viewBox="0 0 16 16" className="size-3.5" aria-hidden>
        {status === "copied" ? (
          <path d="M3 8.5l3 3 7-7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        ) : (
          <>
            <rect x="5" y="5" width="8.5" height="8.5" rx="2" fill="none" stroke="currentColor" strokeWidth="1.4" />
            <path d="M10.5 3.5V3a1.5 1.5 0 0 0-1.5-1.5H4A1.5 1.5 0 0 0 2.5 3v5A1.5 1.5 0 0 0 4 9.5h.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
          </>
        )}
      </svg>
      <span aria-live="polite">{COPY_LABEL[status]}</span>
    </button>
  );
}

function IntervalStrip({ heartbeat }: { heartbeat: Heartbeat }) {
  const bars = intervalBars(heartbeat.recent_intervals, heartbeat.period_seconds, heartbeat.grace_seconds);
  if (bars.length === 0) return <p className="text-xs text-dim">Intervals show here after two pings.</p>;
  const lateCount = bars.filter((bar) => bar.tone !== "up").length;
  return (
    <div
      className="interval-strip"
      role="img"
      aria-label={`Last ${bars.length} intervals between pings, ${lateCount === 0 ? "all on time" : `${lateCount} late`}`}
    >
      <span className="interval-limit" aria-hidden />
      {bars.map((bar, index) => (
        <span
          key={index}
          className={`interval-bar ${BAR_COLOR[bar.tone]}`}
          style={{ height: `${Math.max(8, bar.height * 100)}%`, animationDelay: `${index * 35}ms` }}
          title={`${formatAge(bar.seconds)} between pings`}
        />
      ))}
    </div>
  );
}

function HeartbeatItem({ heartbeat, now, origin, canCopy }: { heartbeat: Heartbeat; now: number | null; origin: string; canCopy: boolean }) {
  const tone = heartbeat.state;
  return (
    <li className="flex flex-col gap-3 border-t border-line/70 py-4 first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex items-center gap-3">
        <span className={`relative shrink-0 ${STATE_TEXT[tone]}`} aria-hidden>
          <span className="state-dot block" data-tone={STATE_DOT_TONE[tone]} />
          {heartbeat.last_ping !== null && <span key={heartbeat.last_ping} className="ping-ring" />}
        </span>
        <span className="min-w-0 flex-1 truncate font-medium text-mist">{heartbeat.name}</span>
        <span className={`shrink-0 text-sm ${STATE_TEXT[tone]}`}>{STATE_LABEL[tone]}</span>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 pl-6 text-xs text-dim tabular-nums">
        <span>{heartbeat.last_ping === null || now === null ? "No ping yet" : `Last ping ${formatAge(now - heartbeat.last_ping)} ago`}</span>
        <span>Expected every {formatAge(heartbeat.period_seconds)}</span>
        {heartbeat.grace_seconds > 0 && <span>Grace {formatAge(heartbeat.grace_seconds)}</span>}
      </div>
      <div className="pl-6">
        <IntervalStrip heartbeat={heartbeat} />
      </div>
      <div className="flex min-w-0 items-center gap-3 pl-6">
        <code className="min-w-0 flex-1 truncate text-xs text-dim">
          {origin}
          {MASKED_PING_PATH}
        </code>
        {canCopy && <CopyPingUrl name={heartbeat.name} />}
      </div>
    </li>
  );
}

export function HeartbeatsCard({ heartbeats, error, canCopy }: { heartbeats: Heartbeat[]; error: string | null; canCopy: boolean }) {
  const now = useNowSeconds();
  const upCount = heartbeats.filter((item) => item.state === "up").length;
  return (
    <section aria-labelledby="heartbeats-title" className="panel-card">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 pb-4">
        <h2 id="heartbeats-title" className="text-lg font-medium text-mist">
          Heartbeats
        </h2>
        <p className="text-sm text-dim tabular-nums">
          {upCount} of {heartbeats.length} checking in on time
        </p>
      </div>
      {error && <p className="pb-3 text-sm text-ember">{error}</p>}
      <ul>
        {heartbeats.map((heartbeat) => (
          <HeartbeatItem key={heartbeat.name} heartbeat={heartbeat} now={now} origin={window.location.origin} canCopy={canCopy} />
        ))}
      </ul>
    </section>
  );
}

export function ChecksCard({ snapshot, error }: { snapshot: ChecksSnapshot; error: string | null }) {
  const now = useNowSeconds();
  const checks = [...snapshot.checks].sort((first, second) => Number(first.ok) - Number(second.ok));
  const age = snapshot.generated_at === null || now === null ? null : formatAge(now - snapshot.generated_at);
  const failing = checks.filter((check) => !check.ok).length;
  return (
    <section aria-labelledby="checks-title" className="panel-card flex flex-col">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 pb-4">
        <h2 id="checks-title" className="text-lg font-medium text-mist">
          Host checks
        </h2>
        <p className="text-sm text-dim tabular-nums">{failing === 0 ? `${checks.length} passing` : `${failing} of ${checks.length} failing`}</p>
      </div>
      {error && <p className="pb-3 text-sm text-ember">{error}</p>}
      {snapshot.stale ? (
        <p className="pb-3 text-sm text-ember">
          {snapshot.error
            ? `The checks file cannot be read (${snapshot.error}). Showing the last results.`
            : `The checks file is stale${age === null ? "" : `, last written ${age} ago`}. Is the host script still running?`}
        </p>
      ) : (
        age !== null && <p className="pb-3 text-xs text-dim tabular-nums">Written by the host {age} ago</p>
      )}
      {checks.length === 0 ? (
        <p className="text-sm text-dim">The checks file has no entries yet.</p>
      ) : (
        <ul className="check-grid">
          {checks.map((check) => (
            <li key={check.key} className="check-item" data-failing={!check.ok || undefined}>
              <span
                className={`state-dot shrink-0 ${check.ok ? "text-jade" : check.severity === "critical" ? "text-rose" : "text-ember"}`}
                data-tone={check.ok ? "running" : "alarm"}
                aria-hidden
              />
              <span className="flex min-w-0 flex-col">
                <span className="text-mist">
                  {check.key}
                  <span className="sr-only">{check.ok ? ", passing" : ", failing"}</span>
                </span>
                {check.message !== "ok" && <span className="break-words text-xs text-dim">{check.message}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
