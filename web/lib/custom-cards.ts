import { formatAge } from "./alerts";

export type CardStatus = "ok" | "warning" | "critical" | "unknown" | "off";

export type CustomCardItem = { name: string; status: CardStatus; detail: string; description: string };

export type CustomCard = {
  file: string;
  title: string;
  generated_at: number;
  max_age_seconds: number;
  stale: boolean;
  items: CustomCardItem[];
};

export type CardFileError = { file: string; error: string };

export type CustomCardsSnapshot = { configured: boolean; cards: CustomCard[]; errors: CardFileError[] };

const PROBLEMS_FIRST: CardStatus[] = ["critical", "warning", "unknown", "ok", "off"];

export function cardHeadline(items: CustomCardItem[]): string {
  if (items.length === 0) return "No items";
  const counts = PROBLEMS_FIRST.map((status) => [status, items.filter((item) => item.status === status).length] as const);
  if (counts[3][1] === items.length) return `All ${items.length} ok`;
  return counts
    .filter(([, count]) => count > 0)
    .map(([status, count]) => `${count} ${status}`)
    .join(", ");
}

export function worstStatus(items: CustomCardItem[]): CardStatus {
  if (items.length === 0) return "unknown";
  return PROBLEMS_FIRST.find((status) => items.some((item) => item.status === status)) ?? "unknown";
}

export function staleText(card: CustomCard, nowSeconds: number | null): string {
  return nowSeconds === null ? "Stale" : `Stale, written ${formatAge(nowSeconds - card.generated_at)} ago`;
}

export function cardErrorText({ file, error }: CardFileError): string {
  return file === "." ? `The cards folder cannot be read (${error})` : `${file} skipped (${error})`;
}
