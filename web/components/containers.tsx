"use client";

import { useId, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { ActionButton, ActionLog, useActions } from "@/components/actions";
import { ContainerTimeline } from "@/components/container-timeline";
import { StripChart, type StripLine } from "@/components/strip-chart";
import { containerActions } from "@/lib/actions";
import {
  containerSeries,
  groupContainers,
  isRunning,
  memoryTotal,
  portHref,
  sharedNetworkLabel,
  splitColumns,
  sparklinePath,
  SPARKLINE_SECONDS,
  stateTone,
  unavailableHeadline,
  type ContainerRow,
  type ContainersSnapshot,
  type PortBinding,
  type SortKey,
  type StateTone,
} from "@/lib/containers";
import { formatBytes, formatBytesPerSecond, formatCpuShare } from "@/lib/format";
import { PALETTE } from "@/lib/palette";
import { latestValue, type SeriesData } from "@/lib/series";

// The recent changes panel under the first column is about as tall as this many container rows.
const TIMELINE_ROWS = 4;
const SPARKLINE_WIDTH = 120;
const SPARKLINE_HEIGHT = 24;
const SORT_OPTIONS: { key: SortKey; label: string }[] = [
  { key: "cpu", label: "CPU" },
  { key: "memory", label: "Memory" },
];
const TONE_CLASSES: Record<StateTone, string> = {
  running: "text-jade",
  warning: "text-ember",
  alarm: "text-rose",
  stopped: "text-dim",
};
const formatShortRate = (value: number) => formatBytesPerSecond(value).replace(/\.0 /, " ");
const ignoreHostnameChanges = () => () => {};

function usePageHostname(): string | null {
  return useSyncExternalStore(ignoreHostnameChanges, () => window.location.hostname, () => null);
}

function PortChip({ port, hostname }: { port: PortBinding; hostname: string | null }) {
  const href = hostname === null ? null : portHref(port, hostname);
  const label = (
    <>
      {port.public}
      {port.private !== port.public && (
        <>
          <span aria-hidden> → </span>
          <span className="sr-only"> to </span>
          {port.private}
        </>
      )}
      {port.type !== "tcp" && <span className="text-dim">/{port.type}</span>}
    </>
  );
  if (href === null) {
    return (
      <span className="port-chip" title={`Published on ${port.ip}`}>
        {label}
      </span>
    );
  }
  return (
    <a className="port-chip" data-link href={href} target="_blank" rel="noopener noreferrer" title={`Open ${href}`}>
      {label}
      <svg viewBox="0 0 12 12" className="size-2.5" aria-hidden>
        <path d="M4.5 2.5h5v5M9.5 2.5l-7 7" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="sr-only">, opens in a new tab</span>
    </a>
  );
}

function PortChips({ row }: { row: ContainerRow }) {
  const hostname = usePageHostname();
  if (row.ports.length === 0 && row.extra_ports.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-1.5 pb-3 pl-[2.125rem] pr-2" aria-label={`Ports of ${row.name}`}>
      {row.ports.map((port) => (
        <li key={`${port.public}-${port.private}-${port.type}`}>
          <PortChip port={port} hostname={hostname} />
        </li>
      ))}
      {row.extra_ports.map((port) => (
        <li key={`extra-${port}`}>
          <span className="port-chip" data-extra title="Port from the container label">
            {port}
          </span>
        </li>
      ))}
    </ul>
  );
}

function recentPoints(data: SeriesData, name: string) {
  const points = data[name] ?? [];
  const newest = points.at(-1)?.[0] ?? 0;
  return points.filter(([timestamp]) => timestamp >= newest - SPARKLINE_SECONDS);
}

function Sparkline({
  data,
  name,
  color,
  minimumMax,
  fromLowest = false,
}: {
  data: SeriesData;
  name: string;
  color: string;
  minimumMax: number;
  fromLowest?: boolean;
}) {
  const gradientId = useId();
  const line = sparklinePath(recentPoints(data, name), SPARKLINE_WIDTH, SPARKLINE_HEIGHT, minimumMax, fromLowest);
  return (
    <svg
      viewBox={`0 0 ${SPARKLINE_WIDTH} ${SPARKLINE_HEIGHT}`}
      preserveAspectRatio="none"
      className="h-6 w-full overflow-visible"
      aria-hidden
    >
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.35" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {line && (
        <>
          <path
            className="sparkline-path"
            d={`${line} L${SPARKLINE_WIDTH} ${SPARKLINE_HEIGHT} L0 ${SPARKLINE_HEIGHT} Z`}
            fill={`url(#${gradientId})`}
          />
          <path
            className="sparkline-path"
            d={line}
            fill="none"
            stroke={color}
            strokeWidth="1.5"
            vectorEffect="non-scaling-stroke"
            style={{ filter: `drop-shadow(0 0 3px ${color})` }}
          />
        </>
      )}
    </svg>
  );
}

