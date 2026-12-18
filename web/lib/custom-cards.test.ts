import { expect, test } from "vitest";
import { cardErrorText, cardHeadline, staleText, worstStatus, type CustomCard, type CustomCardItem } from "./custom-cards";

const item = (status: CustomCardItem["status"], name: string = status): CustomCardItem => ({ name, status, detail: "", description: "" });

const card = (overrides: Partial<CustomCard> = {}): CustomCard => ({
  file: "services.json",
  title: "Services",
  generated_at: 1000,
  max_age_seconds: 300,
  stale: false,
  items: [],
  ...overrides,
});

test("sums a card up, problems first", () => {
  expect(cardHeadline([])).toBe("No items");
  expect(cardHeadline([item("ok"), item("ok")])).toBe("All 2 ok");
  expect(cardHeadline([item("ok"), item("critical"), item("unknown"), item("warning"), item("critical")])).toBe(
    "2 critical, 1 warning, 1 unknown, 1 ok",
  );
});

test("the worst status colors the card", () => {
  expect(worstStatus([])).toBe("unknown");
  expect(worstStatus([item("ok"), item("unknown")])).toBe("unknown");
  expect(worstStatus([item("ok"), item("warning"), item("unknown")])).toBe("warning");
  expect(worstStatus([item("warning"), item("critical")])).toBe("critical");
  expect(worstStatus([item("ok")])).toBe("ok");
});

test("says how old a stale card is", () => {
  expect(staleText(card({ stale: true, generated_at: 1000 }), 1000 + 25 * 60)).toBe("Stale, written 25 min ago");
  expect(staleText(card({ stale: true }), null)).toBe("Stale");
});

test("explains a skipped file quietly, and the folder when it cannot be listed", () => {
  expect(cardErrorText({ file: "bad.json", error: "InvalidDocument" })).toBe("bad.json skipped (InvalidDocument)");
  expect(cardErrorText({ file: ".", error: "PermissionError" })).toBe("The cards folder cannot be read (PermissionError)");
});

test("hostile text passes through untouched for React to render as text", () => {
  const hostile = item("ok", "<img src=x onerror=alert(1)>");
  expect(cardHeadline([hostile])).toBe("All 1 ok");
  expect(cardErrorText({ file: "<b>x</b>.json", error: "JSONDecodeError" })).toBe("<b>x</b>.json skipped (JSONDecodeError)");
});

test("something turned off on purpose is counted but is not a problem", () => {
  const items = (["ok", "off", "off"] as const).map((status) => ({ name: status, status, detail: "", description: "" }));
  expect(worstStatus(items)).toBe("ok");
  expect(cardHeadline(items)).toBe("1 ok, 2 off");
  expect(worstStatus(items.slice(1))).toBe("off");
});
