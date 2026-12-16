"use client";

import type { ComponentProps, MouseEvent } from "react";
import { pathOf, VIEWS, type ViewId } from "@/lib/views";

export function openView(view: ViewId) {
  window.history.pushState(null, "", pathOf(view));
  window.scrollTo(0, 0);
}

/** A real link that switches the view in place, so the live stream and the loaded history stay. */
export function ViewLink({ view, ...props }: { view: ViewId } & Omit<ComponentProps<"a">, "href" | "onClick">) {
  const onClick = (event: MouseEvent) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openView(view);
  };
  return <a {...props} href={pathOf(view)} onClick={onClick} />;
}

export function ViewNav({ current, hidden, counts }: { current: ViewId; hidden: Set<ViewId>; counts: Partial<Record<ViewId, number>> }) {
  return (
    <nav aria-label="Dashboard views" className="view-nav">
      <span className="view-pill" aria-hidden />
      {VIEWS.filter((view) => !hidden.has(view.id)).map((view) => (
        <ViewLink key={view.id} view={view.id} className="view-tab" aria-current={view.id === current ? "page" : undefined}>
          {view.label}
          {(counts[view.id] ?? 0) > 0 && (
            <span className="view-count" data-alarm={view.id === "health" || undefined}>
              {counts[view.id]}
              <span className="sr-only">{view.id === "health" ? " active alerts" : " running"}</span>
            </span>
          )}
        </ViewLink>
      ))}
    </nav>
  );
}