function Metric({ label, value, children }: { label: string; value: string; children?: ReactNode }) {
  return (
    <span className="flex min-w-0 flex-col gap-1">
      <span className="flex items-baseline gap-1.5 whitespace-nowrap text-sm tabular-nums text-mist">
        <span className="text-xs text-dim md:sr-only">{label}</span>
        {value}
      </span>
      {children}
    </span>
  );
}

function ContainerCharts({
  name,
  networkLabel,
  data,
  windowSeconds,
}: {
  name: string;
  networkLabel: string | null;
  data: SeriesData;
  windowSeconds: number;
}) {
  const series = containerSeries(name);
  const lines = useMemo(
    () => ({
      cpu: [{ name: series.cpu, color: PALETTE.aurora }] as StripLine[],
      memory: [{ name: series.memory, color: PALETTE.ember }] as StripLine[],
      network: [
        { name: series.receive, color: PALETTE.signal },
        { name: series.transmit, color: PALETTE.signalSoft },
      ] as StripLine[],
    }),
    [series.cpu, series.memory, series.receive, series.transmit],
  );
  const latest = (seriesName: string) => latestValue(data[seriesName]);
  const cpu = latest(series.cpu);
  const memory = latest(series.memory);
  const receive = latest(series.receive);
  const transmit = latest(series.transmit);
  return (
    <div className="intro-rise pb-2 pl-0 [animation-duration:500ms] md:pl-7">
      <StripChart
        title="CPU, share of one core"
        summary={<span className="text-2xl font-light tabular-nums text-aurora">{cpu === undefined ? "..." : formatCpuShare(cpu)}</span>}
        lines={lines.cpu}
        data={data}
        windowSeconds={windowSeconds}
        formatValue={formatCpuShare}
      />
      <StripChart
        title="Memory"
        summary={<span className="text-2xl font-light tabular-nums text-ember">{memory === undefined ? "..." : formatBytes(memory)}</span>}
        lines={lines.memory}
        data={data}
        windowSeconds={windowSeconds}
        formatValue={formatBytes}
      />
      {networkLabel === null && (
        <StripChart
          title="Network"
          summary={
            <span className="flex flex-col gap-0.5 text-sm tabular-nums">
              <span className="text-signal">In {receive === undefined ? "waiting" : formatBytesPerSecond(receive)}</span>
              <span className="text-signal-soft">Out {transmit === undefined ? "waiting" : formatBytesPerSecond(transmit)}</span>
            </span>
          }
          lines={lines.network}
          data={data}
          windowSeconds={windowSeconds}
          formatValue={formatShortRate}
        />
      )}
    </div>
  );
}

function ContainerActions({ row }: { row: ContainerRow }) {
  const { containers } = useActions();
  if (!containers.includes(row.name)) return null;
  return (
    <div className="flex flex-wrap gap-2 pb-3 pl-[2.125rem] pr-2">
      {containerActions(row.name, isRunning(row)).map((request) => (
        <ActionButton key={request.path} request={request} />
      ))}
    </div>
  );
}

export const containerRowId = (name: string) => `container-${name}`;

