import { cloudflareTest } from "@cloudflare/vitest-plugin";
import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    projects: [
      { test: { name: "unit", include: ["test/watch.test.ts"] } },
      {
        plugins: [cloudflareTest({
            wrangler: { configPath: "./wrangler.toml" },
            miniflare: { bindings: {
              WATCH_TOKEN: "test-token",
              NTFY_TOPIC: "test-topic",
              NTFY_TOKEN: "test-ntfy-token",
              ALERT_EMAIL_FROM: "watcher@example.test",
              ALERT_EMAIL_TO: "owner@example.test",
            } },
          })],
        test: { name: "worker", include: ["test/worker.test.ts"] },
      },
    ],
  },
});
