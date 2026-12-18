"use client";

import { createContext, useCallback, useContext, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { actionFailed, environmentPath, type ActionRequest, type ActionsSnapshot, type Environment } from "@/lib/actions";
import { formatAge } from "@/lib/alerts";
import { isRunning, type ContainerRow, type ContainersSnapshot } from "@/lib/containers";
import { formatBytes } from "@/lib/format";
import { apiFetch } from "@/lib/session";
import { useNowSeconds } from "@/lib/use-live-series";

type ActionsState = { snapshot: ActionsSnapshot; ask: (request: ActionRequest) => void; refresh: () => Promise<unknown> };

const NO_ACTIONS: ActionsSnapshot = { containers: [], environments: [], jobs: [], ci_owners: [], recent: [] };
const ActionsContext = createContext<ActionsState>({ snapshot: NO_ACTIONS, ask: () => {}, refresh: async () => {} });

export const useActions = () => useContext(ActionsContext).snapshot;

type Progress = { state: "idle" | "running" | "done" } | { state: "failed"; message: string };

export function ActionsProvider({ snapshot, refresh, children }: { snapshot: ActionsSnapshot | null; refresh: () => Promise<unknown>; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [request, setRequest] = useState<ActionRequest | null>(null);
  const [progress, setProgress] = useState<Progress>({ state: "idle" });
  const titleId = useId();
  const running = progress.state === "running";

  const ask = useCallback((next: ActionRequest) => {
    setRequest(next);
    setProgress({ state: "idle" });
    dialog.current?.showModal();
  }, []);
  const context = useMemo(() => ({ snapshot: snapshot ?? NO_ACTIONS, ask, refresh }), [snapshot, ask, refresh]);

  const run = async () => {
    if (!request) return;
    setProgress({ state: "running" });
    try {
      await post(request.path, request.body);
      setProgress({ state: "done" });
      dialog.current?.close();
    } catch (error) {
      console.error(`${request.path} failed`, error);
      setProgress({ state: "failed", message: error instanceof Error ? error.message : "The request failed" });
    }
    void refresh();
  };

  return (
    <ActionsContext value={context}>
      {children}
      <span className="sr-only" role="status">
        {progress.state === "done" && request ? `${request.label} done` : ""}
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
          {request?.question}
        </h3>
        <p className="mt-2 text-sm text-dim">{request?.warning}</p>
        {progress.state === "failed" && (
          <p role="alert" className="mt-3 text-sm text-ember [overflow-wrap:anywhere]">
            {progress.message}
          </p>
        )}
        <div className="mt-6 flex justify-end gap-3">
          <button type="button" className="action-button" disabled={running} onClick={() => dialog.current?.close()}>
            Keep as is
          </button>
          <button type="button" className="action-button" data-confirm data-danger={request?.danger || undefined} disabled={running} onClick={run}>
            {running ? "Working" : request?.label}
          </button>
        </div>
      </dialog>
    </ActionsContext>
  );
}

async function post(path: string, body: Record<string, string> = {}): Promise<void> {
  const response = await apiFetch(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await failureText(response));
}

async function failureText(response: Response): Promise<string> {
  const body: { detail?: unknown } | null = await response.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : `The server answered ${response.status}`;
}

export function ActionButton({ request }: { request: ActionRequest }) {
  const { ask } = useContext(ActionsContext);
  return (
    <button type="button" className="action-button" data-danger={request.danger || undefined} onClick={() => ask(request)}>
      {request.label}
    </button>
  );
}

const JOB_WAIT_SECONDS = 600;

/** Starts a job on the host. The job rewrites its card when it begins and when it ends, so the card tells when it is done. */
export function JobButton({ card, writtenAt, running }: { card: string; writtenAt: number; running: boolean }) {
  const { refresh } = useContext(ActionsContext);
  const job = useActions().jobs.find((item) => item.card === card);
  const now = useNowSeconds();
  const [requestedAt, setRequestedAt] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!job) return null;
  const isWaiting = requestedAt !== null && writtenAt < requestedAt && (now ?? requestedAt) - requestedAt < JOB_WAIT_SECONDS;
  const busy = running || isWaiting;

  const start = async () => {
    setError(null);
    try {
      await post(`/api/jobs/${job.name}/run`);
      setRequestedAt(Date.now() / 1000);
    } catch (failure) {
      console.error(`starting ${job.name} failed`, failure);
      setError(failure instanceof Error ? failure.message : "The request failed");
    }
    void refresh();
  };

  return (
    <span className="flex flex-wrap items-center gap-3 pt-4">
      <button type="button" className="action-button" disabled={busy} onClick={start}>
        {busy ? "Running" : job.label}
      </button>
      {error && (
        <span role="alert" className="text-xs text-ember">
          {error}
        </span>
      )}
    </span>
  );
}

function EnvironmentSwitch({ environment, rows }: { environment: Environment; rows: ContainerRow[] }) {
  const { refresh } = useContext(ActionsContext);
  const [target, setTarget] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const up = rows.filter((row) => environment.containers.includes(row.name) && isRunning(row));
  const memory = up.reduce((sum, row) => sum + (row.memory_bytes ?? 0), 0);
  const busy = target !== null;
  const isOn = target ?? up.length > 0;

  const toggle = async () => {
    if (busy) return;
    setTarget(!isOn);
    setError(null);
    try {
      await post(environmentPath(environment.name, !isOn));
    } catch (failure) {
      console.error(`switching ${environment.name} failed`, failure);
      setError(failure instanceof Error ? failure.message : "The request failed");
    }
    await refresh();
    setTarget(null);
  };

  return (
    <button type="button" role="switch" aria-checked={isOn} aria-disabled={busy} data-busy={busy || undefined} className="environment" onClick={toggle} title={error ?? environment.containers.join(", ")}>
      <span className="flex min-w-0 flex-1 flex-col text-left">
        <span className="truncate text-sm font-medium text-mist">{environment.name}</span>
        <span className={`truncate text-xs tabular-nums ${error ? "text-ember" : "text-dim"}`} role="status">
          {busy
            ? target ? "Starting" : "Stopping"
            : (error ?? (up.length === 0 ? "Off" : `${up.length} of ${environment.containers.length} up, ${formatBytes(memory)}`))}
        </span>
      </span>
      <span className="environment-track" aria-hidden />
    </button>
  );
}

export function EnvironmentSwitches({ snapshot }: { snapshot: ContainersSnapshot | null }) {
  const { environments } = useActions();
  if (environments.length === 0 || !snapshot?.available) return null;
  return (
    <section aria-label="Environments" className="environments">
      {environments.map((environment) => (
        <EnvironmentSwitch key={environment.name} environment={environment} rows={snapshot.containers} />
      ))}
    </section>
  );
}

export function ActionLog() {
  const { recent } = useActions();
  const now = useNowSeconds();
  if (recent.length === 0) return null;
  return (
    <section aria-labelledby="actions-title" className="panel-card fill-panel flex flex-col">
      <h2 id="actions-title" className="pb-3 text-lg font-medium text-mist">
        Actions taken
      </h2>
      <ol className="flex min-h-0 flex-[1_1_14rem] flex-col gap-2 overflow-y-auto" tabIndex={0} aria-label="Actions, newest first">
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