function ContainerItem({
  row,
  data,
  windowSeconds,
  expanded,
  onToggle,
}: {
  row: ContainerRow;
  data: SeriesData;
  windowSeconds: number;
  expanded: boolean;
  onToggle: (name: string) => void;
}) {
  const series = containerSeries(row.name);
  const running = isRunning(row);
  const live = (name: string, fallback: number | null) => (running ? (latestValue(data[name]) ?? fallback ?? undefined) : undefined);
  const cpu = live(series.cpu, row.cpu_percent);
  const memory = live(series.memory, row.memory_bytes);
  const receive = live(series.receive, row.rx_bytes_per_s);
  const transmit = live(series.transmit, row.tx_bytes_per_s);
  const tone = stateTone(row);
  const networkLabel = sharedNetworkLabel(row);
  const panelId = `${containerRowId(row.name)}-charts`;
  return (
    <li id={containerRowId(row.name)} className="scroll-mt-20 border-t border-line/70 first:border-t-0">
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => onToggle(row.name)}
        className={`container-row w-full rounded-xl px-2 py-3 text-left transition-colors hover:bg-deep/70 ${running ? "" : "opacity-55"}`}
      >
        <span className={`state-dot [grid-area:dot] ${TONE_CLASSES[tone]}`} data-tone={tone} aria-hidden />
        <span className="flex min-w-0 flex-col [grid-area:name]">
          <span className="font-medium text-mist [overflow-wrap:anywhere]">{row.name}</span>
          {row.description && row.description !== row.project_description && (
            <span className="truncate text-xs text-mist/70">{row.description}</span>
          )}
          <span className="flex min-w-0 gap-3 text-xs text-dim">
            <span className="truncate">{row.image}</span>
            <span className={`shrink-0 ${tone === "alarm" ? "text-rose" : ""}`}>{row.status}</span>
          </span>
        </span>
        {running && (
          <span className="grid grid-cols-2 gap-4 [grid-area:metrics] sm:grid-cols-3">
            <Metric label="CPU" value={cpu === undefined ? "..." : formatCpuShare(cpu)}>
              <Sparkline data={data} name={series.cpu} color={PALETTE.aurora} minimumMax={5} />
            </Metric>
            <Metric label="Memory" value={memory === undefined ? "..." : formatBytes(memory)}>
              <Sparkline data={data} name={series.memory} color={PALETTE.ember} minimumMax={1024 ** 2} fromLowest />
            </Metric>
            {networkLabel ? (
              <span className="col-span-2 flex min-w-0 items-center text-xs text-dim sm:col-span-1 sm:truncate">{networkLabel}</span>
            ) : (
              <span className="col-span-2 flex min-w-0 flex-row gap-4 text-xs tabular-nums sm:col-span-1 sm:flex-col sm:justify-center sm:gap-0.5">
                <span className="truncate text-signal">In {receive === undefined ? "..." : formatShortRate(receive)}</span>
                <span className="truncate text-signal-soft">Out {transmit === undefined ? "..." : formatShortRate(transmit)}</span>
              </span>
            )}
          </span>
        )}
        <svg viewBox="0 0 16 16" className="chevron size-4 text-dim [grid-area:chevron]" aria-hidden>
          <path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span className="sr-only">{expanded ? "Hide charts" : "Show charts"}</span>
      </button>
      <PortChips row={row} />
      {expanded && (
        <div id={panelId}>
          <ContainerActions row={row} />
          <ContainerCharts name={row.name} networkLabel={networkLabel} data={data} windowSeconds={windowSeconds} />
        </div>
      )}
    </li>
  );
}

