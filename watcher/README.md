# homelab-watcher

A Cloudflare Worker with one Durable Object that notices when the dashboard stops pinging and emails you. It runs off-site, so it still reports when the whole home network is down.

The dashboard POSTs to the ping URL every 60 s. If no ping arrives for `GRACE_SECONDS` (default 180), the Worker sends "down". The next ping sends one "back up", as long as the down notice reached at least one channel. Repeated pings while up send nothing.

Channels:

- Email (primary) through Cloudflare Email Routing and the `EMAIL` send binding. Needs the secrets `ALERT_EMAIL_FROM` (an address on a zone with Email Routing enabled) and `ALERT_EMAIL_TO` (a verified Email Routing destination address in the same account).
- ntfy (optional), only when the `NTFY_TOPIC` secret is set. ntfy.sh rate-limits anonymous publishing per source IP, and Workers share Cloudflare addresses, so set `NTFY_TOKEN` (an ntfy access token, sent as a Bearer header) as well.

Each channel keeps its own retry: a failed send is retried after 60 s, and an ntfy 429 waits for its `Retry-After` (at least 60 s, at most 10 min). A channel that already delivered a notice is never asked again for the same notice.

## Deploy

1. In the Cloudflare dashboard, enable Email Routing on the zone you send from, and add your inbox under Email Routing, Destination addresses. Click the link in the verification email. `npx wrangler email routing addresses list` shows the verified date.
2. Deploy and set the secrets:

```sh
cd watcher
npm install
npx wrangler deploy
openssl rand -hex 32 | tr -d '\n' | npx wrangler secret put WATCH_TOKEN   # keep a copy for the ping URL
npx wrangler secret put ALERT_EMAIL_FROM   # for example watcher@your-domain
npx wrangler secret put ALERT_EMAIL_TO     # your verified destination address
npx wrangler secret put WATCH_NAME         # label in the subject, for example the host name
npx wrangler secret put NTFY_TOPIC         # optional
npx wrangler secret put NTFY_TOKEN         # optional, needed with ntfy.sh
```

Secrets survive later deploys, so a plain `npx wrangler deploy` keeps them. Variables in `wrangler.toml`: `NTFY_URL` (default `https://ntfy.sh`) and `GRACE_SECONDS` (default `180`). `WATCH_NAME` defaults to `homelab`.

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
