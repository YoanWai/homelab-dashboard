"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { ActionsProvider, EnvironmentSwitches } from "@/components/actions";
import { AlertBadge, AlertsPanel } from "@/components/alerts";
import { CiBadge, CiSection } from "@/components/ci";
import { ContainersSection, containerRowId } from "@/components/containers";
import { CustomCardsSection } from "@/components/custom-cards";
import { ChecksCard, HeartbeatsCard } from "@/components/heartbeats";
import { SignOut } from "@/components/sign-in";
import { Orrery, type Satellite } from "@/components/orrery";
import { OverviewTiles } from "@/components/overview-tiles";
import { Readouts } from "@/components/readouts";
import { StripChart, type StripLine } from "@/components/strip-chart";
import { openView, ViewNav } from "@/components/view-nav";
import {
  containerSeries,
  formatUptime,
  isRunning,
  projectColors,
  retainPresent,
  type ContainersSnapshot,
} from "@/lib/containers";
import type { ActionsSnapshot } from "@/lib/actions";
import type { AlertsSnapshot, ChecksSnapshot, Heartbeat } from "@/lib/alerts";
import type { CiSnapshot } from "@/lib/ci";
import type { CustomCardsSnapshot } from "@/lib/custom-cards";
import { DAY_SECONDS, formatBytes, formatBytesPerSecond, formatCelsius, formatLoad, formatPercent, formatPlain } from "@/lib/format";
import { useTweened } from "@/lib/motion";
import { PALETTE } from "@/lib/palette";
import { latestValue, SERIES, type CardSpec, type SeriesData } from "@/lib/series";
import type { Viewer } from "@/lib/session";
import { useContainers, useLiveSeries, usePolled, type ConnectionState } from "@/lib/use-live-series";
import { viewFromPath, type ViewId } from "@/lib/views";

const WINDOWS = [
  { seconds: 15 * 60, label: "15 min" },
  { seconds: 60 * 60, label: "1 hour" },
  { seconds: DAY_SECONDS, label: "24 hours" },
  { seconds: 7 * DAY_SECONDS, label: "Week" },
  { seconds: 30 * DAY_SECONDS, label: "Month" },
];

const CPU_LINES: StripLine[] = [{ name: SERIES.cpu, color: PALETTE.aurora }];
const MEMORY_LINES: StripLine[] = [{ name: SERIES.memoryUsed, color: PALETTE.ember }];
const NETWORK_LINES: StripLine[] = [
  { name: SERIES.receive, color: PALETTE.signal },
  { name: SERIES.transmit, color: PALETTE.signalSoft },
];
const TEMPERATURE_LINES: StripLine[] = [{ name: SERIES.temperature, color: PALETTE.ember }];
const LOAD_LINES: StripLine[] = [{ name: SERIES.load, color: PALETTE.aurora }];
const DISK_LINES: StripLine[] = [
  { name: SERIES.diskRead, color: PALETTE.jade },
  { name: SERIES.diskWrite, color: PALETTE.jadeSoft },
];
const METRIC_COLORS = [PALETTE.signal, PALETTE.aurora, PALETTE.jade, PALETTE.ember];
const ACTIONS_POLL_MILLISECONDS = 60_000;
const HISTORY_CHART_HEIGHT = 168;
const VIEW_SWITCH_MILLISECONDS = 150;
const STATUS_POLL_MILLISECONDS = 15_000;
const CI_POLL_MILLISECONDS = 10_000;
const formatShortBytes = (value: number) => formatBytes(value).replace(/\.0 /, " ");
const formatShortRate = (value: number) => formatShortBytes(value) + "/s";

function BigValue({ value, format, className }: { value?: number; format: (value: number) => string; className: string }) {
  const shown = useTweened(value);
  return (
    <span className={`text-3xl font-light tabular-nums md:text-4xl ${className}`}>
      {shown === undefined ? <span className="text-base text-dim">Waiting for data</span> : format(shown)}
    </span>
  );
}

function secondsSince(timestamp: number | null): number | null {
  return timestamp === null ? null : Math.max(0, Math.round((Date.now() - timestamp) / 1000));
}

