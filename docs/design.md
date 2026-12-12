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
- No D-Bus access. Docker data comes through a GET-only socket proxy, never the raw Docker socket.
- Residual proxy risk: the proxy filters by API section, not by path. `CONTAINERS=1` therefore also lets a client with the socket call container inspect (environment variables) and logs. Our code issues only `GET /containers/json?all=1`. Only uid 10001 can open the socket (mode 600), and the proxy has no network, so the exposure is limited to code running as the dashboard user.
- `pid: host` on the dashboard: `cgroup.procs` of another container lists pids that exist only in the host PID namespace (they read as 0 from inside a private one), and per-container network counters come from `/host/proc/<pid>/net/dev`. The container then sees the host process list, which the read-only `/host/proc` mount already exposes. It stays non-root (uid 10001), `no-new-privileges`, all capabilities dropped, all host mounts read-only.
- `cap_add: [CHOWN, FOWNER]` on the proxy: haproxy applies the `uid 10001 mode 600` bind options by changing the owner and mode of the socket file it creates, which fails with only `cap_drop: [ALL]`. Both capabilities act only on files the proxy can reach (its own socket volume and tmpfs). The proxy has no network, a read-only root filesystem, `no-new-privileges` and a 32 MB limit.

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
