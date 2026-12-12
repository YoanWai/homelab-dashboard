import { Dashboard } from "@/components/dashboard";
import { containerSeries, isRunning, SPARKLINE_SECONDS, type ContainersSnapshot } from "@/lib/containers";
import { fetchSeriesWindow, type CardSpec } from "@/lib/series";

export const dynamic = "force-dynamic";

const PYTHON_URL = process.env.PYTHON_URL ?? "http://127.0.0.1:8001";
const INITIAL_WINDOW_SECONDS = 3600;

async function fetchJson<T>(path: string): Promise<T> {
  const response = await fetch(`${PYTHON_URL}${path}`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`${path} responded ${response.status}`);
  }
  return response.json();
}

async function fetchContainers(cards: CardSpec[]): Promise<ContainersSnapshot | null> {
  return cards.some((card) => card.plugin === "containers") ? fetchJson<ContainersSnapshot>("/api/containers") : null;
}

export default async function Home() {
  const [cards, health] = await Promise.all([
    fetchJson<CardSpec[]>("/api/cards"),
    fetchJson<{ host: string }>("/api/health"),
  ]);
  const seriesNames = cards.flatMap((card) => card.series);
  const containers = await fetchContainers(cards);
  const sparklineNames = (containers?.containers ?? []).filter(isRunning).flatMap((row) => {
    const series = containerSeries(row.name);
    return [series.cpu, series.memory];
  });
  const [hostHistory, sparklineHistory] = await Promise.all([
    fetchSeriesWindow(PYTHON_URL, seriesNames, INITIAL_WINDOW_SECONDS, { cache: "no-store" }),
    fetchSeriesWindow(PYTHON_URL, sparklineNames, SPARKLINE_SECONDS, { cache: "no-store" }),
  ]);
  const initial = { ...hostHistory, ...sparklineHistory };

  return (
    <main>
      <Dashboard
        host={health.host}
        seriesNames={seriesNames}
        initial={initial}
        initialWindowSeconds={INITIAL_WINDOW_SECONDS}
        initialContainers={containers}
      />
    </main>
  );
}
