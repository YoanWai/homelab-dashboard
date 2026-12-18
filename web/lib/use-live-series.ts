"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { DAY_SECONDS } from "@/lib/format";
import { dropReplaced, groupRows, mergeSeries, newestTimestamp, type StreamRow } from "@/lib/points";
import {
  pruneContainerSeries,
  seriesWindowSeconds,
  SPARKLINE_SECONDS,
  type ContainersSnapshot,
} from "@/lib/containers";
import { fetchSeriesWindow, type SeriesData } from "@/lib/series";
import { apiFetch } from "@/lib/session";

const RETRY_MILLISECONDS = 5000;
const AVERAGED_HISTORY_RELOAD_MILLISECONDS = 600_000;
const CONTAINERS_POLL_MILLISECONDS = 10_000;

export type ConnectionState = "connecting" | "live" | "reconnecting";

export type SeriesSources = {
  historyNames: string[];
  sparklineNames: string[];
  expanded: Set<string>;
};

export function useLiveSeries(initial: SeriesData, initialWindowSeconds: number, sources: SeriesSources) {
  const [data, setData] = useState<SeriesData>(initial);
  const [windowSeconds, setWindowSeconds] = useState(initialWindowSeconds);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [lastEventAt, setLastEventAt] = useState<number | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const windowRef = useRef(initialWindowSeconds);
  const dataRef = useRef(initial);
  const sourcesRef = useRef(sources);

  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  useEffect(() => {
    sourcesRef.current = sources;
  }, [sources]);

  const merge = useCallback(
    (current: SeriesData, incoming: SeriesData) =>
      mergeSeries(current, incoming, windowRef.current, (name) =>
        seriesWindowSeconds(name, windowRef.current, sourcesRef.current.expanded),
      ),
    [],
  );

  const loadHistory = useCallback(async (seconds: number, names: string[]) => {
    if (names.length === 0) return;
    try {
      const history = await fetchSeriesWindow("", names, seconds, { cache: "no-store" }, newestTimestamp(dataRef.current));
      const isAveraged = seconds > DAY_SECONDS;
      if (isAveraged && windowRef.current !== seconds) return;
      setData((current) => merge(isAveraged ? dropReplaced(current, history, SPARKLINE_SECONDS) : current, history));
      setHistoryError(null);
    } catch (error) {
      console.error("loading history failed", error);
      setHistoryError("Could not load history. Showing live points only.");
    }
  }, [merge]);

  const changeWindow = useCallback(
    (seconds: number) => {
      windowRef.current = seconds;
      setWindowSeconds(seconds);
      void loadHistory(seconds, sourcesRef.current.historyNames);
    },
    [loadHistory],
  );

  useEffect(() => {
    if (windowSeconds <= DAY_SECONDS) return;
    const timer = window.setInterval(
      () => void loadHistory(windowSeconds, sourcesRef.current.historyNames),
      AVERAGED_HISTORY_RELOAD_MILLISECONDS,
    );
    return () => window.clearInterval(timer);
  }, [windowSeconds, loadHistory]);

  const loadSeries = useCallback((names: string[]) => void loadHistory(windowRef.current, names), [loadHistory]);

  const pruneContainers = useCallback(
    (present: Set<string>) => setData((current) => pruneContainerSeries(current, present)),
    [],
  );

  useEffect(() => {
    let stream: EventSource;
    let retryTimer = 0;
    let lostConnection = false;
    const connect = () => {
      stream = new EventSource("/api/stream");
      stream.onopen = () => {
        setConnection("live");
        if (lostConnection) {
          lostConnection = false;
          void loadHistory(windowRef.current, sourcesRef.current.historyNames);
          void loadHistory(SPARKLINE_SECONDS, sourcesRef.current.sparklineNames);
        }
      };
      stream.onerror = () => {
        lostConnection = true;
        setConnection("reconnecting");
        // The browser retries on its own only while the stream stays open; an error response closes it for good.
        if (stream.readyState === EventSource.CLOSED) {
          retryTimer = window.setTimeout(connect, RETRY_MILLISECONDS);
        }
      };
      stream.addEventListener("points", (event) => {
        const rows: StreamRow[] = JSON.parse((event as MessageEvent<string>).data);
        setData((current) => merge(current, groupRows(rows)));
        setLastEventAt(Date.now());
      });
    };
    connect();
    return () => {
      window.clearTimeout(retryTimer);
      stream.close();
    };
  }, [loadHistory, merge]);

  return { data, windowSeconds, changeWindow, loadSeries, pruneContainers, connection, lastEventAt, historyError };
}