function LiveStatus({ connection, lastEventAt }: { connection: ConnectionState; lastEventAt: number | null }) {
  const [elapsed, setElapsed] = useState<number | null>(null);
  useEffect(() => {
    const update = () => setElapsed(secondsSince(lastEventAt));
    let timer = 0;
    const start = () => {
      window.clearInterval(timer);
      timer = window.setInterval(update, 1000);
      update();
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") window.clearInterval(timer);
      else start();
    };
    const frame = requestAnimationFrame(() => {
      if (document.visibilityState === "visible") start();
    });
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      window.clearInterval(timer);
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [lastEventAt]);

  const isLive = connection === "live";
  const label = {
    connecting: "Connecting",
    live: "Live",
    reconnecting: "Reconnecting",
  }[connection];
  return (
    <p className="flex items-center gap-3 text-sm text-dim" aria-live="polite">
      <span className={`live-dot ${isLive ? "text-signal" : "text-ember"}`} aria-hidden>
        <span key={lastEventAt ?? 0} />
      </span>
      <span className="flex min-w-28 flex-col leading-tight">
        <span className={isLive ? "text-mist" : "text-ember"}>{label}</span>
        <span className="text-xs tabular-nums">{elapsed === null ? "Waiting for data" : `Updated ${elapsed} s ago`}</span>
      </span>
    </p>
  );
}

function RateLines({ first, second, labels, classes }: { first?: number; second?: number; labels: [string, string]; classes: [string, string] }) {
  return (
    <span className="flex flex-col gap-0.5 text-sm tabular-nums">
      <span className={classes[0]}>{labels[0]} {first === undefined ? "waiting for data" : formatBytesPerSecond(first)}</span>
      <span className={classes[1]}>{labels[1]} {second === undefined ? "waiting for data" : formatBytesPerSecond(second)}</span>
    </span>
  );
}

export function Dashboard({
  host,
  viewer,
  offerSignIn,
  canCopyPingUrls,
  metricCards,
  seriesNames,
  initial,
  initialWindowSeconds,
  initialContainers,
}: {
  host: string;
  viewer: Viewer;
  offerSignIn: boolean;
  canCopyPingUrls: boolean;
  metricCards: CardSpec[];
  seriesNames: string[];
  initial: SeriesData;
  initialWindowSeconds: number;
  initialContainers: ContainersSnapshot | null;
}) {
  const view = viewFromPath(usePathname()) ?? "overview";
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const alerts = usePolled<AlertsSnapshot>("/api/alerts", STATUS_POLL_MILLISECONDS, "Could not refresh alerts. Showing the last known state.");
  const heartbeats = usePolled<Heartbeat[]>("/api/heartbeats", STATUS_POLL_MILLISECONDS, "Could not refresh heartbeats. Showing the last known state.");
  const checks = usePolled<ChecksSnapshot>("/api/checks", STATUS_POLL_MILLISECONDS, "Could not refresh host checks. Showing the last known results.");
  const customCards = usePolled<CustomCardsSnapshot>("/api/custom-cards", STATUS_POLL_MILLISECONDS, "Could not refresh cards. Showing the last known cards.");
  const ci = usePolled<CiSnapshot>("/api/ci", CI_POLL_MILLISECONDS, "Could not refresh CI runners. Showing the last known state.");
  const actions = usePolled<ActionsSnapshot>("/api/actions", ACTIONS_POLL_MILLISECONDS, "Could not refresh actions.");
  const refreshActions = actions.refresh;
  const metricCharts = useMemo(
    () =>
      metricCards
        .flatMap((card) => card.series.map((name) => ({ name, title: `${card.title}, ${name.slice(card.plugin.length + 1)}` })))
        .map(({ name, title }, index) => ({ title, lines: [{ name, color: METRIC_COLORS[index % METRIC_COLORS.length] }] })),
    [metricCards],
  );
  const hasHeartbeats = (heartbeats.data?.length ?? 0) > 0;
  const hasChecks = checks.data?.configured === true;
  const { snapshot, refreshError, refresh: refreshContainers } = useContainers(initialContainers);
  const sources = useMemo(
    () => ({
      historyNames: [...seriesNames, ...[...expanded].flatMap((name) => Object.values(containerSeries(name)))],
      sparklineNames: (snapshot?.containers ?? []).filter(isRunning).flatMap((row) => {
        const series = containerSeries(row.name);
        return [series.cpu, series.memory];
      }),
      expanded,
    }),
    [seriesNames, expanded, snapshot],
  );
  const { data, windowSeconds, changeWindow, loadSeries, pruneContainers, connection, lastEventAt, historyError } =
    useLiveSeries(initial, initialWindowSeconds, sources);
  const [prunedFor, setPrunedFor] = useState(snapshot);
  if (snapshot !== prunedFor) {
    setPrunedFor(snapshot);
    if (snapshot?.available) {
      const present = new Set(snapshot.containers.map((row) => row.name));
      setExpanded((current) => retainPresent(current, present));
      pruneContainers(present);
    }
  }
  const refreshAfterAction = useCallback(() => {
    return Promise.all([refreshActions(), refreshContainers()]);
  }, [refreshActions, refreshContainers]);
  const latest = (name: string) => latestValue(data[name]);
  const uptime = latest(SERIES.uptime);

  const toggleContainer = useCallback(
    (name: string) => {
      const opening = !expanded.has(name);
      setExpanded((current) => {
        const next = new Set(current);
        if (opening) next.add(name);
        else next.delete(name);
        return next;
      });
      if (opening) loadSeries(Object.values(containerSeries(name)));
    },
    [expanded, loadSeries],
  );

  const showContainer = useCallback(
    (name: string) => {
      if (!expanded.has(name)) toggleContainer(name);
      openView("containers");
      const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.setTimeout(
        () => document.getElementById(containerRowId(name))?.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" }),
        VIEW_SWITCH_MILLISECONDS,
      );
    },
    [expanded, toggleContainer],
  );

  const colors = useMemo(() => projectColors(snapshot?.containers ?? []), [snapshot]);
  const satellites: Satellite[] = (snapshot?.available ? snapshot.containers : []).filter(isRunning).map((row) => {
    const series = containerSeries(row.name);
    return {
      name: row.name,
      color: colors.get(row.project) ?? PALETTE.mist,
      cpu: latest(series.cpu) ?? row.cpu_percent ?? undefined,
      memory: latest(series.memory) ?? row.memory_bytes ?? undefined,
    };
  });
  const memoryTotal = latest(SERIES.memoryTotal);
  const machine = {
    cpu: latest(SERIES.cpu),
    memoryUsed: latest(SERIES.memoryUsed),
    memoryTotal,
    disk: latest(SERIES.disk),
    diskRead: latest(SERIES.diskRead),
    diskWrite: latest(SERIES.diskWrite),
    receive: latest(SERIES.receive),
    transmit: latest(SERIES.transmit),
    temperature: latest(SERIES.temperature),
    battery: latest(SERIES.battery),
    load: latest(SERIES.load),
  };

  const hidden = new Set<ViewId>();
  if (alerts.missing && !hasHeartbeats && !hasChecks) hidden.add("health");
  if (customCards.data?.configured === false) hidden.add("services");
  if (snapshot === null) hidden.add("containers");
  if (ci.data?.configured === false) hidden.add("ci");
  const counts = {
    health: alerts.data?.active.length,
    ci: ci.data?.runners.filter((runner) => runner.status === "busy").length,
  };

  const renderView: Record<ViewId, () => ReactNode> = {
    overview: () => (
      <section className="grid gap-8 lg:grid-cols-[minmax(0,1.45fr)_minmax(22rem,1fr)] lg:items-center">
        <div className="orrery-frame aspect-square sm:aspect-[4/3]">
          <Orrery machine={machine} satellites={satellites} pulseKey={lastEventAt} onSelectSatellite={showContainer} />
        </div>
        <div className="flex flex-col gap-6">
          <Readouts
            readings={{
              ...machine,
              memoryPressure: latest(SERIES.memoryPressure),
              swap: latest(SERIES.swap),
            }}
          />
          <EnvironmentSwitches snapshot={snapshot} />
          <OverviewTiles alerts={alerts.data} checks={checks.data} cards={customCards.data} containers={snapshot} ci={ci.data} />
        </div>
      </section>
    ),
    health: () => (
      <div className="fill-row">
        {!alerts.missing && <AlertsPanel snapshot={alerts.data} error={alerts.error} />}
        {(hasHeartbeats || hasChecks) && (
          <div className="panel-column [&>:last-child]:flex-1">
            {heartbeats.data && hasHeartbeats && <HeartbeatsCard heartbeats={heartbeats.data} error={heartbeats.error} canCopy={canCopyPingUrls} />}
            {checks.data && hasChecks && <ChecksCard snapshot={checks.data} error={checks.error} />}
          </div>
        )}
      </div>
    ),
    services: () => customCards.data && <CustomCardsSection snapshot={customCards.data} error={customCards.error} />,
    containers: () =>
      snapshot && (
        <ContainersSection
          snapshot={snapshot}
          refreshError={refreshError}
          colors={colors}
          data={data}
          windowSeconds={windowSeconds}
          expanded={expanded}
          onToggle={toggleContainer}
        />
      ),
    ci: () => ci.data && <CiSection snapshot={ci.data} error={ci.error} signedIn={viewer.method !== "guest"} />,
    history: () => (
      <section aria-labelledby="history-title">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4">
          <h2 id="history-title" className="text-lg font-medium text-mist">
            History
          </h2>
          <div role="group" aria-label="Time window" className="flex max-w-full overflow-x-auto rounded-full border border-line bg-deep/60 p-1">
            {WINDOWS.map((option) => (
              <button
                key={option.seconds}
                type="button"
                aria-pressed={windowSeconds === option.seconds}
                onClick={() => changeWindow(option.seconds)}
                className="whitespace-nowrap rounded-full px-2 py-1.5 text-sm text-dim transition-colors hover:text-mist aria-pressed:bg-line sm:px-3.5 aria-pressed:text-mist"
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
        {historyError && <p className="pb-3 text-sm text-ember">{historyError}</p>}
        <div className="history-grid">
          <StripChart
            title="CPU"
            summary={<BigValue value={machine.cpu} format={formatPercent} className="text-aurora" />}
            lines={CPU_LINES}
            data={data}
            windowSeconds={windowSeconds}
            height={HISTORY_CHART_HEIGHT}
            formatValue={formatPercent}
            yMax={100}
          />
          <StripChart
            title="Memory"
            summary={<BigValue value={machine.memoryUsed} format={formatBytes} className="text-ember" />}
            lines={MEMORY_LINES}
            data={data}
            windowSeconds={windowSeconds}
            height={HISTORY_CHART_HEIGHT}
            formatValue={formatShortBytes}
            yMax={memoryTotal}
          />
          <StripChart
            title="Network"
            summary={<RateLines first={machine.receive} second={machine.transmit} labels={["In", "Out"]} classes={["text-signal", "text-signal-soft"]} />}
            lines={NETWORK_LINES}
            data={data}
            windowSeconds={windowSeconds}
            height={HISTORY_CHART_HEIGHT}
            formatValue={formatShortRate}
          />
          <StripChart
            title="Disk activity"
            summary={<RateLines first={machine.diskRead} second={machine.diskWrite} labels={["Read", "Write"]} classes={["text-jade", "text-jade-soft"]} />}
            lines={DISK_LINES}
            data={data}
            windowSeconds={windowSeconds}
            height={HISTORY_CHART_HEIGHT}
            formatValue={formatShortRate}
          />
          <StripChart
            title="Load, 1 minute average"
            summary={<BigValue value={latest(SERIES.load)} format={formatLoad} className="text-aurora" />}
            lines={LOAD_LINES}
            data={data}
            windowSeconds={windowSeconds}
            height={HISTORY_CHART_HEIGHT}
            formatValue={formatLoad}
          />
          {machine.temperature !== undefined && (
            <StripChart
              title="Temperature"
              summary={<BigValue value={machine.temperature} format={formatCelsius} className="text-ember" />}
              lines={TEMPERATURE_LINES}
              data={data}
              windowSeconds={windowSeconds}
              height={HISTORY_CHART_HEIGHT}
              formatValue={formatCelsius}
              yMax={100}
            />
          )}
          {metricCharts.map(({ title, lines }) => (
            <StripChart
              key={lines[0].name}
              title={title}
              summary={<BigValue value={latest(lines[0].name)} format={formatPlain} className="text-mist" />}
              lines={lines}
              data={data}
              windowSeconds={windowSeconds}
              height={HISTORY_CHART_HEIGHT}
              formatValue={formatPlain}
            />
          ))}
        </div>
      </section>
    ),
  };

  return (
    <ActionsProvider snapshot={actions.data} refresh={refreshAfterAction}>
      <div className="mx-auto flex w-full max-w-[100rem] flex-col gap-4 px-4 py-6 sm:px-8">
        <header className="intro-rise flex flex-wrap items-center justify-between gap-x-8 gap-y-2">
          <div className="page-title">
            <h1 className="truncate text-3xl font-semibold tracking-tight text-mist">{host}</h1>
            <p className="mt-1 text-sm text-dim">
              {uptime === undefined ? "Your home server, right now" : formatUptime(uptime)}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
            {alerts.data && <AlertBadge snapshot={alerts.data} />}
            {ci.data?.configured && <CiBadge snapshot={ci.data} />}
            <LiveStatus connection={connection} lastEventAt={lastEventAt} />
            {viewer.method === "password" && <SignOut />}
            {offerSignIn && (
              <Link href="/?sign-in" className="text-sm text-dim underline-offset-4 hover:text-mist hover:underline">
                Sign in
              </Link>
            )}
          </div>
        </header>
        <div className="view-bar">
          <ViewNav current={view} hidden={hidden} counts={counts} />
        </div>
        <div key={view} className="view-enter">
          {renderView[view]()}
        </div>
      </div>
    </ActionsProvider>
  );
}
