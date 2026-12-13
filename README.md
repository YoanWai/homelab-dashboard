# Homelab Dashboard

A self-hosted dashboard for a home server. Python (FastAPI) collects host metrics into SQLite, Next.js renders them live, and everything runs in one Docker image.

## Features

- Live host metrics (CPU, memory, load, network, disk, temperatures and battery where present)
- History with 1 minute, 10 minute and 1 hour retention
- Per-container CPU, memory and network (milestone 2), read from cgroups with the container list coming through a read-only Docker socket proxy
- Disk read and write rates and host uptime
- Alerts pushed through ntfy: thresholds, containers that should run, host checks from a JSON file, heartbeats (milestone 3)
- Off-site outage watch: a Cloudflare Worker that pushes when the dashboard stops pinging it
- Dark, animated dashboard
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
docker compose up -d --build
```

Open http://127.0.0.1:7110.

The compose file also starts `socket-proxy` ([wollomatic/socket-proxy](https://github.com/wollomatic/socket-proxy)). It has no network, mounts `/var/run/docker.sock` read-only and allows a single request, `GET /containers/json`. Inspect, logs and every other path are denied. The proxy runs as uid 10002 with the host docker group (`DOCKER_GID` in `.env`, required). The dashboard runs as uid 10001, group 10001. The socket directory has the setgid bit and group 10001, so the proxy's socket (mode 0660) belongs to group 10001 and only the dashboard can connect.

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
| `alerts` | unset | Alert settings (see Alerts), unset turns alerts off |
| `heartbeats` | `[]` | Heartbeat checks (see Heartbeats) |
| `checks_file` | unset | JSON file written by a host script, turns on the checks feature |
| `checks_max_age_seconds` | `600` | Age after which the checks file counts as stale |
| `watch_ping_url_file` | unset | File holding the off-site watcher ping URL (see `watcher/README.md`) |
| `watch_ping_seconds` | `60` | How often the watcher is pinged |

Unknown keys are rejected.

### Secrets and host files

The compose file mounts three host paths read-only. Each has a generic default and can be moved with a variable in `.env`:

| Variable | Default | Mounted at |
|---|---|---|
| `DASHBOARD_NTFY_TOPIC_FILE` | `/etc/homelab-dashboard/ntfy-topic` | `/secrets/ntfy-topic` |
| `DASHBOARD_WATCH_URL_FILE` | `/etc/homelab-dashboard/watch-url` | `/secrets/watch-url` |
| `DASHBOARD_CHECKS_DIR` | `/var/lib/homelab-dashboard/checks` | `/host-checks` |

The dashboard runs as uid 10001, so give the files group 10001 and mode 0440 (directory 0750). Docker creates a missing path as an empty directory, so create the files before the first `docker compose up`. The topic and the watch URL are secrets: keep them out of the repo and out of `dashboard.yaml`. Then point the settings at the mounts: `alerts.ntfy_topic_file: /secrets/ntfy-topic`, `watch_ping_url_file: /secrets/watch-url`, `checks_file: /host-checks/checks.json`.

### Alerts

```yaml
alerts:
  silent: true
  ntfy_url: https://ntfy.sh
  ntfy_topic_file: /secrets/ntfy-topic
  containers_expected_running: [my-app]
```

Each alert has a stable key, a severity (`warning` or `critical`) and a message. It pushes once when it fires and once when it resolves, and the state survives restarts. `silent: true` (the default) logs `silent mode, would send ...` and pushes nothing, so a new install can run next to an older alerting setup. An alert that fired in silent mode sends no resolve later. `ntfy_topic_file` is required when `silent` is false. If ntfy is unreachable the push stays pending and is retried on the next cycle.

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

Each heartbeat gets a secret ping path, generated on the server. `GET /api/heartbeats/<name>/url` returns it, and the page shows it masked with a copy button. A job pings it with `curl -fsS -m 10 http://127.0.0.1:7110/ping/<token>` (GET, POST or HEAD). States: `new` (never pinged), `up`, `late` (past the period, within the grace) and `down` (past period plus grace). `down` fires an alert and the next ping resolves it.

### Off-site watcher

The dashboard cannot report its own outage, or the outage of the network it runs on. `watcher/` is a Cloudflare Worker that does: the dashboard POSTs to it every `watch_ping_seconds`, and when no ping arrives for 180 s the Worker pushes "down" to the same ntfy topic, then "back up" when pings return. Deploy it and get the ping URL as described in [watcher/README.md](watcher/README.md), write the URL into the watch URL file, and set `watch_ping_url_file`. `/api/alerts` shows the last successful ping and the last error under `watch`.

Known limitation: ntfy.sh limits anonymous publishing per source IP, and Workers send from shared Cloudflare addresses. In our live test on 2026-12-13 every push from the Worker to ntfy.sh got HTTP 429, so the down push never arrived. The Worker retries every 60 s while the outage lasts. If pings return before a retry succeeds, the pending down push is dropped and no back up push is sent.

### Checks file

A host script rewrites `checks_file` regularly (under 1 MB). Writers must write atomically: write a temp file in the same directory, then rename it over `checks_file`. The path must be a regular file.

```json
{"generated_at": 1760000000, "checks": [{"key": "backup-stale", "ok": false, "severity": "warning", "message": "last backup 3 days ago"}]}
```

`generated_at` is unix seconds. Keys match `[A-Za-z0-9_.:-]{1,128}`, severity is `warning` (default) or `critical`. A failing check raises the alert `check:<key>`. A missing, unreadable or stale file raises one `checks:stale` alert and leaves the other check alerts as they were. Invalid entries are skipped with one log warning each. A failing check whose entry becomes invalid keeps its previous alert state, and a check that disappears from a fresh file resolves, also after a dashboard restart. `generated_at` must be finite and at most 300 s in the future. Messages are cleaned of control characters and cut to 200 characters.

## Development

```sh
uv run pytest
cd web && npm ci && npx vitest run
```

Local dev: run `uv run python -m dashboard serve --config dashboard.yaml` (API on 127.0.0.1:8001), then `cd web && npm run dev` (Next.js dev server, proxies `/api` to port 8001).

## Resource budget

Measured on a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker). Details in [docs/budget-m3.md](docs/budget-m3.md).

Latest runs (milestone 3, alerts live, idle, two runs of 5 minutes):

| Metric | Target | Measured |
|---|---|---|
| Python memory (launcher + API) | under 100 MB | 82.4 and 84.6 MB |
| Next.js memory | under 200 MB | 78.6 and 78.8 MB |
| Container CPU (average) | under 1% of one core | 1.11% and 1.06% (missed, see the budget doc) |
| SQLite after one year | under 1 GB | about 82 MB (estimated in [docs/budget-m2.md](docs/budget-m2.md), may be 1.5 to 2 times that) |

Earlier runs are kept in [docs/budget-m1.md](docs/budget-m1.md) and [docs/budget-m2.md](docs/budget-m2.md).

## Roadmap

See [docs/design.md](docs/design.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
