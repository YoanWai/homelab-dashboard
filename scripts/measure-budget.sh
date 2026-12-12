#!/usr/bin/env bash
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 CONTAINER MINUTES" >&2
  exit 2
fi
container="$1"
minutes="$2"
interval=10

if ! docker inspect "$container" >/dev/null 2>&1; then
  echo "container not found: $container" >&2
  exit 1
fi

db_bytes() {
  docker exec "$container" sh -c 'for suffix in "" -wal -shm; do printf "%s=%s " "db$suffix" "$(stat -c %s "/data/dashboard.db$suffix")"; done'
}

samples=$((minutes * 60 / interval))
cpu_file=$(mktemp)
rss_file=$(mktemp)
trap 'rm -f "$cpu_file" "$rss_file"' EXIT

db_start=$(db_bytes)
for ((i = 0; i < samples; i++)); do
  docker stats --no-stream --format '{{.CPUPerc}}|{{.MemUsage}}' "$container" >>"$cpu_file"
  docker top "$container" -eo pid,rss,args | awk '
    /python -m dashboard launch/ && !/tini/ { print "launcher", $2 }
    /dashboard serve/                       { print "python_serve", $2 }
    /next-server|web\/server\.js/           { print "node", $2 }' >>"$rss_file"
  sleep "$interval"
done
db_end=$(db_bytes)

echo "container: $container, ${minutes} min, ${samples} samples, $(TZ=Asia/Jerusalem date '+%Y-%m-%d %H:%M')"
awk -F'|' '
  { sub(/%/, "", $1); sum += $1; if ($1 + 0 > peak) peak = $1 + 0; split($2, m, " "); mem = m[1]; sub(/MiB/, "", mem); if (mem + 0 > memPeak) memPeak = mem + 0; last = mem }
  END { printf "cpu avg %.2f%%, peak %.2f%% (of one core)\ncontainer mem peak %.1f MiB, final %.1f MiB\n", sum / NR, peak, memPeak, last }' "$cpu_file"
awk '
  { if ($2 > peak[$1]) peak[$1] = $2; final[$1] = $2 }
  END { for (name in peak) printf "rss %-13s peak %.1f MB, final %.1f MB\n", name, peak[name] / 1024, final[name] / 1024 }' "$rss_file" | sort
echo "sqlite bytes start: ${db_start}"
echo "sqlite bytes end:   ${db_end}"
