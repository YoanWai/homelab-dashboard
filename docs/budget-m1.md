# Milestone 1 resource budget

Date: 2026-12-12. Host: a home server (Ubuntu, amd64 laptop, 16 cores, 15.6 GB RAM, Docker; container `homelab-dashboard-dashboard-1`, 512 MiB limit). Tool: `scripts/measure-budget.sh CONTAINER 10`, one sample every 10 s, 60 samples per run. 11 series are collected today.

## Target vs measured

| Metric | Target | Idle (no tab) | One Chrome tab open | Result |
|---|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 95.7 MB (36.3 + 59.4) | 95.9 MB (36.3 + 59.6) | Met, about 4 MB margin |
| Next.js memory (RSS) | under 200 MB | 83.2 MB | 96.2 MB | Met |
| Average CPU, whole container | under 1% of one core | 0.59% (peak 1.59%) | 0.68% (peak 1.90%) | Met |
| SQLite size after one year | under 1 GB | see below | see below | Estimated, not measured: about 14 MB |

Both Python processes count against the 100 MB target. The launcher (`python -m dashboard launch`, 36.3 MB in both runs) starts and supervises the API process (`serve`, 59.4 and 59.6 MB). The margin is thin. RSS sums can count shared pages (the interpreter and shared libraries) twice, so the true total is at or below the sum.

Other readings: container memory 104 MiB idle, 111 MiB with a tab (peak). Runs ended 16:10 (idle) and 16:22 (tab), Israel time. These runs predate the final fixes (host network namespace read, compose healthcheck). The healthcheck starts a short Python process every 30 s, which these runs did not measure.

## SQLite

Sizes in bytes:

| File | Idle start | Idle end | Tab start | Tab end |
|---|---|---|---|---|
| dashboard.db | not split (total 111,032) | not split (total 836,152) | 8,192 | 8,192 |
| dashboard.db-wal | | | 832,272 | 2,043,552 |
| dashboard.db-shm | | | 32,768 | 32,768 |

The idle run printed only the combined total. The split columns come from the second run after the script was changed to print each file. The idle run ended at a combined 836,152 bytes and the tab run started at 873,232 (8,192 + 832,272 + 32,768). The 37,080 bytes between them were written in the untimed gap between the two runs.

Measured write volume:

- Idle run: the combined files grew 725,120 bytes in 10 minutes, about 104 MB per day if the rate holds.
- Tab run (16:12 to 16:22): the WAL grew 1,211,280 bytes in 10 minutes, about 174 MB per day if the rate holds. Each 10 s flush appends whole 4 KB pages to the WAL.

This is write volume, not file size. A checkpoint copies pages back into the main file and the WAL is reused from the start.

### One-year size estimate

Not measured. Assumptions and the reading they rest on:

- No WAL size cap is configured. The store sets only `journal_mode=WAL`, and a live read on 2026-12-12 16:33 Israel time returned `journal_size_limit` -1 and `wal_autocheckpoint` 1000. The WAL file therefore stays at its largest size. Assumption: auto-checkpoints complete (no long-lived readers), so the WAL resets after about 1000 frames of 4,120 bytes, about 4.1 MB.
- Row density from the same live read: 528 rows (473 one-minute, 44 ten-minute, 11 one-hour, 11 series) in 8 pages of 4,096 bytes, about 62 bytes per row. Assumption: density stays near this at larger row counts.
- Rows at steady state under the retention design (1 min for 24 h, 10 min for 30 d, 1 h for 1 y): 1,440 + 4,320 + 8,760 = 14,520 rows per series, 159,720 rows for 11 series.
- Main file after one year: 159,720 rows x 62 bytes, about 9.9 MB. Adding a 4.1 MB WAL gives about 14 MB.
- Growth per day, 11 series at 62 bytes per row: about 1.1 MB on day one (17,688 rows: 1,440 + 144 + 24 per series), then about 115 KB per day until day 30 (1,848 rows, once the one-minute tier is pruned at its 24 h limit), then about 16 KB per day until day 365 (264 rows). After a year pruning holds the row count flat.
- Even 20 times more series (about 200 MB, the main file scales and the WAL does not) stays under 1 GB.

## Misses

None. No target is revised. The Python memory target is met with about 4 MB to spare.
