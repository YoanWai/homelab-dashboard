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

```sh
cp dashboard.example.yaml dashboard.yaml
sudo mkdir -p /var/lib/homelab-dashboard/disk-probe
docker compose up -d --build
```

Open http://127.0.0.1:7110.

The compose file also starts `socket-proxy` ([wollomatic/socket-proxy](https://github.com/wollomatic/socket-proxy)). It has no network, mounts `/var/run/docker.sock` read-only and allows a single request, `GET /containers/json`. Inspect, logs and every other path are denied. Its socket lives in a host directory owned by uid 10001 with mode 0600, so only the dashboard user can use it. Create the directory and set the docker group id in `compose.yaml` (`user: "10001:<gid>"`, from `getent group docker`) before the first start:

```sh
sudo install -d -o 10001 -g 0 -m 0700 /var/lib/homelab-dashboard/socket
```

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

Unknown keys are rejected.

## Development

```sh
uv run pytest
cd web && npm ci && npx vitest run
```

Local dev: run `uv run python -m dashboard serve --config dashboard.yaml` (API on 127.0.0.1:8001), then `cd web && npm run dev` (Next.js dev server, proxies `/api` to port 8001).

## Resource budget

Measured on a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker, 25 containers). Details in [docs/budget-m2.md](docs/budget-m2.md).

| Metric | Target | Idle | One browser tab |
|---|---|---|---|
| Python memory | under 100 MB | 97.4 MB | 99.7 MB |
| Next.js memory | under 200 MB | 84.0 MB | 98.9 MB |
| Container CPU (average) | under 1% of one core | 0.95% | 0.77% |
| SQLite after one year | under 1 GB | about 82 MB (estimated) | |

## Roadmap

See [docs/design.md](docs/design.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
