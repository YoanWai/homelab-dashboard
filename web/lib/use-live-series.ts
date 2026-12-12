"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { groupRows, mergeSeries, newestTimestamp, type StreamRow } from "@/lib/points";
import type { ContainersSnapshot } from "@/lib/containers";
import { fetchSeriesWindow, type SeriesData } from "@/lib/series";

const RETRY_MILLISECONDS = 5000;
const CONTAINERS_POLL_MILLISECONDS = 10_000;

export type ConnectionState = "connecting" | "live" | "reconnecting";

export function useLiveSeries(initial: SeriesData, initialWindowSeconds: number, historyNames: string[]) {
  const [data, setData] = useState<SeriesData>(initial);
  const [windowSeconds, setWindowSeconds] = useState(initialWindowSeconds);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [lastEventAt, setLastEventAt] = useState<number | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const windowRef = useRef(initialWindowSeconds);
  const dataRef = useRef(initial);
  const historyNamesRef = useRef(historyNames);

  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  useEffect(() => {
    historyNamesRef.current = historyNames;
  }, [historyNames]);

  const loadHistory = useCallback(async (seconds: number, names: string[]) => {
    try {
      const history = await fetchSeriesWindow("", names, seconds, { cache: "no-store" }, newestTimestamp(dataRef.current));
      setData((current) => mergeSeries(current, history, windowRef.current));
      setHistoryError(null);
    } catch (error) {
      console.error("loading history failed", error);
      setHistoryError("Could not load history. Showing live points only.");
    }
  }, []);

  const changeWindow = useCallback(
    (seconds: number) => {
      windowRef.current = seconds;
      setWindowSeconds(seconds);
      void loadHistory(seconds, historyNamesRef.current);
    },
    [loadHistory],
  );

  const loadSeries = useCallback((names: string[]) => void loadHistory(windowRef.current, names), [loadHistory]);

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
          void loadHistory(windowRef.current, historyNamesRef.current);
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
        setData((current) => mergeSeries(current, groupRows(rows), windowRef.current));
        setLastEventAt(Date.now());
      });
    };
    connect();
    return () => {
      window.clearTimeout(retryTimer);
      stream.close();
    };
  }, [loadHistory]);

  return { data, windowSeconds, changeWindow, loadSeries, connection, lastEventAt, historyError };
}

export function useContainers(initial: ContainersSnapshot | null) {
  const [snapshot, setSnapshot] = useState(initial);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const enabled = initial !== null;

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let timer = 0;
    const refresh = async () => {
      try {
        const response = await fetch("/api/containers", { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error(`containers responded ${response.status}`);
        setSnapshot(await response.json());
        setRefreshError(null);
      } catch (error) {
        if (controller.signal.aborted) return;
        console.error("refreshing containers failed", error);
        setRefreshError("Could not refresh containers. Showing the last known list.");
      }
    };
    const start = () => {
      window.clearInterval(timer);
      timer = window.setInterval(refresh, CONTAINERS_POLL_MILLISECONDS);
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        window.clearInterval(timer);
        return;
      }
      void refresh();
      start();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    if (document.visibilityState === "visible") start();
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [enabled]);

  return { snapshot, refreshError };
}
