# Homelab Dashboard

A self-hosted dashboard for a home server. Python (FastAPI) collects host metrics into SQLite, Next.js renders them live, and everything runs in one Docker image.

## Features

- Live host metrics (CPU, memory, load, network, disk, temperatures and battery where present)
- History with 1 minute, 10 minute and 1 hour retention
- Per-container CPU, memory and network (milestone 2), read from cgroups with the container list coming through a read-only Docker socket proxy
- Disk read and write rates and host uptime
- Alerts pushed through ntfy: thresholds, containers that should run, host checks from a JSON file, heartbeats (milestone 3)
- Off-site outage watch: a Cloudflare Worker that pushes when the dashboard stops pinging it
- CI runner view with history and insights
- Login with Cloudflare Access or a password
- Your own cards and charts from any program that prints JSON
- Optional actions: start, stop and restart listed containers, re-run and cancel CI runs, with a confirm step and an action log
- Dark, animated dashboard with a page per topic: overview, health, services, containers, CI and history
- Crash-safe launcher that supervises the API and the web server
- One Docker image

## Quick start

Requirements: Linux with cgroup v2 and Docker using the systemd cgroup driver (`docker info` shows `Cgroup Driver: systemd` and `Cgroup Version: 2`). Per-container metrics are read from `/sys/fs/cgroup/system.slice/docker-<id>.scope`. Without that layout the containers list still shows, metrics stay empty and the log warns once per container.

```sh
cp dashboard.example.yaml dashboard.yaml
echo "DOCKER_GID=$(getent group docker | cut -d: -f3)" > .env
sudo mkdir -p /var/lib/homelab-dashboard/disk-probe
sudo install -d -o 10002 -g 10001 -m 2750 /var/lib/homelab-dashboard/socket
sudo install -d -g 10001 -m 0750 /etc/homelab-dashboard /var/lib/homelab-dashboard/checks
sudo install -g 10001 -m 0440 /dev/null /etc/homelab-dashboard/ntfy-topic
sudo install -g 10001 -m 0440 /dev/null /etc/homelab-dashboard/watch-url
sudo install -d -g 10001 -m 0750 /etc/homelab-dashboard/private /var/lib/homelab-dashboard/plugins
docker compose up -d
```

This pulls `ghcr.io/yoanwai/homelab-dashboard:main` (amd64). Add `--build` to build it from the source instead.

Open http://127.0.0.1:7110.

