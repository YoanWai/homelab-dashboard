# Milestone 3 resource budget

Date: 2026-12-13. Host: the same home server as milestone 2 (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker; dashboard container `homelab-dashboard-dashboard-1`, 512 MiB limit; proxy container `homelab-dashboard-socket-proxy-1`, 32 MiB limit). Tool: `scripts/measure-budget.sh CONTAINER 5`, one sample every 10 s, 30 samples per run, no browser tab open.

Configuration during the runs: alerts live (not silent) with the default threshold rules, two expected containers, one heartbeat, the host checks file (25 checks, re-read every 30 s) and the off-site watcher ping every 60 s.

## Results

| Metric | Target | Run 1 (12:18 to 12:24) | Run 2 (12:24 to 12:30) | Result |
|---|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 82.4 MB (13.7 + 68.7) | 84.6 MB (13.7 + 70.9) | Met |
| Next.js memory (RSS) | under 200 MB | 78.6 MB | 78.8 MB | Met |
| Average CPU, whole container | under 1% of one core | 1.11% (peak 5.05%) | 1.06% (peak 6.38%) | Missed |
| Container memory peak | none | 99.6 MiB | 101.9 MiB | |

Times are Israel time. Run 1 started about 2 minutes after a container restart, run 2 right after run 1.

The CPU target is missed in both runs, by 0.06 to 0.11 points. Milestone 2's last idle run measured 0.80%. Milestone 3 adds work every 30 s (alert evaluation, checks file read) and every 60 s (watcher ping over HTTPS), which fits the direction of the change. The profile below splits the cost. Each figure is the mean of 30 single `docker stats` readings, so one short burst inside a reading moves the mean.

Python memory rose from 74.5 MB (milestone 2) to 82.4 and 84.6 MB, within the target with about 15 MB margin.

## Profile and re-measure (same day, 19:20 to 19:49)

Per-process CPU came from `/proc/<pid>/stat` deltas over 5 min, the container total from the cgroup's `cpu.stat` `usage_usec` delta (an exact integral, unlike the 30 point readings of `docker stats`). Per-task CPU came from a throwaway container running the API alone on a copy of the database, with each scheduler task wrapped in `time.thread_time()`, for 5 min of steady state (startup excluded).

| Part | Before | After |
|---|---|---|
| Container total, cgroup integral | 0.76% (2 min) | 0.81% (5 min) |
| API process (`dashboard serve`) | 0.30% to 0.45% | 0.60% |
| Launcher | 0.08% to 0.13% | 0.02% |
| Next.js | 0.01% | 0.01% |
| Processes that exited (the healthcheck `bash` every 30 s) | about 0.17% | about 0.17% |

Inside the API process (before, steady state 0.64%): the event loop thread 0.39%, the containers plugin 0.07% (7.4 ms per 10 s), the server plugin 0.06% (6.1 ms per 10 s), downsampling 0.05% (one run of 151 ms per 10 min), the watcher ping 0.03% (17 ms per call, mostly the TLS handshake), flush 0.02%. Alert evaluation, the checks file and heartbeats together stay under 0.005%. The event loop share is uvicorn's main loop, which wakes every 100 ms by design; it was already part of the milestone 1 and 2 figures.

What changed: the launcher checked its children 10 times a second and now checks once a second (0.08 to 0.13 points down to 0.02). The watcher ping and ntfy sends reuse one TLS context (17.0 to 15.7 ms per ping, small). The rest is framework idle cost and the healthcheck, both kept as designed.

Re-measure with `scripts/measure-budget.sh homelab-dashboard-dashboard-1 5`, idle, 19:38 to 19:49: CPU avg 0.55% (peak 1.91%), container memory peak 130.2 MiB, launcher 13.9 MB, API 74.0 MB, Next.js 80.7 MB (peaks). The CPU target is met (0.55% by `docker stats`, 0.81% by the cgroup integral). The earlier 1.06% and 1.11% runs started 2 minutes after a restart and rest on point readings, and the cgroup integral before the change (0.76%) shows the steady state was already under 1%.

## SQLite

Run 1: main file 6,672,384 to 6,692,864 bytes, WAL 3,765,712 to 4,445,512 bytes. Run 2: main file 6,692,864 to 6,725,632 bytes, WAL unchanged at 4,445,512 bytes. Alert rows are written only on fire and resolve, so they add little. The one year estimate from [budget-m2.md](budget-m2.md) still applies and was not re-measured.

## Proxy

One `docker stats --no-stream` reading after run 1: 0.00% CPU, 8.02 MiB of its 32 MiB limit (a single reading, not an average).
