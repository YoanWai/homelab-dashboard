"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { groupRows, mergeSeries, newestTimestamp, type StreamRow } from "@/lib/points";
import { fetchSeriesWindow, type SeriesData } from "@/lib/series";

const RETRY_MILLISECONDS = 5000;

export type ConnectionState = "connecting" | "live" | "reconnecting";

export function useLiveSeries(names: string[], initial: SeriesData, initialWindowSeconds: number) {
  const [data, setData] = useState<SeriesData>(initial);
  const [windowSeconds, setWindowSeconds] = useState(initialWindowSeconds);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [lastEventAt, setLastEventAt] = useState<number | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const windowRef = useRef(initialWindowSeconds);
  const dataRef = useRef(initial);

  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  const loadHistory = useCallback(
    async (seconds: number) => {
      try {
        const history = await fetchSeriesWindow("", names, seconds, { cache: "no-store" }, newestTimestamp(dataRef.current));
        setData((current) => mergeSeries(current, history, windowRef.current));
        setHistoryError(null);
      } catch (error) {
        console.error("loading history failed", error);
        setHistoryError("Could not load history. Showing live points only.");
      }
    },
    [names],
  );

  const changeWindow = useCallback(
    (seconds: number) => {
      windowRef.current = seconds;
      setWindowSeconds(seconds);
      void loadHistory(seconds);
    },
    [loadHistory],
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
          void loadHistory(windowRef.current);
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

  return { data, windowSeconds, changeWindow, connection, lastEventAt, historyError };
}
