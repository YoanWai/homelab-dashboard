# Milestone 5 resource budget

Date: 2026-12-15. Host: the same home server as milestone 4 (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker; dashboard container 512 MiB limit, proxy container 32 MiB limit, 5 idle self-hosted runners in Incus containers). Tool: `scripts/measure-budget.sh CONTAINER 5`, run on the server itself this time, one sample every 10 s, 30 samples, no browser tab open. The container CPU was also read as a cgroup integral (`cpu.stat` `usage_usec` delta) over the same window.

Configuration during the run: everything from milestone 4, plus the CI view (`ci_snapshot_file` re-read every 10 s, a fresh snapshot every 10 s while the host timer wrote them (the timer was retired afterwards, see below), insights only on request).

## Results

| Metric | Target | Run (12:03 to 12:09) | Result |
|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 72.4 MB (4.3 + 68.1) | Met |
| Next.js memory (RSS) | under 200 MB | 59.5 MB | Met |
| Average CPU, whole container, `docker stats` | under 1% of one core | 0.51% (peak 1.82%) | Met |
| Average CPU, whole container, cgroup integral | under 1% of one core | 0.76% (2.53 s over 332 s) | Met |
| Container memory peak | none | 105.5 MiB | |

Times are Israel time. The run started about 4 minutes after the container was recreated, so the RSS figures are early in the process life and run lower than milestone 4 (86.7 MB Python, 80.1 MB Next.js).

## SQLite

Main file 10,756,096 to 10,760,192 bytes, WAL 4,330,152 to 4,404,312 bytes. No CI job finished during the run, so the CI history table did not grow. It is capped at 20,000 rows and 90 days.

## Proxy

One `docker stats --no-stream` reading after the run: 0.00% CPU, 7.3 MiB of its 32 MiB limit.

## Snapshot writer on the host

The container run above was taken while a systemd timer wrote the snapshots (`runrack --json --no-api --timeout 8s` every 10 s). That version cost about 17% of one core with 5 runners (about 8.6% in the timer, about 8.4% more in the Incus daemon) and was retired. It also could not keep job history, so finished results were nearly always missing.

The replacement is runrack v0.4.0 as a long-running service: `runrack --json-file <dir>/runrack.json --every 10s --no-api`. CPU from cgroup `usage_usec` over 300 s, percent of one core, one window per variant:

| Window | Service | Incus daemon | Sum |
|---|---|---|---|
| Service stopped | 0 | 1.10 | 1.10 |
| Running, idle | 1.71 | 1.34 | 3.05 |
| Running, 2 jobs ran | 2.37 | 2.45 | 4.82 |

- runrack adds 1.95% when idle (1.71 + 0.24 over the stopped baseline). The 3.05% sum includes the daemon's own 1.10%.
- The job window also includes Incus replacing two runner containers, so not all of it is runrack.
- Peak service memory: 73.9 MB.
