"use client";

import { createContext, useContext, useId, useRef, useState, type ReactNode } from "react";
import { actionFailed, type ActionRequest, type ActionsSnapshot } from "@/lib/actions";
import { formatAge } from "@/lib/alerts";
import { apiFetch } from "@/lib/session";
import { useNowSeconds } from "@/lib/use-live-series";

type ActionsState = { snapshot: ActionsSnapshot; refresh: () => void };

const NO_ACTIONS: ActionsState = { snapshot: { containers: [], ci: false, recent: [] }, refresh: () => {} };
const ActionsContext = createContext<ActionsState>(NO_ACTIONS);

export function ActionsProvider({ snapshot, refresh, children }: { snapshot: ActionsSnapshot | null; refresh: () => void; children: ReactNode }) {
  return <ActionsContext value={snapshot ? { snapshot, refresh } : NO_ACTIONS}>{children}</ActionsContext>;
}

export const useActions = () => useContext(ActionsContext).snapshot;

type Progress = { state: "idle" | "running" | "done" } | { state: "failed"; message: string };

export function ActionButton({ request }: { request: ActionRequest }) {
  const { refresh } = useContext(ActionsContext);
  const dialog = useRef<HTMLDialogElement>(null);
  const [progress, setProgress] = useState<Progress>({ state: "idle" });
  const titleId = useId();

  const run = async () => {
    setProgress({ state: "running" });
    try {
      const response = await apiFetch(request.path, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(request.body ?? {}),
      });
      if (!response.ok) {
        const { detail } = (await response.json()) as { detail: unknown };
        throw new Error(typeof detail === "string" ? detail : `The server answered ${response.status}`);
      }
      setProgress({ state: "done" });
      dialog.current?.close();
    } catch (error) {
      console.error(`${request.path} failed`, error);
      setProgress({ state: "failed", message: error instanceof Error ? error.message : "The request failed" });
    }
    refresh();
  };
  const running = progress.state === "running";

  return (
    <>
      <button
        type="button"
        className="action-button"
        data-danger={request.danger || undefined}
        onClick={() => {
          setProgress({ state: "idle" });
          dialog.current?.showModal();
        }}
      >
        {request.label}
      </button>
      <span className="sr-only" role="status">
        {progress.state === "done" ? `${request.label} done` : ""}
      </span>
      <dialog
        ref={dialog}
        aria-labelledby={titleId}
        className="action-dialog"
        onCancel={(event) => {
          if (running) event.preventDefault();
        }}
      >
        <h3 id={titleId} className="text-lg font-medium text-mist [overflow-wrap:anywhere]">
          {request.question}
        </h3>
        <p className="mt-2 text-sm text-dim">{request.warning}</p>
        {progress.state === "failed" && (
          <p role="alert" className="mt-3 text-sm text-ember [overflow-wrap:anywhere]">
            {progress.message}
          </p>
        )}
        <div className="mt-6 flex justify-end gap-3">
          <button type="button" className="action-button" disabled={running} onClick={() => dialog.current?.close()}>
            Keep as is
          </button>
          <button type="button" className="action-button" data-confirm data-danger={request.danger || undefined} disabled={running} onClick={run}>
            {running ? "Working" : request.label}
          </button>
        </div>
      </dialog>
    </>
  );
}

export function ActionLog() {
  const { recent } = useActions();
  const now = useNowSeconds();
  if (recent.length === 0) return null;
  return (
    <section aria-labelledby="actions-title" className="panel-card">
      <h2 id="actions-title" className="pb-3 text-lg font-medium text-mist">
        Actions taken
      </h2>
      <ol className="flex max-h-80 flex-col gap-2 overflow-y-auto" tabIndex={0} aria-label="Actions, newest first">
        {recent.map((entry) => (
          <li key={entry.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm">
            <span className={`state-dot shrink-0 ${actionFailed(entry) ? "text-rose" : "text-jade"}`} data-tone={actionFailed(entry) ? "alarm" : "running"} aria-hidden />
            <span className="min-w-0 text-mist [overflow-wrap:anywhere]">
              {entry.action} {entry.target}
            </span>
            <span className="min-w-0 text-xs text-dim [overflow-wrap:anywhere]">
              {entry.result === "ok" ? "" : `${entry.result}, `}
              {entry.user}
              {now !== null && `, ${formatAge(Math.max(0, now - entry.ts))} ago`}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
