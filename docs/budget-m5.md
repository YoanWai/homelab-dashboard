# Milestone 5 resource budget

Date: 2026-12-15. Host: the same home server as milestone 4 (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker; dashboard container 512 MiB limit, proxy container 32 MiB limit, 5 idle self-hosted runners in Incus containers). Tool: `scripts/measure-budget.sh CONTAINER 5`, run on the server itself this time, one sample every 10 s, 30 samples, no browser tab open. The container CPU was also read as a cgroup integral (`cpu.stat` `usage_usec` delta) over the same window.

Configuration during the run: everything from milestone 4, plus the CI view (`ci_snapshot_file` re-read every 10 s, a fresh snapshot every 10 s from the host timer, insights only on request).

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

The host timer runs `runrack --json --no-api --timeout 8s` every 10 s, outside the container. Six runs in a row, by systemd accounting (`CPUUsageNSec`, `MemoryPeak`): 0.83 to 0.88 s of CPU and about 42 MB peak each, 0.51 to 0.55 s wall time. That is about 8.6% of one core on average.

runrack reads each runner through the Incus daemon, so `incusd` works too: 5.84 s of CPU per minute with the timer, 0.81 s with it stopped, about 8.4% of one core more. Together the writer costs about 17% of one core with 5 runners. It is not part of the container budget.
