import type { CiConclusion } from "./ci";

export type ContainerVerb = "start" | "stop" | "restart";

export type ActionEntry = { id: number; ts: number; user: string; action: string; target: string; result: string };

export type Environment = { name: string; containers: string[] };

export type ActionsSnapshot = { containers: string[]; environments: Environment[]; ci_owners: string[]; recent: ActionEntry[] };

export type ActionRequest = { path: string; body?: Record<string, string>; label: string; question: string; warning: string; danger?: boolean };

export function containerActions(name: string, running: boolean): ActionRequest[] {
  const request = (verb: ContainerVerb, label: string, warning: string, danger = false): ActionRequest => ({
    path: `/api/containers/${encodeURIComponent(name)}/${verb}`,
    label,
    question: `${label} ${name}?`,
    warning,
    danger,
  });
  if (!running) return [request("start", "Start", "The container starts with its current settings.")];
  return [
    request("restart", "Restart", "It is unavailable until it is running again."),
    request("stop", "Stop", "It stays off until someone starts it again.", true),
  ];
}

export function environmentAction({ name, containers }: Environment, running: number): ActionRequest {
  const verb = running > 0 ? "stop" : "start";
  const label = running > 0 ? "Stop" : "Start";
  return {
    path: `/api/environments/${encodeURIComponent(name)}/${verb}`,
    label,
    question: `${label} ${name}?`,
    warning: `${running > 0 ? "Stops" : "Starts"} ${containers.join(", ")}. ${running > 0 ? "They stay off, also after a reboot, until you turn this on again." : "It can take a minute until everything answers."}`,
    danger: running > 0,
  };
}

export function rerunAction(result: { repo: string; run_id: number; workflow: string; conclusion: CiConclusion }): ActionRequest | null {
  if (result.run_id <= 0 || (result.conclusion !== "failure" && result.conclusion !== "cancelled")) return null;
  const failedOnly = result.conclusion === "failure";
  return {
    path: `/api/ci/runs/${result.run_id}/${failedOnly ? "rerun-failed" : "rerun"}`,
    body: { repo: result.repo },
    label: "Re-run",
    question: `Re-run ${result.workflow || "this workflow"} in ${result.repo}?`,
    warning: failedOnly ? "Only the failed jobs of this run start again." : "Every job of this run starts again.",
  };
}

export function cancelAction(job: { repo: string; run_id: number; workflow: string }): ActionRequest | null {
  if (job.run_id <= 0) return null;
  return {
    path: `/api/ci/runs/${job.run_id}/cancel`,
    body: { repo: job.repo },
    label: "Cancel run",
    question: `Cancel ${job.workflow || "this workflow"} in ${job.repo}?`,
    warning: "Every job of this run stops.",
    danger: true,
  };
}

export const canRunCi = (owners: string[], repo: string) => owners.includes(repo.split("/")[0].toLowerCase());

export const actionFailed = (entry: ActionEntry) => entry.result.startsWith("failed");
