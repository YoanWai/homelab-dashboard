import type { CiRunner } from "@/lib/ci";

export const LOG_MAX_LINES = 2000;
export const LOG_MAX_CHARS = 512 * 1024;
const SLOT = /^[a-z0-9][a-z0-9-]{0,39}$/;

/** The host slot ("hamitaperim-1") of a runner, from its GitHub name "zenbook-<slot>" or its Incus id. */
export function runnerSlot(runner: Pick<CiRunner, "id" | "name">): string | null {
  const fromName = /^zenbook-(.+)$/.exec(runner.name)?.[1];
  const fromId = /(?:^|[:/])runner-([a-z0-9-]+)(?:\/|$)/.exec(runner.id)?.[1];
  const slot = fromName ?? fromId ?? null;
  return slot !== null && SLOT.test(slot) ? slot : null;
}

export function runnerLogPath(slot: string): string {
  return `/api/ci/runners/${encodeURIComponent(slot)}/logs`;
}

const ANSI = /\u001b\[[0-9;?]*[ -/]*[@-~]|\u001b[()][0-9A-Za-z]|\u001b[=>]/g;
const TIMESTAMP = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?/gm;

/** Makes runner log text readable: no timestamps, colour codes, group markers or carriage-return redraws. */
export function cleanLog(text: string): string {
  return text
    .replace(ANSI, "")
    .replace(TIMESTAMP, "")
    .replace(/^##\[endgroup\]\r?\n?/gm, "")
    .replace(/^##\[group\]/gm, "▸ ")
    .replace(/^##\[(error|warning|notice|debug)\]/gm, (_, kind: string) => `${kind[0].toUpperCase()}${kind.slice(1)}: `)
    .replace(/^\[command\]/gm, "$ ")
    .replace(/[^\n]*\r(?!\n)/g, "")
    .replace(/\r\n/g, "\n");
}

/** Keeps only the newest lines so a viewer left open on a long build never grows without bound. */
export function capLog(text: string, maxLines = LOG_MAX_LINES, maxChars = LOG_MAX_CHARS): string {
  let kept = text.length > maxChars ? text.slice(text.indexOf("\n", text.length - maxChars) + 1 || text.length - maxChars) : text;
  let newlines = 0;
  for (let index = kept.length - 1; index >= 0; index--) {
    if (kept.charCodeAt(index) === 10 && ++newlines > maxLines) {
      kept = kept.slice(index + 1);
      break;
    }
  }
  return kept;
}

export type LogBuffer = { done: string; partial: string };

export const EMPTY_LOG: LogBuffer = { done: "", partial: "" };

/** Adds a chunk. Only whole lines are cleaned and kept; the unfinished last line waits for the rest. */
export function appendLog(buffer: LogBuffer, text: string): LogBuffer {
  const joined = buffer.partial + text;
  const end = joined.lastIndexOf("\n");
  if (end < 0) return { done: buffer.done, partial: joined.length > LOG_MAX_CHARS ? joined.slice(-LOG_MAX_CHARS) : joined };
  return { done: capLog(buffer.done + cleanLog(joined.slice(0, end + 1))), partial: joined.slice(end + 1) };
}

export const logText = (buffer: LogBuffer) => buffer.done + cleanLog(buffer.partial);

export type HelperStatus = { state: "waiting" | "streaming" | "ended"; slot: string; file?: string; message?: string };

export function parseStatus(data: string): HelperStatus | null {
  try {
    const value: unknown = JSON.parse(data);
    if (typeof value !== "object" || value === null) return null;
    const state = (value as { state?: unknown }).state;
    return state === "waiting" || state === "streaming" || state === "ended" ? (value as HelperStatus) : null;
  } catch {
    return null;
  }
}

export function parseLogText(data: string): string {
  try {
    const value: unknown = JSON.parse(data);
    const text = typeof value === "object" && value !== null ? (value as { text?: unknown }).text : undefined;
    return typeof text === "string" ? text : "";
  } catch {
    return "";
  }
}
