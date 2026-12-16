import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { Dashboard } from "@/components/dashboard";
import { SignIn } from "@/components/sign-in";
import { containerSeries, isRunning, SPARKLINE_SECONDS, type ContainersSnapshot } from "@/lib/containers";
import { fetchSeriesWindow, type CardSpec } from "@/lib/series";
import { forwardedHeaders, type Session } from "@/lib/session";
import { viewFromPath } from "@/lib/views";

export const dynamic = "force-dynamic";

const PYTHON_URL = process.env.PYTHON_URL ?? "http://127.0.0.1:8001";
const INITIAL_WINDOW_SECONDS = 3600;

export default async function Home({ params, searchParams }: PageProps<"/[[...view]]">) {
  const { view = [] } = await params;
  if (viewFromPath(`/${view.join("/")}`) === null) notFound();

  const init: RequestInit = { cache: "no-store", headers: forwardedHeaders(await headers()) };

  async function fetchJson<T>(path: string): Promise<T> {
    const response = await fetch(`${PYTHON_URL}${path}`, init);
    if (!response.ok) {
      throw new Error(`${path} responded ${response.status}`);
    }
    return response.json();
  }

  const session = await fetchJson<Session>("/api/session");
  const guest = session.viewer?.method === "guest";
  const wantsSignIn = guest && session.password_login && "sign-in" in (await searchParams);
  if (session.viewer === null || session.host === null || wantsSignIn) {
    return <SignIn passwordLogin={session.password_login} />;
  }

  const cards = await fetchJson<CardSpec[]>("/api/cards");
  const seriesNames = cards.flatMap((card) => card.series);
  const containers = cards.some((card) => card.plugin === "containers")
    ? await fetchJson<ContainersSnapshot>("/api/containers")
    : null;
  const sparklineNames = (containers?.containers ?? []).filter(isRunning).flatMap((row) => {
    const series = containerSeries(row.name);
    return [series.cpu, series.memory];
  });
  const [hostHistory, sparklineHistory] = await Promise.all([
    fetchSeriesWindow(PYTHON_URL, seriesNames, INITIAL_WINDOW_SECONDS, init),
    fetchSeriesWindow(PYTHON_URL, sparklineNames, SPARKLINE_SECONDS, init),
  ]);
  const initial = { ...hostHistory, ...sparklineHistory };

  return (
    <main>
      <Dashboard
        host={session.host}
        viewer={session.viewer}
        offerSignIn={guest && session.password_login}
        canCopyPingUrls={!guest || !session.login_required}
        metricCards={cards.filter((card) => card.plugin.startsWith("exec.") && card.series.length > 0)}
        seriesNames={seriesNames}
        initial={initial}
        initialWindowSeconds={INITIAL_WINDOW_SECONDS}
        initialContainers={containers}
      />
    </main>
  );
}
