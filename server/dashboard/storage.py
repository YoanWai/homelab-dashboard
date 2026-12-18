import sqlite3
import threading
from pathlib import Path

from dashboard.alerts.rules import AlertState
from dashboard.points import Point

RESOLUTIONS = (60, 600, 3600)
KEEP = {60: 86400, 600: 2592000, 3600: 31536000}
QUERY_MAX_SPAN = {60: 86400, 600: 7 * 86400}
ROLLUPS = ((60, 600), (600, 3600))
STALE_BUFFER_SECONDS = 120
LATEST_MAX_AGE_SECONDS = 120
ALERT_KEEP_SECONDS = 90 * 86400
ALERT_PRUNE_INTERVAL_SECONDS = 86400
CONTAINER_EVENT_KEEP_SECONDS = 7 * 86400
CONTAINER_EVENT_MAX_ROWS = 2000
CONTAINER_EVENT_PRUNE_INTERVAL_SECONDS = 3600
CI_PRUNE_INTERVAL_SECONDS = 3600
CI_MAX_ROWS = 20000
ACTION_MAX_ROWS = 1000
CI_COLUMNS = (
    "job_id", "runner_key", "run_id", "attempt", "job", "finished_at", "runner_id", "runner", "scope", "conclusion",
    "duration_seconds", "repo", "workflow", "branch", "pr", "sha", "title", "url", "actor",
)
ALERT_COLUMNS = "id, key, severity, message, since, resolved_at, sent_fire, sent_resolve, fired_silent"


class Bucket:
    __slots__ = ("total", "count", "dirty")

    def __init__(self) -> None:
        self.total = 0.0
        self.count = 0
        self.dirty = False


