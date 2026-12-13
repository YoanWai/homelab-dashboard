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

The CPU target is missed in both runs, by 0.06 to 0.11 points. Milestone 2's last idle run measured 0.80%. Milestone 3 adds work every 30 s (alert evaluation, checks file read) and every 60 s (watcher ping over HTTPS), which fits the direction of the change. I did not profile which part costs the most, so the split between them is not measured. Each figure is the mean of 30 single `docker stats` readings, so one short burst inside a reading moves the mean.

Python memory rose from 74.5 MB (milestone 2) to 82.4 and 84.6 MB, within the target with about 15 MB margin.

## SQLite

Run 1: main file 6,672,384 to 6,692,864 bytes, WAL 3,765,712 to 4,445,512 bytes. Run 2: main file 6,692,864 to 6,725,632 bytes, WAL unchanged at 4,445,512 bytes. Alert rows are written only on fire and resolve, so they add little. The one year estimate from [budget-m2.md](budget-m2.md) still applies and was not re-measured.

## Proxy

One `docker stats --no-stream` reading after run 1: 0.00% CPU, 8.02 MiB of its 32 MiB limit (a single reading, not an average).
