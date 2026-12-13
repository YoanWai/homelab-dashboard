import { DurableObject } from "cloudflare:workers";
import {
  Attempt,
  Channel,
  INITIAL_STATE,
  Push,
  RETRY_MS,
  WatchState,
  channelsDue,
  decide,
  nextRetryAtMs,
  recordAttempt,
  retryDelayMs,
} from "./watch";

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

class RateLimited extends Error {
  constructor(readonly retryAfterSeconds: number | null) {
    super("ntfy responded 429");
  }
}

function parseRetryAfter(header: string | null, nowMs: number): number | null {
  if (header === null) {
    return null;
  }
  const seconds = Number(header);
  if (Number.isFinite(seconds)) {
    return seconds;
  }
  const dateMs = Date.parse(header);
  return Number.isNaN(dateMs) ? null : (dateMs - nowMs) / 1000;
}

function pushText(push: Push, name: string): { title: string; body: string } {
  return push === "down"
    ? { title: `${name} is down`, body: `No heartbeat from ${name}.` }
    : { title: `${name} is back up`, body: `${name} is sending heartbeats again.` };
}

export class Watch extends DurableObject<Env> {
  private loadState(): WatchState {
    return { ...INITIAL_STATE, ...this.ctx.storage.kv.get<WatchState>(STATE_KEY) };
  }

  private saveState(state: WatchState): void {
    this.ctx.storage.kv.put(STATE_KEY, state);
  }

  private emailRoute(): { from: string; to: string } | null {
    const { EMAIL, ALERT_EMAIL_FROM: from, ALERT_EMAIL_TO: to } = this.env;
    return EMAIL && from && to ? { from, to } : null;
  }

  private enabledChannels(): Channel[] {
    const channels: Channel[] = [];
    if (this.emailRoute()) {
      channels.push("email");
    }
    if (this.env.NTFY_TOPIC) {
      channels.push("ntfy");
    }
    return channels;
  }

  private async sendEmail(push: Push): Promise<void> {
    const route = this.emailRoute();
    if (route === null) {
      throw new Error("email channel is not configured");
    }
    const { title, body } = pushText(push, this.env.WATCH_NAME || "homelab");
    await this.env.EMAIL.send({
      ...route,
      subject: title,
      text: body,
    });
  }

  private async sendNtfy(push: Push): Promise<void> {
    const { title, body } = pushText(push, this.env.WATCH_NAME || "homelab");
    const headers: Record<string, string> = {
      Title: title,
      Priority: push === "down" ? "5" : "3",
      Tags: push === "down" ? "rotating_light" : "white_check_mark",
    };
    if (this.env.NTFY_TOKEN) {
      headers.Authorization = `Bearer ${this.env.NTFY_TOKEN}`;
    }
    const response = await fetch(`${this.env.NTFY_URL || "https://ntfy.sh"}/${this.env.NTFY_TOPIC}`, {
      method: "POST",
      signal: AbortSignal.timeout(PUSH_TIMEOUT_MS),
      headers,
      body,
    });
    if (response.status === 429) {
      throw new RateLimited(parseRetryAfter(response.headers.get("Retry-After"), Date.now()));
    }
    if (!response.ok) {
      throw new Error(`ntfy responded ${response.status}`);
    }
  }

  private async armRetry(retryAtMs: number): Promise<void> {
    const current = await this.ctx.storage.getAlarm();
    const keepsEarlierDeadline = current !== null && current > Date.now() && current < retryAtMs;
    await this.ctx.storage.setAlarm(keepsEarlierDeadline ? current : retryAtMs);
  }

  private async deliver(push: Push): Promise<void> {
    const enabled = this.enabledChannels();
    if (enabled.length === 0) {
      console.error(`push ${push} not sent: no channel configured, retrying in 60s`);
      await this.armRetry(Date.now() + RETRY_MS);
      return;
    }
    const attempt: Attempt = { sent: [], failed: {} };
    for (const channel of channelsDue(this.loadState(), enabled, Date.now())) {
      try {
        await (channel === "email" ? this.sendEmail(push) : this.sendNtfy(push));
        attempt.sent.push(channel);
        console.log(`push ${push} sent via ${channel}`);
      } catch (error) {
        const delayMs = error instanceof RateLimited ? retryDelayMs(error.retryAfterSeconds) : RETRY_MS;
        attempt.failed[channel] = Date.now() + delayMs;
        console.error(`push ${push} via ${channel} failed, retrying in ${delayMs / 1000}s:`, String(error));
      }
    }
    const state = recordAttempt(this.loadState(), push, attempt, enabled);
    this.saveState(state);
    const retryAtMs = nextRetryAtMs(state, enabled, Date.now());
    if (retryAtMs !== undefined) {
      await this.armRetry(retryAtMs);
    }
  }

  private async apply(event: "ping" | "alarm"): Promise<void> {
    const decision = decide(this.loadState(), event, Date.now(), graceSeconds(this.env));
    this.saveState(decision.newState);
    if (decision.alarmAtMs !== undefined) {
      await this.ctx.storage.setAlarm(decision.alarmAtMs);
    }
    if (decision.push !== undefined) {
      await this.deliver(decision.push);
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
