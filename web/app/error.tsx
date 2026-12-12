"use client";

import { useEffect } from "react";

const RETRY_SECONDS = 5;

export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
    const timer = setInterval(retry, RETRY_SECONDS * 1000);
    return () => clearInterval(timer);
  }, [error, retry]);

  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <section
        role="alert"
        className="w-full max-w-md rounded-3xl border border-line bg-deep/80 p-8 text-center shadow-lg"
      >
        <span className="mx-auto mb-5 block h-3 w-3 animate-pulse rounded-full bg-ember" aria-hidden />
        <h1 className="text-lg font-semibold text-mist">Can&apos;t reach the dashboard service. Retrying...</h1>
        <p className="mt-2 text-sm text-dim">Trying again every {RETRY_SECONDS} seconds.</p>
        <button
          type="button"
          onClick={retry}
          className="mt-6 rounded-full border border-signal/40 bg-signal/10 px-5 py-2 text-sm font-medium text-signal-soft transition-colors hover:bg-signal/20"
        >
          Retry now
        </button>
      </section>
    </main>
  );
}
