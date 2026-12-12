# Milestone 2 resource budget

Date: 2026-12-12. Host: a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker, 25 containers of which 18 running; dashboard container `homelab-dashboard-dashboard-1`, 512 MiB limit; proxy container `homelab-dashboard-socket-proxy-1`, 32 MiB limit). Tool: `scripts/measure-budget.sh CONTAINER 10`, one sample every 10 s, 60 samples per run. 86 series are stored (14 host, 72 container).

## Target vs measured

| Metric | Target | Idle (no tab) | One Chrome tab open | Result |
|---|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 97.4 MB (36.8 + 60.6) | 98.1 MB (36.8 + 61.3) | Met, under 3 MB margin |
| Next.js memory (RSS) | under 200 MB | 84.0 MB | 100.6 MB | Met |
| Average CPU, whole container | under 1% of one core | 0.95% (peak 13.38%) | 1.34% (peak 21.86%) | Idle met with 0.05 points to spare. With a tab open: missed |
| SQLite size after one year | under 1 GB | see below | see below | Estimated, not measured: about 82 MB |

Both Python processes count against the 100 MB target (launcher 36.8 MB, API 60.6 and 61.3 MB). RSS sums can count shared pages twice, so the true total is at or below the sum.

Other readings: container memory peak 116.7 MiB idle and 117.4 MiB with a tab. Runs: idle 18:09 to 18:19, tab 18:29 to 18:39 (Israel time; the run end stamps printed by the script are 18:19 and 18:39).

### Proxy container

One `docker stats --no-stream` reading after the runs: 0.00% CPU, 21.4 MiB of its 32 MiB limit. This is a single reading, not a 10 minute average. The proxy has no network and only answers one list request every 10 s.

## Misses

- CPU with a tab open: 1.34% average against the 1% target, a miss of 0.34 points. The idle run is under target (0.95%) but close.
- The milestone 1 numbers were 0.59% idle and 0.68% with a tab. Milestone 2 collects 25 containers (a list call plus cgroup reads for 18 running ones every 10 s) and the page streams 86 series, so some increase is expected. The split of the increase between collection, the stream to the tab and the Next.js server was not profiled.
- Not revised: the target stays at 1%. Reducing the cost is follow-up work.

### The CPU peaks (13.38% idle, 21.86% tab)

Partly tied to the compose healthcheck. A single healthcheck run (a fresh Python process every 30 s) was measured on 2026-12-12 through the cgroup counter: 215,116 microseconds of CPU, including the `docker exec` overhead. `docker stats --no-stream` computes CPU over about a second, so a 0.215 s burst inside one reading is about 21% of a core, the same size as the peaks. Also measured: 60 s of total container CPU was 941,195 microseconds (1.57% of one core, tab open), so two healthchecks in that minute (about 0.43 s, if two ran) would be roughly half of it. I did not capture which sample held each peak, so the link to the healthcheck is consistent with the numbers but not proven for every peak.

## SQLite

Sizes in bytes:

| File | Idle start | Idle end | Tab start | Tab end |
|---|---|---|---|---|
| dashboard.db | 110,592 | 221,184 | 221,184 | 368,640 |
| dashboard.db-wal | 2,649,192 | 4,214,792 | 4,214,792 | 4,288,952 |
| dashboard.db-shm | 32,768 | 32,768 | 32,768 | 32,768 |

The WAL is reused after checkpoints, so file growth is not write volume. The main file grew 258,048 bytes over both runs (20 minutes) while retention tiers were still filling.

### One-year size estimate

Not measured. Assumptions and the reading they rest on:

- Row density from milestone 1: about 62 bytes per row (measured then, with 11 series; not re-measured here).
- Rows per series at steady state under the retention design (1 min for 24 h, 10 min for 30 d, 1 h for 1 y): 1,440 + 4,320 + 8,760 = 14,520.
- Series count read live: 86 (`select count(distinct series) from points`). Row counts at that time: 7,106 one-minute, 700 ten-minute, 160 one-hour.
- Main file after one year: 86 x 14,520 x 62 bytes, about 77 MB. Adding a WAL near 4.3 MB (as observed) gives about 82 MB.
- Series count follows the number of containers (4 series each), and container names that come and go leave series behind until they are pruned. Even 10 times more series stays under 1 GB.