export function useContainers(initial: ContainersSnapshot | null) {
  const [snapshot, setSnapshot] = useState(initial);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const enabled = initial !== null;
  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const refreshNow = useCallback(() => refreshRef.current(), []);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let inFlight = false;
    const refresh = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const response = await apiFetch("/api/containers", { signal: controller.signal });
        if (!response.ok) throw new Error(`containers responded ${response.status}`);
        setSnapshot(await response.json());
        setRefreshError(null);
      } catch (error) {
        if (controller.signal.aborted) return;
        console.error("refreshing containers failed", error);
        setRefreshError("Could not refresh containers. Showing the last known list.");
      } finally {
        inFlight = false;
      }
    };
    refreshRef.current = refresh;
    const stop = onWhileVisible(() => void refresh(), CONTAINERS_POLL_MILLISECONDS);
    return () => {
      controller.abort();
      stop();
    };
  }, [enabled]);

  return { snapshot, refreshError, refresh: refreshNow };
}

export type Polled<T> = { data: T | null; error: string | null; missing: boolean; refresh: () => Promise<void> };

function onWhileVisible(task: () => void, intervalMs: number) {
  let timer = 0;
  const start = () => {
    window.clearInterval(timer);
    task();
    timer = window.setInterval(task, intervalMs);
  };
  const onVisibilityChange = () => {
    if (document.visibilityState === "hidden") window.clearInterval(timer);
    else start();
  };
  document.addEventListener("visibilitychange", onVisibilityChange);
  const frame = requestAnimationFrame(() => {
    if (document.visibilityState === "visible") start();
  });
  return () => {
    cancelAnimationFrame(frame);
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisibilityChange);
  };
}

export function usePolled<T>(path: string, intervalMs: number, failureMessage: string): Polled<T> {
  const [state, setState] = useState<Omit<Polled<T>, "refresh">>({ data: null, error: null, missing: false });
  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const refreshNow = useCallback(() => refreshRef.current(), []);

  useEffect(() => {
    const controller = new AbortController();
    let inFlight = false;
    const refresh = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const response = await apiFetch(path, { signal: controller.signal });
        if (response.status === 404) {
          setState({ data: null, error: null, missing: true });
          return;
        }
        if (!response.ok) throw new Error(`${path} responded ${response.status}`);
        const data: T = await response.json();
        setState({ data, error: null, missing: false });
      } catch (error) {
        if (controller.signal.aborted) return;
        console.error(`polling ${path} failed`, error);
        setState((current) => ({ ...current, error: failureMessage }));
      } finally {
        inFlight = false;
      }
    };
    refreshRef.current = refresh;
    const stop = onWhileVisible(() => void refresh(), intervalMs);
    return () => {
      controller.abort();
      stop();
    };
  }, [path, intervalMs, failureMessage]);

  return { ...state, refresh: refreshNow };
}

const nowListeners = new Set<() => void>();
let nowSeconds: number | null = null;
let stopNowTicker: (() => void) | null = null;

function subscribeNow(listener: () => void) {
  nowListeners.add(listener);
  if (nowListeners.size === 1) {
    stopNowTicker = onWhileVisible(() => {
      nowSeconds = Date.now() / 1000;
      nowListeners.forEach((notify) => notify());
    }, 1000);
  }
  return () => {
    nowListeners.delete(listener);
    if (nowListeners.size === 0) {
      stopNowTicker?.();
      stopNowTicker = null;
    }
  };
}

export function useNowSeconds(): number | null {
  return useSyncExternalStore(subscribeNow, () => nowSeconds, () => null);
}
