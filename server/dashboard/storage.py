import sqlite3
import threading
from pathlib import Path

from dashboard.points import Point

RESOLUTIONS = (60, 600, 3600)
KEEP = {60: 86400, 600: 2592000, 3600: 31536000}
ROLLUPS = ((60, 600), (600, 3600))
STALE_BUFFER_SECONDS = 120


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
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS points("
            "series TEXT, resolution INTEGER, ts INTEGER, value REAL, "
            "PRIMARY KEY(series, resolution, ts)) WITHOUT ROWID"
        )
        self._db.commit()

    def add(self, points: list[Point]) -> None:
        with self._lock:
            for point in points:
                minute = int(point.ts // 60 * 60)
                bucket = self._buffer.setdefault(point.series, {}).setdefault(minute, Bucket())
                bucket.total += point.value
                bucket.count += 1
                bucket.dirty = True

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
            (res for res in RESOLUTIONS[:2] if span <= KEEP[res]), RESOLUTIONS[2]
        )
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, value FROM points "
                "WHERE series = ? AND resolution = ? AND ts BETWEEN ? AND ? ORDER BY ts",
                (series, resolution, start, end),
            ).fetchall()
        return resolution, [(float(ts), float(value)) for ts, value in rows]
