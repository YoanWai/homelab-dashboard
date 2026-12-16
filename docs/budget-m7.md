# Milestone 7 resource budget

Date: 2026-12-16. Same home server as milestone 5. Tool: `scripts/measure-budget.sh CONTAINER 5`, 30 samples, no browser tab open. The container had been recreated about 6 minutes before the end of the run.

Configuration: everything from milestone 5, plus login with Cloudflare Access, container actions and the tunnel.

| Metric | Target | Run | Result |
|---|---|---|---|
| Python memory, launcher + API (RSS sum) | under 100 MB | 97.3 MB (14.0 + 83.3) | Met, close to the limit |
| Next.js memory (RSS) | under 200 MB | 82.6 MB | Met |
| Average CPU, whole container, `docker stats` | under 1% of one core | 0.73% (peak 5.09%) | Met |
| Container memory peak | none | 116.5 MiB | |

One reading of the two new containers after the run: tunnel 0.65% CPU and 33.1 MiB, actions proxy 0.00% CPU and 2.3 MiB.
