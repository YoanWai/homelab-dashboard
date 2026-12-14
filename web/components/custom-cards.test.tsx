import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { CustomCardsSection } from "./custom-cards";

test("renders hostile card text as plain text", () => {
  const hostile = "<img src=x onerror=alert(1)>";
  const markup = renderToStaticMarkup(
    <CustomCardsSection
      snapshot={{
        configured: true,
        cards: [
          {
            file: "a.json",
            title: hostile,
            generated_at: 0,
            max_age_seconds: 60,
            stale: true,
            items: [{ name: hostile, status: "critical", detail: "x".repeat(120), description: "<script>alert(2)</script>" }],
          },
        ],
        errors: [{ file: "<b>bad</b>.json", error: "JSONDecodeError" }],
      }}
      error={null}
    />,
  );
  expect(markup).not.toContain("<img");
  expect(markup).not.toContain("<script");
  expect(markup).not.toContain("<b>");
  expect(markup).toContain("&lt;img src=x onerror=alert(1)&gt;");
  expect(markup).toContain("Stale");
});
