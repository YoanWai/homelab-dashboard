import { expect, test } from "vitest";
import { pathOf, VIEWS, viewFromPath } from "./views";

test("every view has its own address and unknown ones have none", () => {
  for (const view of VIEWS) expect(viewFromPath(pathOf(view.id))).toBe(view.id);
  expect(new Set(VIEWS.map((view) => view.path)).size).toBe(VIEWS.length);
  expect(viewFromPath("/nope")).toBeNull();
  expect(viewFromPath("/ci/x")).toBeNull();
});
