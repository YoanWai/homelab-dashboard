"use client";

import { ViewLink } from "@/components/view-nav";
import { formatAge, worstSeverity, type AlertsSnapshot, type ChecksSnapshot } from "@/lib/alerts";
import { busyHeadline, type CiSnapshot } from "@/lib/ci";
import { isRunning, type ContainersSnapshot, type StateTone } from "@/lib/containers";
import { cardHeadline, worstStatus, type CustomCardsSnapshot } from "@/lib/custom-cards";
import { useNowSeconds } from "@/lib/use-live-series";
import type { ViewId } from "@/lib/views";

const TONE_TEXT: Record<StateTone, string> = { running: "text-jade", warning: "text-ember", alarm: "text-rose", stopped: "text-dim" };

function Tile({ view, title, tone, headline, detail }: { view: ViewId; title: string; tone: StateTone; headline: string; detail: string }) {
  return (
    <ViewLink view={view} className={`overview-tile ${TONE_TEXT[tone]}`}>
      <span className="flex items-center gap-2 text-xs text-dim">
        <span className={`state-dot ${TONE_TEXT[tone]}`} data-tone={tone} aria-hidden />
        {title}
      </span>
      <span className="truncate text-base text-mist tabular-nums">{headline}</span>
      <span className="truncate text-xs text-dim tabular-nums">{detail}</span>
    </ViewLink>
  );
}

export function OverviewTiles({
  alerts,
  checks,
  cards,
  containers,
  ci,
}: {
  alerts: AlertsSnapshot | null;
  checks: ChecksSnapshot | null;
  cards: CustomCardsSnapshot | null;
  containers: ContainersSnapshot | null;
  ci: CiSnapshot | null;
}) {
  const now = useNowSeconds();
  const severity = worstSeverity(alerts?.active ?? []);
  const failing = checks?.checks.filter((check) => !check.ok).length ?? 0;
  const items = cards?.cards.flatMap((card) => card.items) ?? [];
  const worst = worstStatus(items);
  const stale = cards?.cards.filter((card) => card.stale).length ?? 0;
  const running = containers?.containers.filter(isRunning).length ?? 0;
  const stopped = (containers?.containers.length ?? 0) - running;
  const last = ci?.recent[0];
  return (
    <div className="grid grid-cols-2 gap-2.5">
      {alerts && (
        <Tile
          view="health"
          title="Health"
          tone={severity === "critical" ? "alarm" : severity === "warning" || checks?.stale ? "warning" : "running"}
          headline={alerts.active.length === 0 ? "All clear" : `${alerts.active.length} active`}
          detail={!checks?.configured ? "No host checks" : checks.stale ? "Host checks are stale" : failing === 0 ? `${checks.checks.length} checks passing` : `${failing} of ${checks.checks.length} checks failing`}
        />
      )}
      {cards?.configured && (
        <Tile
          view="services"
          title="Services"
          tone={worst === "critical" ? "alarm" : worst === "warning" || stale > 0 ? "warning" : worst === "ok" ? "running" : "stopped"}
          headline={cardHeadline(items)}
          detail={stale > 0 ? `${stale} of ${cards.cards.length} cards stale` : cards.cards.map((card) => card.title).join(", ")}
        />
      )}
      {containers && (
        <Tile
          view="containers"
          title="Containers"
          tone={containers.available ? "running" : "alarm"}
          headline={containers.available ? `${running} running` : "Docker unavailable"}
          detail={stopped > 0 ? `${stopped} stopped` : "None stopped"}
        />
      )}
      {ci?.configured && (
        <Tile
          view="ci"
          title="CI"
          tone={ci.stale ? "warning" : last?.conclusion === "failure" ? "alarm" : "running"}
          headline={busyHeadline(ci.runners)}
          detail={last ? `${last.job} ${last.conclusion}${now === null ? "" : `, ${formatAge(now - last.finished_at)} ago`}` : "No finished job yet"}
        />
      )}
    </div>
  );
}
