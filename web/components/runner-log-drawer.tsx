"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { githubHref, type CiRunner } from "@/lib/ci";
import { EMPTY_LOG, appendLog, logText, parseLogText, parseStatus, runnerLogPath, type LogBuffer } from "@/lib/runner-logs";

type LogState = "connecting" | "live" | "idle" | "ended" | "signin" | "unavailable";

const STATE_LABEL: Record<LogState, string> = {
  connecting: "Connecting",
  live: "Live",
  idle: "Idle",
  ended: "Ended",
  signin: "Sign in required",
  unavailable: "Unavailable",
};
const PINNED_PIXELS = 24;
const NEXT_JOB = "\n──────── next job ────────\n\n";

async function isSignedOut(): Promise<boolean> {
  try {
    const response = await fetch("/api/session", { cache: "no-store" });
    if (!response.ok) return response.status === 401;
    const session: { viewer?: { method?: string } | null } = await response.json();
    return !session.viewer || session.viewer.method === "guest";
  } catch {
    return false;
  }
}

/** Follows one runner's live job log over Server-Sent Events while open. Closing it closes the stream at once. */
function useRunnerLog(slot: string, signedIn: boolean) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<LogState>("connecting");
  const [message, setMessage] = useState<string | null>(null);
  const [buffer, setBuffer] = useState<LogBuffer>(EMPTY_LOG);
  const pending = useRef<string[]>([]);
  const frame = useRef<number | null>(null);

  const clear = useCallback(() => {
    pending.current = [];
    setBuffer(EMPTY_LOG);
  }, []);

  const retry = useCallback(() => {
    setState("connecting");
    setMessage(null);
    setAttempt((value) => value + 1);
  }, []);

  useEffect(() => {
    if (!signedIn) return;
    let closed = false;
    let sawEnd = false;
    const flush = () => {
      frame.current = null;
      const chunks = pending.current;
      pending.current = [];
      if (chunks.length) setBuffer((current) => chunks.reduce(appendLog, current));
    };
    const push = (text: string) => {
      pending.current.push(text);
      if (frame.current === null) frame.current = requestAnimationFrame(flush);
    };
    const source = new EventSource(runnerLogPath(slot));
    source.onopen = () => {
      // Each connection starts with the tail of the log again, so start the view over too.
      pending.current = [];
      setBuffer(EMPTY_LOG);
    };
    source.addEventListener("status", (event) => {
      const status = parseStatus((event as MessageEvent<string>).data);
      if (!status) return;
      setMessage(status.message ?? null);
      if (status.state === "streaming") {
        if (sawEnd) push(NEXT_JOB);
        sawEnd = false;
        setState("live");
      } else if (status.state === "ended") {
        sawEnd = true;
        setState("ended");
      } else {
        setState("idle");
      }
    });
    source.addEventListener("log", (event) => {
      const text = parseLogText((event as MessageEvent<string>).data);
      if (text) push(text);
    });
    source.onerror = () => {
      if (closed) return;
      if (source.readyState !== EventSource.CLOSED) {
        setState("connecting");
        return;
      }
      // EventSource hides the status code, so ask the session whether the login is the problem.
      void isSignedOut().then((signedOut) => {
        if (closed) return;
        setState(signedOut ? "signin" : "unavailable");
        setMessage(signedOut ? null : "Live logs are not available right now.");
      });
    };
    return () => {
      closed = true;
      source.close();
      if (frame.current !== null) cancelAnimationFrame(frame.current);
      frame.current = null;
      pending.current = [];
    };
  }, [slot, signedIn, attempt]);

  return { state: signedIn ? state : ("signin" as const), message, text: logText(buffer), clear, retry };
}

export function RunnerLogDrawer({ runner, slot, signedIn, onClose }: { runner: CiRunner | null; slot: string; signedIn: boolean; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const scroller = useRef<HTMLPreElement>(null);
  const titleId = useId();
  const [autoScroll, setAutoScroll] = useState(true);
  const [pinned, setPinned] = useState(true);
  const [copied, setCopied] = useState(false);
  const { state, message, text, clear, retry } = useRunnerLog(slot, signedIn);
  const job = runner?.status === "busy" ? runner.job : null;
  const jobHref = job ? githubHref(job.url) : null;

  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    return () => element?.close();
  }, []);

  useLayoutEffect(() => {
    const element = scroller.current;
    if (element && autoScroll && pinned) element.scrollTop = element.scrollHeight;
  }, [text, autoScroll, pinned]);

  const jumpToBottom = () => {
    const element = scroller.current;
    if (element) element.scrollTop = element.scrollHeight;
    setPinned(true);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch (error) {
      console.error("copying the log failed", error);
    }
  };

  let body: ReactNode;
  if (state === "signin") {
    body = <p className="log-drawer-note">Sign in to view live runner logs.</p>;
  } else if (!text) {
    body = (
      <p className="log-drawer-note">
        {state === "connecting" ? "Connecting to the runner." : message ?? (state === "live" ? "Waiting for output." : "Runner is idle. Waiting for the next job.")}
      </p>
    );
  } else {
    body = null;
  }

  return (
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      className="log-drawer"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="log-drawer-panel">
        <header className="flex flex-col gap-2 border-b border-line p-4">
          <div className="flex items-center justify-between gap-3">
            <h3 id={titleId} className="min-w-0 truncate text-base font-medium text-mist" title={runner?.name ?? slot}>
              {runner?.name || slot}
            </h3>
            <span className="log-state shrink-0" data-state={state} role="status">
              {STATE_LABEL[state]}
            </span>
            <button type="button" className="log-close" onClick={onClose} aria-label="Close live log">
              ×
            </button>
          </div>
          {job && (
            <p className="min-w-0 truncate text-sm text-mist/80">
              {jobHref ? (
                <a href={jobHref} target="_blank" rel="noopener noreferrer" className="ci-link">
                  {job.workflow && <span className="text-dim">{job.workflow} </span>}
                  {job.job || "Unnamed job"}
                  <span className="sr-only"> (opens on GitHub)</span>
                </a>
              ) : (
                job.job || "Unnamed job"
              )}
              {job.current_step && <span className="text-dim"> · {job.current_step}</span>}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <button type="button" className="action-button" onClick={copy} disabled={!text}>
              {copied ? "Copied" : "Copy"}
            </button>
            <button type="button" className="action-button" onClick={clear} disabled={!text}>
              Clear
            </button>
            <label className="flex items-center gap-1.5 text-dim">
              <input type="checkbox" checked={autoScroll} onChange={(event) => setAutoScroll(event.target.checked)} />
              Auto-scroll
            </label>
            {(state === "unavailable" || state === "signin") && signedIn && (
              <button type="button" className="action-button" onClick={retry}>
                Retry
              </button>
            )}
            {message && state !== "idle" && text && <span className="text-dim">{message}</span>}
          </div>
        </header>
        <div className="relative min-h-0 flex-1">
          <pre
            ref={scroller}
            className="log-drawer-text"
            tabIndex={0}
            aria-label="Live runner log"
            onScroll={(event) => {
              const element = event.currentTarget;
              setPinned(element.scrollHeight - element.scrollTop - element.clientHeight < PINNED_PIXELS);
            }}
          >
            {body ?? text}
          </pre>
          {!pinned && text && (
            <button type="button" className="action-button log-jump" data-confirm onClick={jumpToBottom}>
              Jump to bottom
            </button>
          )}
        </div>
      </div>
    </dialog>
  );
}
