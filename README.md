# Homelab Dashboard

A self-hosted dashboard for a home server. Python (FastAPI) collects host metrics into SQLite, Next.js renders them live, and everything runs in one Docker image.

## Features (milestone 1)

- Live host metrics (CPU, memory, load, network, disk, temperatures and battery where present)
- History with 1 minute, 10 minute and 1 hour retention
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
| `flush_seconds` | `10` | How often samples are written |
| `python_port` | `8001` | Internal API port |
| `plugins` | `["server"]` | Enabled plugins |

Unknown keys are rejected.

## Development

```sh
uv run pytest
cd web && npm ci && npx vitest run
```

Local dev: run `uv run python -m dashboard serve --config dashboard.yaml` (API on 127.0.0.1:8001), then `cd web && npm run dev` (Next.js dev server, proxies `/api` to port 8001).

## Resource budget

Measured on a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker). Details in [docs/budget-m1.md](docs/budget-m1.md).

| Metric | Target | Idle | One browser tab |
|---|---|---|---|
| Python memory | under 100 MB | 95.7 MB | 95.9 MB |
| Next.js memory | under 200 MB | 83.2 MB | 96.2 MB |
| Container CPU (average) | under 1% of one core | 0.59% | 0.68% |
| SQLite after one year | under 1 GB | about 14 MB (estimated) | |

## Roadmap

See [docs/design.md](docs/design.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
