# Homelab Dashboard

A self-hosted dashboard for a home server. Python (FastAPI) collects host metrics into SQLite, Next.js renders them live, and everything runs in one Docker image.

## Features

- Live host metrics (CPU, memory, load, network, disk, temperatures and battery where present)
- History with 1 minute, 10 minute and 1 hour retention
- Per-container CPU, memory and network (milestone 2), read from cgroups with the container list coming through a read-only Docker socket proxy
- Disk read and write rates and host uptime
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
| `checks_file` | unset | JSON file written by a host script, turns on the checks feature |
| `checks_max_age_seconds` | `600` | Age after which the checks file counts as stale |
| `watch_ping_url_file` | unset | File holding the off-site watcher ping URL (see `watcher/README.md`) |
| `watch_ping_seconds` | `60` | How often the watcher is pinged |

Unknown keys are rejected.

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

Measured on a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker, 25 containers). Details in [docs/budget-m2.md](docs/budget-m2.md).

Latest run (idle, 5 minutes, after the lean launcher):

| Metric | Target | Measured |
|---|---|---|
| Python memory (launcher + API) | under 100 MB | 74.5 MB |
| Next.js memory | under 200 MB | 83.2 MB |
| Container CPU (average) | under 1% of one core | 0.80% |
| SQLite after one year | under 1 GB | about 82 MB (estimated, may be 1.5 to 2 times that, see the budget doc) |

Earlier runs, kept as history in the budget doc: Python 97.4 MB idle and 99.7 MB with a tab, Next.js 84.0 and 98.9 MB, CPU 0.95% and 0.77%.

## Roadmap

See [docs/design.md](docs/design.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