class Store:
    def __init__(self, db_path: Path) -> None:
        self._lock = threading.Lock()
        self._buffer: dict[str, dict[int, Bucket]] = {}
        self._latest: dict[str, tuple[float, float]] = {}
        self._alerts_pruned_at = float("-inf")
        self._container_events_pruned_at = float("-inf")
        self._ci_pruned_at = float("-inf")
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS points("
            "series TEXT, resolution INTEGER, ts INTEGER, value REAL, "
            "PRIMARY KEY(series, resolution, ts)) WITHOUT ROWID"
        )
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS alerts("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, severity TEXT NOT NULL, "
            "message TEXT NOT NULL, since REAL NOT NULL, resolved_at REAL, "
            "sent_fire INTEGER NOT NULL DEFAULT 0, sent_resolve INTEGER NOT NULL DEFAULT 0, "
            "fired_silent INTEGER NOT NULL DEFAULT 0)"
        )
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS heartbeats(name TEXT PRIMARY KEY, token TEXT NOT NULL UNIQUE)"
        )
        self._db.execute("CREATE TABLE IF NOT EXISTS pings(name TEXT NOT NULL, ts REAL NOT NULL)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS container_events("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, container_id TEXT NOT NULL, "
            "name TEXT NOT NULL, event TEXT NOT NULL, exit_code INTEGER)"
        )
        if "runner_key" not in {row[1] for row in self._db.execute("PRAGMA table_info(ci_results)")}:
            self._db.execute("DROP TABLE IF EXISTS ci_results")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS ci_results("
            "job_id TEXT NOT NULL, runner_key TEXT NOT NULL, runner_id TEXT NOT NULL, run_id INTEGER NOT NULL, attempt INTEGER NOT NULL, "
            "job TEXT NOT NULL, finished_at REAL NOT NULL, runner TEXT NOT NULL, scope TEXT NOT NULL, "
            "conclusion TEXT NOT NULL, duration_seconds REAL NOT NULL, repo TEXT NOT NULL, workflow TEXT NOT NULL, "
            "branch TEXT NOT NULL, pr INTEGER NOT NULL, sha TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, "
            "actor TEXT NOT NULL DEFAULT '', "
            "PRIMARY KEY(job_id, runner_key, run_id, attempt, job, finished_at))"
        )
        self._db.execute("CREATE TABLE IF NOT EXISTS sessions(key TEXT PRIMARY KEY, expires_at REAL NOT NULL)")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS actions("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, user TEXT NOT NULL, "
            "action TEXT NOT NULL, target TEXT NOT NULL, result TEXT NOT NULL)"
        )
        if "actor" not in {row[1] for row in self._db.execute("PRAGMA table_info(ci_results)")}:
            self._db.execute("ALTER TABLE ci_results ADD COLUMN actor TEXT NOT NULL DEFAULT ''")
        self._db.execute("CREATE INDEX IF NOT EXISTS ci_results_finished_at ON ci_results(finished_at)")
        self._db.execute("CREATE INDEX IF NOT EXISTS container_events_ts ON container_events(ts)")
        self._db.execute("CREATE INDEX IF NOT EXISTS pings_name_ts ON pings(name, ts)")
        self._db.execute("CREATE INDEX IF NOT EXISTS alerts_resolved_at ON alerts(resolved_at)")
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(alerts)")}
        if "fired_silent" not in columns:
            self._db.execute("ALTER TABLE alerts ADD COLUMN fired_silent INTEGER NOT NULL DEFAULT 0")
        self._db.commit()

    def add(self, points: list[Point]) -> None:
        with self._lock:
            for point in points:
                minute = int(point.ts // 60 * 60)
                bucket = self._buffer.setdefault(point.series, {}).setdefault(minute, Bucket())
                bucket.total += point.value
                bucket.count += 1
                bucket.dirty = True
                self._latest[point.series] = (point.ts, point.value)

    def latest(self, series: list[str], now: float) -> dict[str, float]:
        with self._lock:
            newest = {name: self._latest[name] for name in series if name in self._latest}
        return {name: value for name, (ts, value) in newest.items() if now - ts <= LATEST_MAX_AGE_SECONDS}

    def alerts_active(self) -> list[AlertState]:
        return self._alert_rows("resolved_at IS NULL")

    def alerts_pending(self) -> list[AlertState]:
        return self._alert_rows("sent_fire = 0 OR (resolved_at IS NOT NULL AND sent_resolve = 0)")

    def alerts_recent(self, limit: int) -> list[AlertState]:
        return self._alert_rows("resolved_at IS NOT NULL", f"ORDER BY resolved_at DESC, id DESC LIMIT {int(limit)}")

    def alert_insert(self, state: AlertState) -> None:
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO alerts(key, severity, message, since, resolved_at, sent_fire, sent_resolve, fired_silent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (state.key, state.severity, state.message, state.since, state.resolved_at,
                 state.sent_fire, state.sent_resolve, state.fired_silent),
            )
            state.id = cursor.lastrowid

    def alert_update(self, state: AlertState) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE alerts SET resolved_at = ?, sent_fire = ?, sent_resolve = ?, fired_silent = ? WHERE id = ?",
                (state.resolved_at, state.sent_fire, state.sent_resolve, state.fired_silent, state.id),
            )

    def alerts_prune(self, now: float) -> None:
        if now - self._alerts_pruned_at < ALERT_PRUNE_INTERVAL_SECONDS:
            return
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM alerts WHERE resolved_at < ? AND sent_resolve = 1", (now - ALERT_KEEP_SECONDS,)
            )
        self._alerts_pruned_at = now

    def container_events_add(self, events: list[dict], now: float) -> None:
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO container_events(ts, container_id, name, event, exit_code) "
                "VALUES (:ts, :container_id, :name, :event, :exit_code)",
                events,
            )
        self.container_events_prune(now)

    def container_events_prune(self, now: float) -> None:
        if now - self._container_events_pruned_at < CONTAINER_EVENT_PRUNE_INTERVAL_SECONDS:
            return
        with self._lock, self._db:
            self._db.execute("DELETE FROM container_events WHERE ts < ?", (now - CONTAINER_EVENT_KEEP_SECONDS,))
            self._db.execute(
                "DELETE FROM container_events WHERE id <= "
                "(SELECT id FROM container_events ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (CONTAINER_EVENT_MAX_ROWS,),
            )
        self._container_events_pruned_at = now

    def container_events_since(self, since: float, limit: int) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, container_id, name, event, exit_code FROM container_events "
                "WHERE ts >= ? ORDER BY ts DESC, id DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        return [
            {"ts": ts, "container_id": container_id, "name": name, "event": event, "exit_code": exit_code}
            for ts, container_id, name, event, exit_code in rows
        ]

    def ci_results_add(self, results: list[dict], now: float, keep_seconds: float) -> None:
        fresh = [
            {**result, "runner_key": "" if result["job_id"] else result["runner"]}
            for result in results
            if result["finished_at"] >= now - keep_seconds
        ]
        if fresh:
            with self._lock, self._db:
                self._db.executemany(
                    "DELETE FROM ci_results WHERE conclusion = 'unknown' AND job_id = :job_id AND runner_key = :runner_key "
                    "AND (job_id != '' OR (run_id = :run_id AND attempt = :attempt AND job = :job))",
                    [result for result in fresh if result["conclusion"] != "unknown"],
                )
                self._db.executemany(
                    f"INSERT INTO ci_results({', '.join(CI_COLUMNS)}) "
                    f"VALUES ({', '.join(':' + column for column in CI_COLUMNS)}) "
                    # Rows from before the actor column get their actor while the result is still in the snapshot.
                    "ON CONFLICT DO UPDATE SET actor = excluded.actor WHERE actor = ''",
                    fresh,
                )
        self.ci_results_prune(now, keep_seconds)

    def ci_results_prune(self, now: float, keep_seconds: float) -> None:
        if now - self._ci_pruned_at < CI_PRUNE_INTERVAL_SECONDS:
            return
        with self._lock, self._db:
            self._db.execute("DELETE FROM ci_results WHERE finished_at < ?", (now - keep_seconds,))
            self._db.execute(
                "DELETE FROM ci_results WHERE rowid NOT IN "
                "(SELECT rowid FROM ci_results ORDER BY finished_at DESC, rowid DESC LIMIT ?)",
                (CI_MAX_ROWS,),
            )
        self._ci_pruned_at = now

    def ci_results_since(self, since: float, limit: int | None = None) -> list[dict]:
        query = f"SELECT {', '.join(CI_COLUMNS)} FROM ci_results WHERE finished_at >= ? ORDER BY finished_at DESC, rowid DESC"
        with self._lock:
            rows = self._db.execute(query + (" LIMIT ?" if limit else ""), (since, limit) if limit else (since,)).fetchall()
        return [{column: value for column, value in zip(CI_COLUMNS, row) if column != "runner_key"} for row in rows]

    def action_add(self, ts: float, user: str, action: str, target: str) -> int:
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO actions(ts, user, action, target, result) VALUES (?, ?, ?, ?, 'started')", (ts, user, action, target)
            )
            self._db.execute("DELETE FROM actions WHERE id <= ?", (cursor.lastrowid - ACTION_MAX_ROWS,))
            return cursor.lastrowid

    def action_finish(self, entry: int, result: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE actions SET result = ? WHERE id = ?", (result, entry))

    def actions_recent(self, limit: int) -> list[dict]:
        columns = ("id", "ts", "user", "action", "target", "result")
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(columns)} FROM actions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(zip(columns, row)) for row in rows]

    def ci_run_known(self, repo: str, run_id: int) -> bool:
        with self._lock:
            row = self._db.execute("SELECT 1 FROM ci_results WHERE repo = ? AND run_id = ? LIMIT 1", (repo, run_id)).fetchone()
        return row is not None

    def session_add(self, key: str, expires_at: float, now: float) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            self._db.execute("INSERT INTO sessions(key, expires_at) VALUES (?, ?)", (key, expires_at))

    def session_valid(self, key: str, now: float) -> bool:
        with self._lock:
            row = self._db.execute("SELECT 1 FROM sessions WHERE key = ? AND expires_at > ?", (key, now)).fetchone()
        return row is not None

    def session_remove(self, key: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM sessions WHERE key = ?", (key,))

    def heartbeat_token(self, name: str, new_token: str) -> str:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO heartbeats(name, token) VALUES (?, ?)", (name, new_token))
            return self._db.execute("SELECT token FROM heartbeats WHERE name = ?", (name,)).fetchone()[0]

    def heartbeat_name_for_token(self, token: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT name FROM heartbeats WHERE token = ?", (token,)).fetchone()
        return row[0] if row else None

    def ping_insert(self, name: str, ts: float) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO pings(name, ts) VALUES (?, ?)", (name, ts))

    def pings_recent(self, name: str, limit: int) -> list[float]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ts FROM pings WHERE name = ? ORDER BY ts DESC LIMIT ?", (name, limit)
            ).fetchall()
        return [ts for (ts,) in reversed(rows)]

    def pings_prune(self, before: float, names: list[str]) -> None:
        for name in names:
            with self._lock, self._db:
                self._db.execute("DELETE FROM pings WHERE name = ? AND ts < ?", (name, before))
        with self._lock, self._db:
            marks = ", ".join("?" * len(names))
            self._db.execute(f"DELETE FROM pings WHERE name NOT IN ({marks})", names)

    def _alert_rows(self, condition: str, tail: str = "ORDER BY id") -> list[AlertState]:
        with self._lock:
            rows = self._db.execute(f"SELECT {ALERT_COLUMNS} FROM alerts WHERE {condition} {tail}").fetchall()
        return [
            AlertState(key, severity, message, since, resolved_at, bool(sent_fire), bool(sent_resolve), bool(fired_silent), id)
            for id, key, severity, message, since, resolved_at, sent_fire, sent_resolve, fired_silent in rows
        ]

    def flush(self) -> int:
        with self._lock:
            rows = [
                (series, 60, minute, bucket.total / bucket.count)
                for series, buckets in self._buffer.items()
                for minute, bucket in buckets.items()
                if bucket.dirty
            ]
            if rows:
                with self._db:
                    self._db.executemany(
                        "INSERT OR REPLACE INTO points VALUES (?, ?, ?, ?)", rows
                    )
            latest_minute = max((max(buckets) for buckets in self._buffer.values()), default=0)
            for series, buckets in list(self._buffer.items()):
                newest = max(buckets)
                if latest_minute - newest > STALE_BUFFER_SECONDS:
                    del self._buffer[series]
                    continue
                for minute in [minute for minute in buckets if minute != newest]:
                    del buckets[minute]
                buckets[newest].dirty = False
            return len(rows)

    def buffered(self, series: str, start: float, end: float) -> list[tuple[float, float]]:
        with self._lock:
            buckets = self._buffer.get(series, {})
            return [
                (float(minute), bucket.total / bucket.count)
                for minute, bucket in sorted(buckets.items())
                if start <= minute <= end
            ]

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def downsample(self, now: float) -> None:
        with self._lock, self._db:
            for source, target in ROLLUPS:
                self._db.execute(
                    "INSERT OR IGNORE INTO points "
                    "SELECT series, ?1, ts / ?1 * ?1, AVG(value) FROM points "
                    "WHERE resolution = ?2 AND ts / ?1 * ?1 + ?1 <= ?3 "
                    "GROUP BY series, ts / ?1 * ?1",
                    (target, source, now),
                )
            for resolution in RESOLUTIONS:
                self._db.execute(
                    "DELETE FROM points WHERE resolution = ? AND ts < ?",
                    (resolution, now - KEEP[resolution]),
                )

    def query(
        self, series: str, start: float, end: float
    ) -> tuple[int, list[tuple[float, float]]]:
        span = end - start
        resolution = next(
            (res for res, longest in QUERY_MAX_SPAN.items() if span <= longest), RESOLUTIONS[2]
        )
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, value FROM points "
                "WHERE series = ? AND resolution = ? AND ts BETWEEN ? AND ? ORDER BY ts",
                (series, resolution, start, end),
            ).fetchall()
        return resolution, [(float(ts), float(value)) for ts, value in rows]