The compose file also starts `socket-proxy` ([wollomatic/socket-proxy](https://github.com/wollomatic/socket-proxy)). It has no network, mounts `/var/run/docker.sock` read-only and allows a single request, `GET /containers/json`. Inspect, logs and every other path are denied. The proxy runs as uid 10002 with the host docker group (`DOCKER_GID` in `.env`, required). The dashboard runs as uid 10001, group 10001. The socket directory has the setgid bit and group 10001, so the proxy's socket (mode 0660) belongs to group 10001 and only the dashboard can connect.

Container changes (`created`, `started`, `stopped` with exit code, `restarted`, `removed`) are derived from consecutive container lists, kept 7 days (trimmed to 2,000 rows hourly) and served by `GET /api/containers/events?since=<unix>` (default last 24 hours, newest first, max 500). The first list after a dashboard start records nothing. A restart is detected when a running container reports `Up N seconds` with N younger than the time since the previous poll.

Containers on the host network or sharing another container's network (`network_mode: host`, `container:...`, `service:...`) show "Host network" or "Shared network" instead of rates, because their counters are not their own.

The dashboard runs with `pid: host` so cgroup process ids resolve to `/host/proc/<pid>/net/dev` for per-container network rates. That shows it the host process list, which the read-only `/host/proc` mount already exposes. It stays non-root with `no-new-privileges` and every capability dropped. See [docs/design.md](docs/design.md).

The disk probe directory must live on the filesystem you want to measure (usually the root filesystem). The compose file mounts it read-only at `/host/root`, and disk usage is read from there. Change the path in `compose.yaml` to probe another filesystem.

## Configuration

`dashboard.yaml` keys:

| Key | Default | Meaning |
|---|---|---|
| `host` | required | Name shown on the dashboard |
| `db_path` | required | SQLite file path |
| `proc_root` | `/proc` | Where host `/proc` is mounted |
| `sys_root` | `/sys` | Where host `/sys` is mounted |
| `disk_root` | `/` | Path used for disk usage |
| `cgroup_root` | `/sys/fs/cgroup` | Where the host cgroup v2 tree is mounted (`/host/sys/fs/cgroup` in compose) |
| `docker_socket` | unset | Docker API socket, required by the `containers` plugin (`/socket-proxy/docker.sock` in compose) |
| `flush_seconds` | `10` | How often samples are written |
| `python_port` | `8001` | Internal API port |
| `plugins` | `["server"]` | Enabled plugins (`server`, `containers`) |
| `exec_plugins` | `[]` | Programs that print a JSON card (see the [plugin guide](docs/plugins.md)) |
| `auth` | unset | Login (see Login), unset means anyone who can reach the port can read the dashboard |
| `actions` | unset | Container and CI actions (see Actions), needs `auth` |
| `alerts` | unset | Alert settings (see Alerts), unset turns alerts off |
| `heartbeats` | `[]` | Heartbeat checks (see Heartbeats) |
| `checks_file` | unset | JSON file written by a host script, turns on the checks feature |
| `checks_max_age_seconds` | `600` | Age after which the checks file counts as stale |
| `cards_dir` | unset | Folder of card JSON files, turns on custom cards (see Custom cards) |
| `ci_snapshot_file` | unset | Runrack snapshot JSON (`runrack.snapshot/v1`), turns on the CI view (see CI view) |
| `runner_logs_socket` | `/logs-socket/logs.sock` | Unix socket of a host helper that streams a runner's live job log (see Live runner logs). Without it the drawer says logs are not available |
| `ci_history_days` | `90` | How long finished CI results are kept (at most 20,000 rows) |
| `containers_port_label` | unset | Container label whose comma-separated integers are shown as extra ports (invalid parts skipped with one warning per container) |
| `container_descriptions_file` | unset | Text file with lines `<container-or-project> <description>`, `#` comments allowed, re-read every 60 s. A container name match wins over its project |
| `watch_ping_url_file` | unset | File holding the off-site watcher ping URL (see `watcher/README.md`) |
| `watch_ping_seconds` | `60` | How often the watcher is pinged |

Unknown keys are rejected.

### Secrets and host files

The compose file mounts these host paths read-only. Each has a generic default and can be moved with a variable in `.env`:

| Variable | Default | Mounted at |
|---|---|---|
| `DASHBOARD_NTFY_TOPIC_FILE` | `/etc/homelab-dashboard/ntfy-topic` | `/secrets/ntfy-topic` |
| `DASHBOARD_WATCH_URL_FILE` | `/etc/homelab-dashboard/watch-url` | `/secrets/watch-url` |
| `DASHBOARD_CHECKS_DIR` | `/var/lib/homelab-dashboard/checks` | `/host-checks` |
| `DASHBOARD_CARDS_DIR` | `/var/lib/homelab-dashboard/cards` | `/host-cards` |
| `DASHBOARD_DESCRIPTIONS_FILE` | `/etc/homelab-dashboard/descriptions.conf` | `/config/descriptions.conf` |
| `DASHBOARD_CI_DIR` | `/var/lib/homelab-dashboard/ci` | `/host-ci` |
| `DASHBOARD_PLUGINS_DIR` | `/var/lib/homelab-dashboard/plugins` | `/plugins` |
| `DASHBOARD_PRIVATE_DIR` | `/etc/homelab-dashboard/private` | `/private` |

The dashboard runs as uid 10001, so give the files group 10001 and mode 0440 (directory 0750). Docker creates a missing path as an empty directory, so create the files before the first `docker compose up`. The topic and the watch URL are secrets: keep them out of the repo and out of `dashboard.yaml`. Then point the settings at the mounts: `alerts.ntfy_topic_file: /secrets/ntfy-topic`, `watch_ping_url_file: /secrets/watch-url`, `checks_file: /host-checks/checks.json`, `cards_dir: /host-cards`, `container_descriptions_file: /config/descriptions.conf`, `ci_snapshot_file: /host-ci/runrack.json`. Docker mounts a single file by inode, so a descriptions file that is replaced (a new file renamed over it, as `install` and many editors do) shows up only after `docker compose restart dashboard`.

### Login

Set `auth` before the dashboard is reachable from outside the machine. Every path then needs a login, except `/api/health` (which says only `ok`), the login itself and `/ping/<token>`.

```yaml
auth:
  password_hash_file: /private/password-hash
  cloudflare_access:
    team_domain: my-team.cloudflareaccess.com
    audience: <application audience tag>
    emails: [me@example.com]
  guest_hosts: ["127.0.0.1:7110"]
```

Use one login or both:

- **Password.** Run `docker compose exec dashboard python -m dashboard hash-password`, then put the printed line in `/etc/homelab-dashboard/private/password-hash` (group 10001, mode 0440) and restart. A login lasts 30 days. After 5 wrong passwords in a row each try has to wait, up to 60 seconds. That wait applies to everyone, because the dashboard has no client address it can trust. A new password signs everybody out.
- **Cloudflare Access.** The dashboard checks the signature, issuer, audience, expiry and email of the token that Access adds to each request, so a request that skips Access is refused. Create the Access application before you add the public hostname. `COMPOSE_PROFILES=tunnel` also starts `cloudflared` with the token from `/etc/homelab-dashboard/tunnel-token` (owner root, mode 0400, move it with `DASHBOARD_TUNNEL_TOKEN_FILE`). Point the tunnel's public hostname at `http://dashboard:3000`.

`guest_hosts` lists `Host` values that may read the dashboard without a login, for example the loopback address. Guests see no ping URLs and cannot use actions. Only list a host when the port is published on `127.0.0.1`, because a client can choose its own `Host` header. Requests that carry proxy headers such as `cf-ray` or `x-real-ip` are never guests. A reverse proxy that adds only `x-forwarded-for` is not detected, so set its own `Host` or leave `guest_hosts` empty.

### Actions

Off by default. Actions need `auth` and a signed-in user. Each one asks for a confirmation and is kept in a log (the last 1,000) with the time, the user and the result.

```yaml
actions:
  docker_socket: /actions-proxy/docker.sock
  containers: [my-app, my-db]
  github_token_files:
    my-org: /private/github-token-my-org
```

**Containers.** Start, stop and restart work for the names in `containers` only. They go through a second socket proxy that enforces the same list, so add it to `.env` too, separated by `|`, with a dot written as `\.`:

```sh
sudo install -d -o 10002 -g 10001 -m 2750 /var/lib/homelab-dashboard/actions-socket
echo "COMPOSE_PROFILES=actions" >> .env
echo "DASHBOARD_ACTION_CONTAINERS=my-app|my-db" >> .env
```

Leave the dashboard, its proxies and your tunnel off the list, otherwise one click can lock you out.

**Environments.** Group listed containers to get one switch per group on the Overview page. Starts follow the listed order, so put databases first:

```yaml
actions:
  environments:
    - name: My app
      containers: [my-db, my-app]
```

**Host jobs.** A button on a custom card can start a job on the host. The dashboard only creates `<name>.request` in `jobs_dir`, and the host decides what to run, for example with a systemd path unit that watches the file (`PathExists=`) and a service that deletes it first. Let the job rewrite its card when it starts, with an item named `running now`, and again when it ends.

```yaml
actions:
  jobs_dir: /jobs
  jobs:
    - {name: cleanup, label: Clean up now, card: cleanup.json}
```

```sh
sudo install -d -o 10001 -g 10001 -m 0750 /var/lib/homelab-dashboard/jobs
```

**CI.** With `github_token_files`, failed and cancelled runs get a "Re-run" button and running jobs a "Cancel run" button. A fine-grained token belongs to one user or organization, so the setting maps each owner to its token file. Give each token only `Actions: read and write` on the repositories you want. Only runs that the dashboard has seen are accepted.

### Alerts

```yaml
alerts:
  silent: true
  ntfy_url: https://ntfy.sh
  ntfy_topic_file: /secrets/ntfy-topic
  containers_expected_running: [my-app]
```

Each alert has a stable key, a severity (`warning` or `critical`) and a message. It pushes once when it fires and once when it resolves, and the state survives restarts. `silent: true` (the default) logs `silent mode, would send ...` and pushes nothing, so a new install can run next to an older alerting setup. An alert that fired in silent mode sends no resolve later. `ntfy_topic_file` is required when `silent` is false. Optional `ntfy_token_file` points at a file holding an ntfy access token, sent as a Bearer header. If ntfy is unreachable the push stays pending and is retried on the next cycle.

Default threshold rules (evaluated every 30 s): root disk over 85%, memory available under 10% for 2 samples, swap over 50% for 2 samples, memory pressure `some avg10` over 5 for 2 samples, battery under 15% for 2 samples and under 3% (critical). `rules` replaces the whole default list:

```yaml
  rules:
    - {key: disk_high, series: server.disk.root.used_percent, op: ">", value: 85, severity: warning, message: "Root disk {value}% used"}
```

`sustained` (default 1) is the number of samples in a row needed to fire and to resolve. Optional `when_series`, `when_op` and `when_value` add a guard. Each name in `containers_expected_running` raises `container:<name>:down` while that container is not running (needs the `containers` plugin).

### Heartbeats

```yaml
heartbeats:
  - name: nightly-backup
    period_seconds: 86400
    grace_seconds: 3600
    severity: warning
```

Each heartbeat gets a secret ping path, generated on the server. `GET /api/heartbeats/<name>/url` returns it, and the page shows it masked with a copy button. With `auth` set, only a signed-in user gets it. Without `auth`, anyone who can reach the API does. A job pings it with `curl -fsS -m 10 http://127.0.0.1:7110/ping/<token>` (GET, POST or HEAD). States: `new` (never pinged), `up`, `late` (past the period, within the grace) and `down` (past period plus grace). `down` fires an alert and the next ping resolves it.

### Off-site watcher

The dashboard cannot report its own outage, or the outage of the network it runs on. `watcher/` is a Cloudflare Worker that does: the dashboard POSTs to it every `watch_ping_seconds`, and when no ping arrives for 180 s the Worker emails "down", then "back up" when pings return. Email goes out through Cloudflare Email Routing. ntfy is an optional second channel. Deploy it and get the ping URL as described in [watcher/README.md](watcher/README.md), write the URL into the watch URL file, and set `watch_ping_url_file`. `/api/alerts` shows the last successful ping and the last error under `watch`.

### Checks file

A host script rewrites `checks_file` regularly (under 1 MB). Writers must write atomically: write a temp file in the same directory, then rename it over `checks_file`. The path must be a regular file.

```json
{"generated_at": 1760000000, "checks": [{"key": "backup-stale", "ok": false, "severity": "warning", "message": "last backup 3 days ago"}]}
```

`generated_at` is unix seconds. Keys match `[A-Za-z0-9_.:-]{1,128}`, severity is `warning` (default) or `critical`. A failing check raises the alert `check:<key>`. A missing, unreadable or stale file raises one `checks:stale` alert and leaves the other check alerts as they were. Invalid entries are skipped with one log warning each. A failing check whose entry becomes invalid keeps its previous alert state, and a check that disappears from a fresh file resolves, also after a dashboard restart. `generated_at` must be finite and at most 300 s in the future. Messages are cleaned of control characters and cut to 200 characters.

### Custom cards

Host scripts drop one JSON file per card into `cards_dir` (up to 20 files named `*.json`, read in file name order, the rest are reported as `TooManyFiles`). Each file is at most 256 KB, a regular file, and written atomically: write a temp file in the same directory (not ending in `.json`), then rename it over the card. Cards are display only and never raise alerts, use the checks file for that.

```json
{"version": 1, "title": "Services", "generated_at": 1760000000, "max_age_seconds": 300, "items": [{"name": "web-editor", "status": "ok", "detail": "120 ms", "description": "editor web app"}]}
```

`version` must be `1`. `generated_at` is unix seconds, finite and at most 300 s in the future. `max_age_seconds` is optional (an integer, default 600, values above 86400 are clamped to 86400), a card older than that shows as stale. `status` is `ok`, `warning`, `critical`, `unknown` or `off` (turned off on purpose, not a problem). Limits: `title` 60 characters, `name` 64, `detail` 120, `description` 160, 200 items per card. Text is cleaned of control characters, cut with `...` and rendered as plain text. A `title` that is empty after cleaning invalidates the card. Files whose name starts with `.` are ignored. Unknown keys are ignored. A wrong type on a known key skips that item (one log warning per file and item), or invalidates the card for a wrong top-level key. An invalid or half-written file keeps the previous good card on the page (it goes stale as it ages) and adds an entry to `errors` in `GET /api/custom-cards`, with one log warning per file. A deleted file removes its card on the next read. Files are re-read at most every 15 s.

### CI view

runrack v0.4.0 or newer writes runrack's snapshot JSON to `ci_snapshot_file` (a regular file, at most 2 MB, replaced atomically). Only `"schema": "runrack.snapshot/v1"` is accepted. The file is re-read at most every 10 s and a snapshot whose `takenAt` is older than 60 s counts as stale. An unreadable, half-written or wrong-schema file keeps the last good view, marks it stale and reports the reason in `error` (one log warning per distinct error). Text is cleaned of control characters and cut to a fixed length, and `url` fields pass through only when they start with `https://github.com/`. The dashboard makes no GitHub API calls. Mount the folder, not the file, so each replaced snapshot is seen.

Run runrack as a long-running service so it also keeps its job history: `runrack --json-file <dir>/runrack.json --every 10s --no-api`. See the runrack README for the unit. A service running as root needs a persistent `XDG_STATE_HOME` for the job history. Make `<dir>` group 10001 with mode 2750 (setgid). runrack writes the file with mode 0640, so the dashboard container (uid 10001) can read it.

`GET /api/ci` returns the runners from the latest good snapshot (job, steps, `steps_done` of `steps_total`, `elapsed_seconds` measured at `takenAt`, `expected_seconds`) and the last 50 finished results from history. Every finished result seen in `recent` or `runners[].last` is stored once, keyed by runner id, job id, run id, attempt, job name and finish time, so repeated snapshots and restarts add no duplicates. Rows older than `ci_history_days` are dropped, the table is capped at 20,000 rows and pruned at most hourly.

`GET /api/ci/insights?days=14` (1 to 90) returns per day job, pass and fail counts, median and p90 duration (nearest rank, success and failure runs only, at least 3 runs per repo, workflow and job name), the 10 failures that cost the most runner time, and flaky jobs (the same repo, sha and job name with a failure followed by a later success). Days are the server's local dates of the finish time. Set `TZ` in `.env` (for example `TZ=Europe/Berlin`) so days follow your local time. The default is UTC.

### Live runner logs

Clicking a runner card (or its Logs button) on the CI page opens a drawer with that runner's live job log. The browser opens `GET /api/ci/runners/<slot>/logs` (Server-Sent Events) only while the drawer is open and closes it with the drawer, so nothing streams in the background. The slot is the runner's GitHub name without the `zenbook-` prefix (`zenbook-hamitaperim-1` is `hamitaperim-1`), or the `runner-<slot>` part of its Incus id. Only signed-in viewers get logs: guests, including guest hosts, get 401, because a job log can hold anything a build prints. Like `/api/stream`, the stream ends hourly so the login is checked again. The drawer keeps the newest 2,000 lines (at most 512 KB), drops timestamps and colour codes, and follows the bottom until you scroll up.

The dashboard reads nothing from runners itself. It relays the stream of a host helper on `runner_logs_socket`, which answers `GET /logs/<slot>` with `event: status` (`{"state": "waiting" | "streaming" | "ended", ...}`) and `event: log` (`{"text": "..."}`) events. The homelab repo's `homelab-dashboard-logs` is one: it tails the runner's `_diag/pages` job log, keeps a fixed slot list, and listens on `/var/lib/homelab-dashboard/logs-socket/logs.sock` (folder root:10001 0750, socket 0660), which compose mounts read-only at `/logs-socket` (`DASHBOARD_LOGS_SOCKET_DIR` in `.env` changes the host folder). Unknown slots give 404, a missing or failing helper 503.

## Development

```sh
uv run pytest
cd web && npm ci && npx vitest run
```

Local dev: run `PYTHONPATH=server uv run python -m dashboard serve --config dashboard.yaml` (API on 127.0.0.1:8001), then `cd web && npm run dev` (Next.js dev server, proxies `/api` to port 8001).

## Resource budget

Measured on a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker). Details in [docs/budget-m7.md](docs/budget-m7.md).

Latest run (milestone 7, login and actions on, 30 samples):

| Metric | Target | Measured |
|---|---|---|
| Python memory (launcher + API) | under 100 MB | 97.3 MB |
| Next.js memory | under 200 MB | 82.6 MB |
| Container CPU (average) | under 1% of one core | 0.73% |
| SQLite after one year | under 1 GB | about 82 MB (estimated in [docs/budget-m2.md](docs/budget-m2.md), may be 1.5 to 2 times that) |

Earlier runs are kept in [docs/budget-m1.md](docs/budget-m1.md), [docs/budget-m2.md](docs/budget-m2.md), [docs/budget-m3.md](docs/budget-m3.md), [docs/budget-m4.md](docs/budget-m4.md) and [docs/budget-m5.md](docs/budget-m5.md).

## Roadmap

See [docs/design.md](docs/design.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
