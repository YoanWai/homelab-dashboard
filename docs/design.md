# Homelab Dashboard: Design

## What it is

One self-hosted dashboard for a home server. It shows host metrics with history, containers, heartbeat checks with alerts and a CI runner view. It ships as a single Docker image.

## Goals

1. One place to look for the health of a home server.
2. Keep history on the server itself.
3. Stay light enough that the server never feels it.
4. Easy to install and easy to customize.

## Non-goals

- Multi-host fleet management.
- A hosted service or cloud account.
- Replacing a full monitoring stack such as Prometheus.

## Architecture

- Python (FastAPI) owns data collection and SQLite storage.
- SQLite keeps three retention tiers: 1 minute, 10 minutes and 1 hour.
- Next.js renders the UI and proxies `/api` to Python.
- Live updates reach the browser over server-sent events (SSE).
- A launcher starts and supervises both processes in one container.
- Host mounts (`/proc`, `/sys`, a disk probe directory) are read-only.
- No D-Bus access. Docker data will come through a GET-only socket proxy, never the raw Docker socket.

## Performance budget

| Metric | Target |
|---|---|
| Python memory (launcher + API) | under 100 MB |
| Next.js memory | under 200 MB |
| Container CPU | under 1% of one core |
| SQLite size after one year | under 1 GB |

Measured results are in [budget-m1.md](budget-m1.md).

## Customization

- `dashboard.yaml` sets the host name, paths, flush interval and enabled plugins.
- Python plugins add data sources.
- Exec plugins run any program that prints JSON.

## Security notes

- The container drops all capabilities and sets `no-new-privileges`.
- The published port binds to `127.0.0.1`. Put a reverse proxy with authentication in front of it before exposing it.
- Host mounts are read-only.
- A built-in login is planned (milestone 6).

## Roadmap

1. Skeleton and budget. Done.
2. Containers.
3. Heartbeats, alerts and a remote watch mode.
4. Service and backup cards.
5. CI runner view.
6. Docs, plugin guide and built-in login.
7. Actions.

## Inspiration

- [Beszel](https://github.com/henrygd/beszel) for host and container metrics with history.
- [healthchecks.io](https://healthchecks.io) for heartbeat checks with period and grace.
- [Pitwall](https://github.com/nirtuttnauer/pitwall) (Apache-2.0) for the CI screens.
