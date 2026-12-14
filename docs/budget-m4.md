# Milestone 4 resource budget

Date: 2026-12-14. Host: the same home server as milestone 3 (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker; dashboard container `homelab-dashboard-dashboard-1`, 512 MiB limit; proxy container `homelab-dashboard-socket-proxy-1`, 32 MiB limit). Tool: `scripts/measure-budget.sh CONTAINER 5`, one sample every 10 s, 30 samples, no browser tab open. The container CPU was also read as a cgroup integral (`cpu.stat` `usage_usec` delta) over the same window.

Configuration during the run: everything from milestone 3 (alerts live, host checks file, one heartbeat, watcher ping every 60 s), plus 3 custom cards (17 items, re-read at most every 15 s), the container port label, a descriptions file of 15 lines and the container change timeline.

## Results

| Metric | Target | Run (10:13 to 10:24) | Result |
|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 86.7 MB (13.8 + 72.9) | Met |
| Next.js memory (RSS) | under 200 MB | 80.1 MB | Met |
| Average CPU, whole container, `docker stats` | under 1% of one core | 0.77% (peak 4.96%) | Met |
| Average CPU, whole container, cgroup integral | under 1% of one core | 0.77% (4.94 s over 643 s) | Met |
| Container memory peak | none | 137.4 MiB | |

Times are Israel time. The run started about 2 minutes after the container was recreated. The 30 samples took 643 s instead of 300 s (samples about 21 s apart): the script ran on a workstation whose Docker CLI reaches the server over SSH, and each sample's `docker stats` and `docker top` calls added about 11 s to the 10 s sleep.

Python memory is 86.7 MB, inside the milestone 3 range (82.4 to 87.9 MB), with about 13 MB margin. CPU stays in the range of the milestone 3 re-measure (0.55% by `docker stats`, 0.81% by the cgroup integral).

## SQLite

Main file 9,355,264 to 9,371,648 bytes, WAL 1,854,032 to 4,560,872 bytes over the run. Container change events are capped at 2,000 rows and 7 days, so they add little. The one year estimate from [budget-m2.md](budget-m2.md) still applies and was not re-measured.

## Proxy

One `docker stats --no-stream` reading after the run: 0.00% CPU, 8.7 MiB of its 32 MiB limit (a single reading, not an average).

## Card writer on the host

The host script that writes the cards runs outside the container, once a minute. One run used 126 ms of CPU and peaked at 23 MB (systemd `CPUUsageNSec`, `MemoryPeak`), about 0.2% of one core on average. It is not part of the container budget.
