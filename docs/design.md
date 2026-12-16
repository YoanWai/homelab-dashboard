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
- The proxy (`wollomatic/socket-proxy`, pinned by tag and digest) allows one request: `GET ^/(v[0-9.]+/)?containers/json$`. Everything else, including container inspect, logs, version and every non-GET method, gets 403 or 405. The query string is not part of the matched path, so `?all=1` passes. Our code issues only that call.
- `pid: host` on the dashboard: `cgroup.procs` of another container lists pids that exist only in the host PID namespace (they read as 0 from inside a private one), and per-container network counters come from `/host/proc/<pid>/net/dev`. The container then sees the host process list, which the read-only `/host/proc` mount already exposes. It stays non-root (uid 10001), `no-new-privileges`, all capabilities dropped, all host mounts read-only.
- The proxy runs as `10002:<host docker group id>` (`DOCKER_GID`, required in `.env`): the group lets it read `/var/run/docker.sock` (mounted read-only). The dashboard runs as `10001:10001`. The two never share a uid, so under `pid: host` the dashboard cannot open the proxy's `/proc/<pid>/root` or other ptrace-guarded files, and a host docker gid of 10001 or any other value changes nothing. The socket directory is owned by `10002:10001` with mode 2750: the setgid bit gives the socket group 10001 (socket-proxy has no flag for the socket's group), and the socket mode 0660 lets only that group connect. The proxy has no network, a read-only root filesystem, `cap_drop: [ALL]`, `no-new-privileges` and a 32 MB limit.
- Under `pid: host`, tini is not PID 1, so it runs with `-s` (child subreaper) to keep reaping orphaned grandchildren.
- Containers with `network_mode` `host`, `container:...` or `service:...` get no network series: the counters in their network namespace belong to the host or to another container.
- Alerts (milestone 3): an engine evaluates threshold rules, expected containers, heartbeats and the host checks file every 30 s, keeps alert state in SQLite and pushes fire and resolve once each through ntfy. The ntfy topic lives in a read-only mounted file, never in config or the API.
- Host-only checks (VPN, SMART, backups, failed units and so on) need root on the host. A host script writes them to a JSON checks file that the dashboard mounts read-only, so the container stays non-root.
- The off-site watcher is a Cloudflare Worker with a single Durable Object, so one deployment watches one install. The ping token is a Worker secret, compared in constant time. It is free, always on and outside the home network. The dashboard pings it every 60 s, and its alarm reports "down" after 180 s without a ping, then "back up" on the next ping if the down notice reached any channel. Email through Cloudflare Email Routing is the primary channel. ntfy is optional (with an access token, since ntfy.sh rate-limits anonymous publishing from shared Worker addresses). Each channel is retried on its own, so a failing one never blocks or repeats the other.
- Custom cards (milestone 4): host scripts write card JSON files into a folder the dashboard mounts read-only, the same pattern as the checks file. Service probes that need host networking or systemd (loopback HTTP, `systemctl is-active`) and backup timestamps under root-only paths run in a root host script every minute, so the container keeps its bridge network and uid 10001. Cards are display only, alerts still come from the checks file.
- Container changes (milestone 4) are derived from consecutive `/containers/json` snapshots, because the proxy allows no `/events`. A container created and removed between two polls (10 s apart) leaves no event.
- Per-container metrics need cgroup v2 with the systemd cgroup driver (scope directories `system.slice/docker-<id>.scope`). A running container without that directory gets one warning per container id.

## Performance budget

| Metric | Target |
|---|---|
| Python memory (launcher + API) | under 100 MB |
| Next.js memory | under 200 MB |
| Container CPU | under 1% of one core |
| SQLite size after one year | under 1 GB |

Measured results are in [budget-m1.md](budget-m1.md), [budget-m2.md](budget-m2.md), [budget-m3.md](budget-m3.md), [budget-m4.md](budget-m4.md), [budget-m5.md](budget-m5.md) and [budget-m7.md](budget-m7.md).

## Customization

- `dashboard.yaml` sets the host name, paths, flush interval and enabled plugins.
- Python plugins add data sources.
- Exec plugins run any program that prints JSON.

## Security notes

- The container drops all capabilities and sets `no-new-privileges`.
- The published port binds to `127.0.0.1`. Set `auth` before exposing it.
- Host mounts are read-only.
- Login (milestone 6): one middleware in Python refuses every path that is not on a short open list, so a new route is private by default. It accepts a Cloudflare Access token (RS256 signature, issuer, audience, expiry, email list) or a password session. The password is stored as a scrypt hash in a mounted file, sessions as SHA-256 hashes in SQLite. Every request that changes something must come from the same origin.
- Next.js overwrites `x-forwarded-host` with the real `Host` before it proxies to Python, so a client cannot fake a guest host through that header.
- Actions (milestone 7): a second socket proxy, off by default, allows `POST /containers/<listed name>/(start|stop|restart)` and nothing else. The read proxy stays GET-only. Python checks the same list, needs a signed-in user and writes the action to a log before it runs.
- Exec plugins run inside the container with the rights of the dashboard, get a minimal environment and are killed as a process group on timeout.

## Roadmap

1. Skeleton and budget. Done.
2. Containers. Done.
3. Heartbeats, alerts and an off-site watcher (Cloudflare Worker that emails on outages). Done.
4. Service and backup cards. Done.
5. CI runner view: runners, recent results and insights from snapshots written by runrack's long-running service. No GitHub calls. Done.
6. Login, plugin guide, exec plugins and a published image. Done.
7. Actions for containers and CI runs, with a confirm step and a log. Done.

## Inspiration

- [Beszel](https://github.com/henrygd/beszel) for host and container metrics with history.
- [healthchecks.io](https://healthchecks.io) for heartbeat checks with period and grace.
- [Pitwall](https://github.com/nirtuttnauer/pitwall) (Apache-2.0) for the CI screens.