export function ContainersSection({
  snapshot,
  refreshError,
  colors,
  data,
  windowSeconds,
  expanded,
  onToggle,
}: {
  snapshot: ContainersSnapshot;
  refreshError: string | null;
  colors: Map<string | null, string>;
  data: SeriesData;
  windowSeconds: number;
  expanded: Set<string>;
  onToggle: (name: string) => void;
}) {
  const [sortKey, setSortKey] = useState<SortKey>("cpu");
  const hasActionLog = useActions().recent.length > 0;
  const groups = groupContainers(snapshot.containers, sortKey, (row, key) => {
    const series = containerSeries(row.name);
    return isRunning(row) ? latestValue(data[key === "cpu" ? series.cpu : series.memory]) : undefined;
  });
  const liveMemory = (row: ContainerRow) => latestValue(data[containerSeries(row.name).memory]) ?? row.memory_bytes ?? undefined;
  const runningCount = snapshot.containers.filter(isRunning).length;
  const stoppedCount = snapshot.containers.length - runningCount;

  return (
    <section aria-labelledby="containers-title" className="intro-rise [animation-delay:850ms]">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-4">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h2 id="containers-title" className="text-lg font-medium text-mist">
            Containers
          </h2>
          {snapshot.available && (
            <p className="text-sm text-dim tabular-nums">
              {runningCount} running{stoppedCount > 0 && `, ${stoppedCount} stopped`}
            </p>
          )}
        </div>
        {snapshot.available && snapshot.containers.length > 0 && (
          <div role="group" aria-label="Sort containers by" className="flex items-center gap-2 text-sm text-dim">
            <span aria-hidden>Sort by</span>
            <div className="flex rounded-full border border-line bg-deep/60 p-1">
              {SORT_OPTIONS.map((option) => (
                <button
                  key={option.key}
                  type="button"
                  aria-pressed={sortKey === option.key}
                  onClick={() => setSortKey(option.key)}
                  className="rounded-full px-3.5 py-1.5 text-sm text-dim transition-colors hover:text-mist aria-pressed:bg-line aria-pressed:text-mist"
                >
                  {option.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
      {refreshError && <p className="pb-3 text-sm text-ember">{refreshError}</p>}

      {!snapshot.available ? (
        <div role="status" className="flex items-start gap-4 rounded-2xl border border-ember/40 bg-deep/60 p-5">
          <span className="live-dot mt-1.5 shrink-0 text-ember" aria-hidden>
            <span key={snapshot.error} />
          </span>
          <div className="flex min-w-0 flex-col gap-1">
            <p className="font-medium text-ember">{unavailableHeadline(snapshot)}</p>
            <p className="text-sm text-mist">Host readings keep updating. The dashboard checks Docker again every 10 seconds.</p>
            {snapshot.error && snapshot.error_kind !== "collector_error" && (
              <p className="break-words text-xs text-dim">{snapshot.error}</p>
            )}
          </div>
        </div>
      ) : snapshot.containers.length === 0 ? (
        <p className="rounded-2xl border border-line bg-deep/60 p-5 text-sm text-dim">
          No containers yet. Start one and it shows up here within 10 seconds.
        </p>
      ) : (
        <div className="container-columns">
          {splitColumns(groups, hasActionLog ? 0 : TIMELINE_ROWS).map((column, columnIndex) => (
            <div key={columnIndex} className="panel-column">
              <div data-repeated={columnIndex > 0 || undefined} className="hidden px-2 text-xs text-dim md:grid md:grid-cols-[0.75rem_minmax(0,1.3fr)_minmax(0,2.7fr)_1rem] md:gap-x-3.5" aria-hidden>
                <span />
                <span>Name and image</span>
                <span className="grid grid-cols-3 gap-4">
                  <span>CPU, last 15 min</span>
                  <span>Memory, last 15 min</span>
                  <span>Network</span>
                </span>
              </div>
              {column.map((group) => {
                const color = colors.get(group.project) ?? PALETTE.mist;
                const headingId = `project-${group.project ?? "standalone"}`;
                const projectMemory = memoryTotal(group.rows, liveMemory);
                const projectDescription = group.rows[0].project_description;
                return (
                  <div key={group.project ?? ""} role="group" aria-labelledby={headingId}>
                    <h3 id={headingId} className="flex items-center gap-2.5 px-2 pb-1 text-sm font-medium" style={{ color }}>
                      <span className="size-2 rotate-45 rounded-[2px]" style={{ background: color, boxShadow: `0 0 8px ${color}` }} aria-hidden />
                      <span className="min-w-0 truncate">{group.project ?? "Not in a compose project"}</span>
                      <span className="text-xs font-normal text-dim tabular-nums">{group.rows.length}</span>
                      {projectMemory !== undefined && (
                        <span className="ml-auto text-xs font-normal text-dim tabular-nums">
                          <span className="text-ember/90">{formatBytes(projectMemory)}</span> memory
                        </span>
                      )}
                    </h3>
                    {group.project !== null && projectDescription && (
                      <p className="truncate px-2 pb-1 pl-[1.375rem] text-xs text-dim">{projectDescription}</p>
                    )}
                    <ul>
                      {group.rows.map((row) => (
                        <ContainerItem
                          key={row.id}
                          row={row}
                          data={data}
                          windowSeconds={windowSeconds}
                          expanded={expanded.has(row.name)}
                          onToggle={onToggle}
                        />
                      ))}
                    </ul>
                  </div>
                );
              })}
              {columnIndex === 0 ? <ContainerTimeline /> : <ActionLog />}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
