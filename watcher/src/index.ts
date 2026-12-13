import { DurableObject } from "cloudflare:workers";
import { INITIAL_STATE, Push, RETRY_MS, WatchState, decide, delivered } from "./watch";

type Env = Cloudflare.Env;

const STATE_KEY = "state";
const PUSH_TIMEOUT_MS = 5000;
const DEFAULT_GRACE_SECONDS = 180;

const NOT_FOUND = () => new Response("Not found", { status: 404 });

async function tokenMatches(candidate: string, expected: string): Promise<boolean> {
  const encoder = new TextEncoder();
  const [candidateDigest, expectedDigest] = await Promise.all([
    crypto.subtle.digest("SHA-256", encoder.encode(candidate)),
    crypto.subtle.digest("SHA-256", encoder.encode(expected)),
  ]);
  return crypto.subtle.timingSafeEqual(candidateDigest, expectedDigest);
}

function graceSeconds(env: Env): number {
  const parsed = Number(env.GRACE_SECONDS);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : DEFAULT_GRACE_SECONDS;
}

export class Watch extends DurableObject<Env> {
  private loadState(): WatchState {
    return this.ctx.storage.kv.get<WatchState>(STATE_KEY) ?? INITIAL_STATE;
  }

  private saveState(state: WatchState): void {
    this.ctx.storage.kv.put(STATE_KEY, state);
  }

  private async sendPush(kind: Push): Promise<void> {
    if (!this.env.NTFY_TOPIC) {
      throw new Error("NTFY_TOPIC secret is not set");
    }
    const name = this.env.WATCH_NAME || "homelab";
    const down = kind === "down";
    const response = await fetch(`${this.env.NTFY_URL || "https://ntfy.sh"}/${this.env.NTFY_TOPIC}`, {
      method: "POST",
      signal: AbortSignal.timeout(PUSH_TIMEOUT_MS),
      headers: {
        Title: down ? `${name} is down` : `${name} is back up`,
        Priority: down ? "5" : "3",
        Tags: down ? "rotating_light" : "white_check_mark",
      },
      body: down ? `No heartbeat from ${name}.` : `${name} is sending heartbeats again.`,
    });
    if (!response.ok) {
      throw new Error(`ntfy responded ${response.status}`);
    }
  }

  private async apply(event: "ping" | "alarm"): Promise<void> {
    const decision = decide(this.loadState(), event, Date.now(), graceSeconds(this.env));
    this.saveState(decision.newState);
    if (decision.alarmAtMs !== undefined) {
      await this.ctx.storage.setAlarm(decision.alarmAtMs);
    }
    if (decision.push === undefined) {
      return;
    }
    try {
      await this.sendPush(decision.push);
      this.saveState(delivered(this.loadState(), decision.push));
    } catch (error) {
      console.error(`push ${decision.push} failed, retrying in 60s:`, String(error));
      await this.ctx.storage.setAlarm(Date.now() + RETRY_MS);
    }
  }

  async ping(): Promise<void> {
    await this.apply("ping");
  }

  async alarm(): Promise<void> {
    await this.apply("alarm");
  }

  status(): { state: string; last_ping: number | null; grace_seconds: number } {
    const state = this.loadState();
    return {
      state: state.status,
      last_ping: state.lastPingMs === null ? null : Math.floor(state.lastPingMs / 1000),
      grace_seconds: graceSeconds(this.env),
    };
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (!env.WATCH_TOKEN) {
      console.error("WATCH_TOKEN secret is not set");
      return NOT_FOUND();
    }
    const [, route, token, ...rest] = new URL(request.url).pathname.split("/");
    const isPing = request.method === "POST" && route === "ping";
    const isStatus = request.method === "GET" && route === "status";
    if ((!isPing && !isStatus) || rest.length > 0 || !token || !(await tokenMatches(token, env.WATCH_TOKEN))) {
      return NOT_FOUND();
    }
    const watch = env.WATCH.getByName("watch");
    if (isPing) {
      await watch.ping();
      return new Response(null, { status: 204 });
    }
    return Response.json(await watch.status());
  },
} satisfies ExportedHandler<Env>;
