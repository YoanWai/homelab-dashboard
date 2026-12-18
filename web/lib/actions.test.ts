import { expect, test } from "vitest";
import { canRunCi, cancelAction, containerActions, environmentAction, rerunAction } from "./actions";

test("a running container can be restarted or stopped, a stopped one started", () => {
  expect(containerActions("web-1", true).map((action) => action.path)).toEqual([
    "/api/containers/web-1/restart",
    "/api/containers/web-1/stop",
  ]);
  expect(containerActions("web-1", false).map((action) => action.label)).toEqual(["Start"]);
});

test("only failed and cancelled runs offer a re-run", () => {
  const result = { repo: "acme/app", run_id: 7, workflow: "CI" };
  expect(rerunAction({ ...result, conclusion: "failure" })?.path).toBe("/api/ci/runs/7/rerun-failed");
  expect(rerunAction({ ...result, conclusion: "cancelled" })?.path).toBe("/api/ci/runs/7/rerun");
  expect(rerunAction({ ...result, conclusion: "success" })).toBeNull();
  expect(rerunAction({ ...result, run_id: 0, conclusion: "failure" })).toBeNull();
  expect(cancelAction({ ...result, run_id: 0 })).toBeNull();
  expect(cancelAction(result)?.body).toEqual({ repo: "acme/app" });
});

test("CI actions show only for owners with a token", () => {
  expect(canRunCi(["acme"], "Acme/app")).toBe(true);
  expect(canRunCi(["acme"], "other/app")).toBe(false);
});

test("an environment with anything running is stopped, an off one is started", () => {
  const shop = { name: "Web shop", containers: ["db", "web"] };
  expect(environmentAction(shop, 1)).toMatchObject({ path: "/api/environments/Web%20shop/stop", danger: true });
  expect(environmentAction(shop, 0)).toMatchObject({ path: "/api/environments/Web%20shop/start", danger: false });
});
