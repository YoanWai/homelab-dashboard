"use client";

import { JobButton } from "@/components/actions";
import { formatAge } from "@/lib/alerts";
import {
  cardErrorText,
  cardHeadline,
  staleText,
  worstStatus,
  type CardStatus,
  type CustomCard,
  type CustomCardsSnapshot,
} from "@/lib/custom-cards";
import type { StateTone } from "@/lib/containers";
import { useNowSeconds } from "@/lib/use-live-series";

const STATUS_TEXT: Record<CardStatus, string> = { ok: "text-jade", warning: "text-ember", critical: "text-rose", unknown: "text-dim", off: "text-dim" };
const STATUS_DOT: Record<CardStatus, StateTone> = { ok: "running", warning: "warning", critical: "alarm", unknown: "stopped", off: "stopped" };
const SHORT_CARD_ITEMS = 6;
const RUNNING_ITEM = "running now";

function CardPanel({ card, now, order }: { card: CustomCard; now: number | null; order: number }) {
  const worst = worstStatus(card.items);
  const titleId = `custom-card-${order}`;
  return (
    <section
      aria-labelledby={titleId}
      className={`custom-card ${STATUS_TEXT[worst]}`}
      data-status={worst}
      data-stale={card.stale || undefined}
      style={{ animationDelay: `${order * 90}ms` }}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 pb-3">
        <h3 id={titleId} className="min-w-0 break-words text-base font-medium text-mist [overflow-wrap:anywhere]">
          {card.title}
        </h3>
        <p className="text-xs text-dim tabular-nums">{cardHeadline(card.items)}</p>
      </div>
      {card.stale ? (
        <p className="stale-badge mb-3">{staleText(card, now)}</p>
      ) : (
        now !== null && <p className="pb-3 text-xs text-dim tabular-nums">Written {formatAge(now - card.generated_at)} ago</p>
      )}
      {card.items.length === 0 ? (
        <p className="text-sm text-dim">This card has no items.</p>
      ) : (
        <ul
          className="card-items"
        >
          {card.items.map((item, index) => (
            <li
              key={`${index}-${item.name}`}
              className="card-item"
              data-status={item.status}
              style={{ animationDelay: `${order * 90 + Math.min(index, 12) * 40}ms` }}
            >
              <span className={`relative mt-1.5 shrink-0 ${STATUS_TEXT[item.status]}`} aria-hidden>
                <span className="state-dot block" data-tone={STATUS_DOT[item.status]} />
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="flex min-w-0 items-baseline justify-between gap-3">
                  <span className="min-w-0 break-words text-sm text-mist [overflow-wrap:anywhere]">
                    {item.name}
                    <span className="sr-only">, {item.status}</span>
                  </span>
                  {item.detail && (
                    <span className={`max-w-[50%] shrink-0 break-words text-right text-xs tabular-nums [overflow-wrap:anywhere] ${STATUS_TEXT[item.status]}`}>
                      {item.detail}
                    </span>
                  )}
                </span>
                {item.description && <span className="break-words text-xs text-dim [overflow-wrap:anywhere]">{item.description}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      <JobButton card={card.file} writtenAt={card.generated_at} running={card.items.some((item) => item.name === RUNNING_ITEM)} />
    </section>
  );
}

export function CustomCardsSection({ snapshot, error }: { snapshot: CustomCardsSnapshot; error: string | null }) {
  const now = useNowSeconds();
  const shortCards = snapshot.cards.filter((card) => card.items.length <= SHORT_CARD_ITEMS);
  const longCards = snapshot.cards.filter((card) => card.items.length > SHORT_CARD_ITEMS);
  return (
    <section aria-labelledby="custom-cards-title" className="flex flex-col gap-6">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h2 id="custom-cards-title" className="text-lg font-medium text-mist">
          Services
        </h2>
        <p className="text-sm text-dim tabular-nums">
          {snapshot.cards.length === 1 ? "1 card" : `${snapshot.cards.length} cards`} from your scripts
        </p>
      </div>
      {error && <p className="text-sm text-ember">{error}</p>}
      {snapshot.cards.length === 0 ? (
        <p className="rounded-2xl border border-line bg-deep/60 p-5 text-sm text-dim">
          No card files yet. Drop a JSON card into the cards folder and it shows up here within 15 seconds.
        </p>
      ) : (
        <>
          {[shortCards, longCards].map(
            (cards, group) =>
              cards.length > 0 && (
                <div key={group} className={group === 0 ? "card-row" : "flex flex-col gap-6"}>
                  {cards.map((card, index) => (
                    <CardPanel key={card.file} card={card} now={now} order={group * shortCards.length + index} />
                  ))}
                </div>
              ),
          )}
        </>
      )}
      {snapshot.errors.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs text-dim" aria-label="Card files that were skipped">
          {snapshot.errors.map((fileError) => (
            <li key={fileError.file} className="flex items-baseline gap-2 break-words [overflow-wrap:anywhere]">
              <span className="size-1.5 shrink-0 translate-y-[-1px] rounded-full bg-ember/70" aria-hidden />
              {cardErrorText(fileError)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
