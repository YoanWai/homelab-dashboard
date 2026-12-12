# Milestone 2 resource budget

Date: 2026-12-12. Host: a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker, 25 containers of which 18 running; dashboard container `homelab-dashboard-dashboard-1`, 512 MiB limit; proxy container `homelab-dashboard-socket-proxy-1`, 32 MiB limit). Tool: `scripts/measure-budget.sh CONTAINER 10`, one sample every 10 s, 60 samples per run. 86 series are stored (14 host, 72 container).

## Latest numbers

From the run after the stricter proxy and lean launcher (idle, 5 minutes, details in the last section):

| Metric | Target | Measured |
|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 74.5 MB (13.0 + 61.5) |
| Next.js memory (RSS) | under 200 MB | 83.2 MB |
| Average CPU, whole container | under 1% of one core | 0.80% (peak 4.96%) |
| SQLite size after one year | under 1 GB | Estimated, not measured: about 82 MB, possibly 1.5 to 2 times that (see below) |

## History: first runs

| Metric | Target | Idle (no tab) | One Chrome tab open | Result |
|---|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 97.4 MB (36.8 + 60.6) | 99.7 MB (36.7 + 63.0) | Met, with 0.3 MB margin with a tab |
| Next.js memory (RSS) | under 200 MB | 84.0 MB | 98.9 MB | Met |
| Average CPU, whole container | under 1% of one core | 0.95% (peak 13.38%), run before the healthcheck fix | 0.77% (peak 7.22%), after the healthcheck fix | Met |
| SQLite size after one year | under 1 GB | see below | see below | Estimated, not measured: about 82 MB |

Both Python processes count against the 100 MB target (launcher 36.8 MB, API 60.6 and 61.3 MB). RSS sums can count shared pages twice, so the true total is at or below the sum.

Other readings: container memory peak 116.7 MiB idle and 124.6 MiB with a tab. Runs (local time): idle 18:09 to 18:19 (Python healthcheck), first tab run 18:29 to 18:39 (Python healthcheck), final tab run 19:10 to 19:20 (bash healthcheck). The idle run was not repeated after the healthcheck change, so its 0.95% includes the old healthcheck.

The final tab run's Python total is 99.7 MB, 0.3 MB under the target, within the run to run spread seen so far (97.4 to 99.7 MB). The memory margin is effectively gone.

## History: first tab run missed, then fixed

First with-tab run (18:29 to 18:39, Python healthcheck): CPU average 1.34% (peak 21.86%), Python 98.1 MB, Next.js 100.6 MB, container memory peak 117.4 MiB. That missed the 1% CPU target.

Cause, measured on 2026-12-12 through the cgroup counter: the compose healthcheck started a fresh Python process every 30 s and one run cost 215,116 microseconds of CPU (including the `docker exec` overhead), about 0.7% of one core on average. A 0.215 s burst inside one `docker stats` reading (about a second) is about 21% of a core, the size of the peaks seen (13.38% idle, 21.86% tab). I did not capture which sample held each peak, so the link to each peak is consistent but not proven.

Fix (`fix: cheap bash healthcheck`): the healthcheck now uses bash's `/dev/tcp` and `grep` to request `/api/health` and check for `"status":"ok"`. The container reports healthy. Three manual runs of the same command through `docker exec` cost 43,507, 53,674 and 42,632 microseconds of cgroup CPU, about 0.045 s each (a fifth of the Python check), and a closed port returns exit code 1. Result: with-tab CPU average 0.77% (peak 7.22%) in the final run.

Proxy container: one `docker stats --no-stream` reading after the first runs, 0.00% CPU and 21.4 MiB of its 32 MiB limit (a single reading, not an average). It has no network and answers one list request every 10 s.

Not done: the idle run was not repeated with the bash healthcheck, and the split of the remaining CPU between collection, the stream and Next.js was not profiled.

## SQLite

Sizes in bytes:

| File | Idle start | Idle end | First tab start | First tab end | Final tab start | Final tab end |
|---|---|---|---|---|---|---|
| dashboard.db | 110,592 | 221,184 | 221,184 | 368,640 | 569,344 | 667,648 |
| dashboard.db-wal | 2,649,192 | 4,214,792 | 4,214,792 | 4,288,952 | 1,528,552 | 4,457,872 |
| dashboard.db-shm | 32,768 | 32,768 | 32,768 | 32,768 | 32,768 | 32,768 |

The WAL is reused after checkpoints, so file growth is not write volume. The main file grew 258,048 bytes over both runs (20 minutes) while retention tiers were still filling.

### One-year size estimate

Not measured. Assumptions and the reading they rest on:

- Row density from milestone 1: about 62 bytes per row (measured then, with 11 series; not re-measured here).
- Rows per series at steady state under the retention design (1 min for 24 h, 10 min for 30 d, 1 h for 1 y): 1,440 + 4,320 + 8,760 = 14,520.
- Series count read live: 86 (`select count(distinct series) from points`). Row counts at that time: 7,106 one-minute, 700 ten-minute, 160 one-hour.
- Main file after one year: 86 x 14,520 x 62 bytes, about 77 MB. Adding a WAL near 4.3 MB (as observed) gives about 82 MB.
- The 62 bytes per row came from short host series names. Container series names (`container:<name>:net.rx_bytes_per_s`) are longer and repeat in every row and index entry, so the real figure is likely 1.5 to 2 times higher, about 120 to 160 MB. That range is not measured.
- Series count follows the number of containers (4 series each), and container names that come and go leave series behind until they are pruned. Even 10 times more series stays under 1 GB.

## After stricter proxy and lean launcher

Date: 2026-12-12, idle run (no browser tab), 19:32 to 19:37 local time, `scripts/measure-budget.sh homelab-dashboard-dashboard-1 5` (30 samples, one every 10 s). Changes since the runs above: the proxy is now `wollomatic/socket-proxy` with a one-path allowlist, and the `launch` path imports only the standard library (`os`, `signal`, `sys`, `threading`, `time`), reads `python_port` with a plain line parse and starts children with `os.posix_spawnp` instead of `subprocess`. Measured launcher RSS per step: lazy imports of settings, uvicorn and argparse 18.0 MB, then no `logging` 15.8 MB, then no `subprocess` 13.3 MB.

| Metric | Target | Measured |
|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 74.5 MB (13.0 + 61.5), was 97.4 to 99.7 MB |
| Launcher alone | under 15 MB | 13.0 MB, was 36.7 MB (37.5 MB via `docker top` before the change) |
| Next.js memory (RSS) | under 200 MB | 83.2 MB |
| Average CPU, whole container | under 1% of one core | 0.80% (peak 4.96%) |

Container memory peak 91.7 MiB. SQLite after the run: db 757,760 bytes, wal 4,445,512, shm 32,768.

Limits of this run: 5 minutes instead of 10, idle only (no tab run repeated), single run.
