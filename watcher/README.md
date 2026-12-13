# homelab-watcher

A Cloudflare Worker with one Durable Object that notices when the dashboard stops pinging and pushes a notification through ntfy. It runs off-site, so it still reports when the whole home network is down.

The dashboard POSTs to the ping URL every 60 s. If no ping arrives for `GRACE_SECONDS` (default 180), the Worker sends a "down" push. The next ping sends one "back up" push. Repeated pings while up send nothing. If ntfy is unreachable the push stays pending and is retried every 60 s.

## Deploy

```sh
cd watcher
npm install
npx wrangler deploy
npx wrangler secret put WATCH_TOKEN   # long random string, for example: openssl rand -base64 24 | tr '+/' '-_'
npx wrangler secret put NTFY_TOPIC    # your private ntfy topic
```

Optional variables live in `wrangler.toml`: `NTFY_URL` (default `https://ntfy.sh`), `GRACE_SECONDS` (default `180`), `WATCH_NAME` (label in push titles, default `homelab`).

## Ping URL

```
https://homelab-watcher.<your-workers-subdomain>.workers.dev/ping/<WATCH_TOKEN>
```

Put that URL in a file readable by the dashboard and point `watch_ping_url_file` at it. The URL contains the token, so keep the file private and never commit it.

Check the state with `GET /status/<WATCH_TOKEN>`, which returns `{"state", "last_ping", "grace_seconds"}` (`state` is `new`, `up` or `down`). Any other path, method or token returns a plain 404.

## Free tier

The Worker handles about 1,440 pings a day, and the Durable Object is SQLite-backed, which the Workers free plan supports. This stays far below the free limits.

## Develop

```sh
npm test
npm run typecheck
```
