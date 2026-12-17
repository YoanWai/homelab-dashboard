import math
from collections import defaultdict
from datetime import datetime, timedelta

MIN_RUNS_FOR_DURATION = 3
COSTLY_FAILURES = 10
MAX_FLAKY = 20
RESULT_FIELDS = ("repo", "workflow", "job", "branch", "pr", "actor", "title", "url", "runner", "finished_at")


def window_start(now: float, days: int) -> float:
    today = datetime.fromtimestamp(now).date()
    return datetime.combine(today - timedelta(days=days - 1), datetime.min.time()).timestamp()


def nearest_rank(sorted_values: list[float], percentile: int) -> float:
    return sorted_values[math.ceil(percentile / 100 * len(sorted_values)) - 1]


def _per_day(results: list[dict], now: float, days: int) -> list[dict]:
    today = datetime.fromtimestamp(now).date()
    counts = {today - timedelta(days=offset): {"jobs": 0, "passed": 0, "failed": 0} for offset in range(days)}
    for result in results:
        day = counts.get(datetime.fromtimestamp(result["finished_at"]).date())
        if day is None:
            continue
        day["jobs"] += 1
        day["passed"] += result["conclusion"] == "success"
        day["failed"] += result["conclusion"] == "failure"
    return [{"date": day.isoformat(), **counts[day]} for day in sorted(counts)]


def _durations(results: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for result in results:
        if result["conclusion"] in ("success", "failure"):
            groups[(result["repo"], result["workflow"], result["job"])].append(result["duration_seconds"])
    rows = [
        {
            "repo": repo,
            "workflow": workflow,
            "job": job,
            "median_seconds": nearest_rank(sorted(values), 50),
            "p90_seconds": nearest_rank(sorted(values), 90),
            "runs": len(values),
        }
        for (repo, workflow, job), values in groups.items()
        if len(values) >= MIN_RUNS_FOR_DURATION
    ]
    return sorted(rows, key=lambda row: (-row["p90_seconds"], row["repo"], row["workflow"], row["job"]))


def _costly_failures(results: list[dict]) -> list[dict]:
    failures = sorted(
        (result for result in results if result["conclusion"] == "failure"),
        key=lambda result: (-result["duration_seconds"], -result["finished_at"]),
    )
    return [{**{field: result[field] for field in RESULT_FIELDS}, "duration_seconds": result["duration_seconds"]} for result in failures[:COSTLY_FAILURES]]


def _flaky(results: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for result in results:
        if result["repo"] and result["sha"] and result["conclusion"] in ("success", "failure"):
            groups[(result["repo"], result["workflow"], result["sha"], result["job"])].append(result)
    flaky = []
    for (repo, workflow, sha, job), group in groups.items():
        failures = [result for result in group if result["conclusion"] == "failure"]
        successes = [result for result in group if result["conclusion"] == "success"]
        if not failures or not successes:
            continue
        first_failure = min(failures, key=lambda result: result["finished_at"])
        recovery = max(successes, key=lambda result: result["finished_at"])
        if recovery["finished_at"] <= first_failure["finished_at"]:
            continue
        flaky.append(
            {
                **{field: recovery[field] for field in RESULT_FIELDS if field != "finished_at"},
                "sha": sha,
                "failures": sum(failure["finished_at"] < recovery["finished_at"] for failure in failures),
                "first_failure_at": first_failure["finished_at"],
                "recovered_at": recovery["finished_at"],
            }
        )
    flaky.sort(key=lambda row: -row["recovered_at"])
    return flaky[:MAX_FLAKY]


def compute_insights(results: list[dict], now: float, days: int) -> dict:
    return {
        "days": _per_day(results, now, days),
        "durations": _durations(results),
        "costly_failures": _costly_failures(results),
        "flaky": _flaky(results),
    }
