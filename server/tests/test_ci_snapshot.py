import asyncio
import copy
import json
import sqlite3
import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard.app import create_app
from dashboard.live import Hub
from dashboard.plugins.ci_insights import compute_insights, nearest_rank
from dashboard.plugins.ci_snapshot import CiSnapshotPlugin, github_url
from dashboard.scheduler import run_scheduler
from dashboard.storage import CI_MAX_ROWS, Store

FIXTURES = Path(__file__).parent / "fixtures" / "ci"
TAKEN_AT = datetime.fromisoformat("2026-11-23T17:42:07Z").timestamp()
KEEP = 90 * 86400
ACME_1 = "github/incus:runner-acme-1/ci-runner-acme-1"
GLOBEX_3 = "github/incus:runner-globex-3/ci-runner-globex-3"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def snapshot_path(tmp_path):
    return tmp_path / "ci.json"


def publish(path, document):
    temporary = path.with_name("ci.tmp")
    temporary.write_text(document if isinstance(document, str) else json.dumps(document))
    os.replace(temporary, path)


def runner_by_id(status, runner_id):
    return next(runner for runner in status["runners"] if runner["id"] == runner_id)


def test_busy_snapshot_gives_job_steps_progress_and_elapsed(snapshot_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    status = CiSnapshotPlugin(snapshot_path).status(TAKEN_AT + 5)
    assert (status["configured"], status["stale"], status["error"], status["taken_at"]) == (True, False, None, TAKEN_AT)
    api_job = runner_by_id(status, ACME_1)["job"]
    assert api_job["repo"] == "acme/widgets" and api_job["workflow"] == "CI" and api_job["job"] == "check"
    assert api_job["pr"] == 14 and api_job["attempt"] == 1 and api_job["run_id"] == 45229190085
    assert api_job["url"] == "https://github.com/acme/widgets/actions/runs/45229190085"
    assert (api_job["steps_done"], api_job["steps_total"]) == (4, 5)
    assert api_job["elapsed_seconds"] == 151
    assert api_job["expected_seconds"] == 190
    assert api_job["current_step"] == api_job["steps"][3]["name"]
    assert [step["status"] for step in api_job["steps"]] == ["completed"] * 3 + ["in_progress", "pending"]


def test_diag_job_progress_comes_from_step_count_without_expected(snapshot_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    job = runner_by_id(CiSnapshotPlugin(snapshot_path).status(TAKEN_AT), GLOBEX_3)["job"]
    assert (job["steps_done"], job["steps_total"]) == (0, 6)
    assert job["expected_seconds"] is None
    assert job["current_step"] == "Set up job"
    assert job["elapsed_seconds"] == 12


def test_idle_snapshot_has_no_jobs(snapshot_path):
    shutil.copy(FIXTURES / "idle.json", snapshot_path)
    status = CiSnapshotPlugin(snapshot_path).status(TAKEN_AT)
    assert {runner["status"] for runner in status["runners"]} == {"idle"}
    assert all(runner["job"] is None for runner in status["runners"])


def test_snapshot_is_stale_after_60_seconds(snapshot_path):
    shutil.copy(FIXTURES / "idle.json", snapshot_path)
    plugin = CiSnapshotPlugin(snapshot_path)
    assert plugin.status(TAKEN_AT + 60)["stale"] is False
    assert plugin.status(TAKEN_AT + 61)["stale"] is True


def test_missing_file_is_an_error_without_data(snapshot_path):
    status = CiSnapshotPlugin(snapshot_path).status(TAKEN_AT)
    assert (status["stale"], status["error"], status["taken_at"], status["runners"]) == (True, "FileNotFoundError", None, [])


@pytest.mark.parametrize(
    "content, error",
    [
        ('{"schema": "runrack.snapshot/v1", "runners": [{"id": "x", "sta', "JSONDecodeError"),
        ("[]", "InvalidDocument"),
        ('{"schema": "runrack.snapshot/v2", "runners": [], "recent": [], "takenAt": "2026-11-23T17:42:07Z"}', "UnsupportedSchema"),
        ('{"runners": [], "recent": [], "takenAt": "2026-11-23T17:42:07Z"}', "UnsupportedSchema"),
        ('{"schema": "runrack.snapshot/v1", "runners": [], "recent": [], "takenAt": "yesterday"}', "InvalidDocument"),
        ('{"schema": "runrack.snapshot/v1", "runners": {}, "recent": [], "takenAt": "2026-11-23T17:42:07Z"}', "InvalidDocument"),
        ('{"schema": "runrack.snapshot/v1", "runners": [], "recent": [], "takenAt": "2099-01-01T00:00:00Z"}', "InvalidDocument"),
    ],
)
def test_bad_snapshot_keeps_the_last_good_view_marked_stale(snapshot_path, content, error):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    plugin = CiSnapshotPlugin(snapshot_path)
    good = plugin.status(TAKEN_AT)
    publish(snapshot_path, content)
    status = plugin.status(TAKEN_AT + 10)
    assert status["error"] == error and status["stale"] is True
    assert status["runners"] == good["runners"] and status["taken_at"] == TAKEN_AT
    shutil.copy(FIXTURES / "idle.json", snapshot_path)
    recovered = plugin.status(TAKEN_AT + 20)
    assert recovered["error"] is None and recovered["stale"] is False


def test_oversized_file_and_non_regular_file_are_errors(snapshot_path, tmp_path):
    snapshot_path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
    assert CiSnapshotPlugin(snapshot_path).status(TAKEN_AT)["error"] == "FileTooLarge"
    fifo = tmp_path / "fifo.json"
    os.mkfifo(fifo)
    assert CiSnapshotPlugin(fifo).status(TAKEN_AT)["error"] == "NotRegularFile"


def test_reads_are_throttled_to_every_10_seconds(snapshot_path):
    shutil.copy(FIXTURES / "idle.json", snapshot_path)
    plugin = CiSnapshotPlugin(snapshot_path)
    plugin.status(TAKEN_AT)
    snapshot_path.unlink()
    assert plugin.status(TAKEN_AT + 9)["error"] is None
    assert plugin.status(TAKEN_AT + 10)["error"] == "FileNotFoundError"


def test_same_error_is_logged_again_after_a_recovery(snapshot_path, caplog):
    plugin = CiSnapshotPlugin(snapshot_path)
    with caplog.at_level(logging.WARNING):
        plugin.status(TAKEN_AT)
        shutil.copy(FIXTURES / "idle.json", snapshot_path)
        assert plugin.status(TAKEN_AT + 10)["error"] is None
        snapshot_path.unlink()
        plugin.status(TAKEN_AT + 20)
    assert [record.getMessage() for record in caplog.records] == ["ci snapshot unreadable: FileNotFoundError"] * 2


def test_error_is_logged_once_per_distinct_error(snapshot_path, caplog):
    plugin = CiSnapshotPlugin(snapshot_path)
    with caplog.at_level(logging.WARNING):
        for step in range(3):
            plugin.status(TAKEN_AT + step * 10)
    assert [record.getMessage() for record in caplog.records] == ["ci snapshot unreadable: FileNotFoundError"]


def test_hostile_text_is_plain_bounded_and_urls_are_restricted(snapshot_path):
    document = fixture("busy.json")
    job = document["runners"][0]["job"]
    job["title"] = "<script>alert(1)</script>\x1b[31m\u202e" + "x" * 5000
    job["branch"] = "feat/\n\r\t" + "b" * 5000
    job["name"] = "n" * 5000
    job["steps"][0]["name"] = "\x00bad\x07\u202a\u2066\u2069 step " + "s" * 5000
    job["steps"] = job["steps"] * 100
    job["url"] = "javascript:alert(1)"
    document["runners"][1]["name"] = "r" * 5000
    publish(snapshot_path, document)
    parsed = runner_by_id(CiSnapshotPlugin(snapshot_path).status(TAKEN_AT), ACME_1)["job"]
    assert len(parsed["title"]) == 200 and parsed["title"].endswith("...")
    assert "\x1b" not in parsed["title"] and "\n" not in parsed["branch"] and len(parsed["branch"]) == 100
    assert len(parsed["job"]) == 100 and parsed["url"] == ""
    assert len(parsed["steps"]) == 200
    assert parsed["steps"][0]["name"].startswith("bad step") and len(parsed["steps"][0]["name"]) == 100
    assert not {"\u202e", "\u202a", "\u2066", "\u2069"} & set(parsed["title"] + parsed["steps"][0]["name"])
    assert "\x00" not in parsed["steps"][0]["name"] and "\x07" not in parsed["steps"][0]["name"]


@pytest.mark.parametrize(
    "url, allowed",
    [
        ("https://github.com/acme/widgets/actions/runs/1", True),
        ("http://github.com/acme/widgets", False),
        ("https://github.com.evil.example/acme", False),
        ("https://github.com@evil.example/acme", False),
        ("https://evil.example/https://github.com/acme", False),
        ("javascript:alert(1)", False),
        ("https://github.com/a b", False),
        ("https://github.com/a\nb", False),
        ("https://github.com/" + "a" * 400, False),
        ("", False),
        (None, False),
        (5, False),
    ],
)
def test_only_github_https_urls_pass_through(url, allowed):
    assert github_url(url) == (url if allowed else "")


def test_hostile_values_of_wrong_type_skip_entries_not_the_snapshot(snapshot_path, caplog):
    document = fixture("busy.json")
    document["runners"][0]["job"]["steps"] = "not a list"
    document["runners"][1] = "not an object"
    document["runners"][2]["job"] = {"pr": "7", "attempt": -3, "stepCount": "many", "expected": "slow", "startedAt": 12}
    document["recent"][0] = {"runnerId": ["x"], "finishedAt": 5}
    document["recent"][1]["duration"] = "fast"
    publish(snapshot_path, document)
    plugin = CiSnapshotPlugin(snapshot_path)
    with caplog.at_level(logging.WARNING):
        status = plugin.status(TAKEN_AT)
    assert status["error"] is None
    assert runner_by_id(status, ACME_1)["job"]["steps"] == []
    odd = status["runners"][1]["job"]
    assert (odd["pr"], odd["attempt"], odd["steps_total"], odd["expected_seconds"], odd["elapsed_seconds"]) == (0, 0, 0, None, None)
    assert len(plugin.take_results(TAKEN_AT)) == 6
    assert [record.getMessage() for record in caplog.records] == ["ci snapshot: skipping 3 invalid entries"]


def test_result_fields_are_cleaned_and_conclusion_is_normalised(snapshot_path):
    document = fixture("busy.json")
    only_in_recent = next(entry for entry in document["recent"] if entry["id"] == "ci-runner-globex-2-164007")
    only_in_recent["conclusion"] = "exploded"
    only_in_recent["url"] = "http://elsewhere.example/x"
    only_in_recent["title"] = "t\n" * 500
    publish(snapshot_path, document)
    plugin = CiSnapshotPlugin(snapshot_path)
    plugin.status(TAKEN_AT)
    first = next(result for result in plugin.take_results(TAKEN_AT) if result["job_id"] == "ci-runner-globex-2-164007")
    assert first["conclusion"] == "unknown" and first["url"] == "" and len(first["title"]) == 200


def test_skipped_result_keeps_its_own_conclusion(snapshot_path):
    document = fixture("busy.json")
    next(entry for entry in document["recent"] if entry["id"] == "ci-runner-globex-2-164007")["conclusion"] = "skipped"
    publish(snapshot_path, document)
    plugin = CiSnapshotPlugin(snapshot_path)
    plugin.status(TAKEN_AT)
    skipped = next(result for result in plugin.take_results(TAKEN_AT) if result["job_id"] == "ci-runner-globex-2-164007")
    assert skipped["conclusion"] == "skipped"


def drain_into(plugin, store, now):
    results = plugin.take_results(now)
    store.ci_results_add(results, now, KEEP)
    plugin.confirm_recorded(results)


def test_same_results_in_many_snapshots_are_stored_once(snapshot_path, tmp_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    plugin, store = CiSnapshotPlugin(snapshot_path), Store(tmp_path / "d.db")
    for step in range(20):
        drain_into(plugin, store, TAKEN_AT + step * 10)
    rows = store.ci_results_since(0)
    assert len(rows) == 6
    assert len({row["job_id"] for row in rows}) == 6


def test_dashboard_restart_does_not_duplicate_history(snapshot_path, tmp_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    first = Store(tmp_path / "d.db")
    drain_into(CiSnapshotPlugin(snapshot_path), first, TAKEN_AT)
    first.close()
    restarted = Store(tmp_path / "d.db")
    plugin = CiSnapshotPlugin(snapshot_path)
    drain_into(plugin, restarted, TAKEN_AT + 100)
    drain_into(plugin, restarted, TAKEN_AT + 200)
    assert len(restarted.ci_results_since(0)) == 6


def test_a_rerun_attempt_and_a_new_finish_time_are_separate_results(snapshot_path, tmp_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    plugin, store = CiSnapshotPlugin(snapshot_path), Store(tmp_path / "d.db")
    drain_into(plugin, store, TAKEN_AT)
    document = fixture("busy.json")
    failed = document["recent"][0]
    rerun = {**failed, "attempt": 2, "finishedAt": "2026-11-23T17:40:00Z"}
    document["recent"] = [rerun, {**failed, "attempt": 2, "finishedAt": "2026-11-23T17:41:00Z"}]
    document["runners"] = []
    publish(snapshot_path, document)
    plugin.status(TAKEN_AT + 10)
    drain_into(plugin, store, TAKEN_AT + 10)
    assert len(store.ci_results_since(0)) == 8


def test_job_id_alone_identifies_a_result_when_present(snapshot_path, tmp_path):
    document = fixture("busy.json")
    clone = copy.deepcopy(document["recent"][0])
    clone["runnerId"] = "github/incus:runner-other-1/other"
    document["recent"].append(clone)
    publish(snapshot_path, document)
    plugin, store = CiSnapshotPlugin(snapshot_path), Store(tmp_path / "d.db")
    drain_into(plugin, store, TAKEN_AT)
    assert len(store.ci_results_since(0)) == 6


def test_without_job_id_the_runner_name_is_part_of_the_key(tmp_path):
    store = Store(tmp_path / "d.db")
    first = result(1, "success", 10, TAKEN_AT, job_id="", runner="r1")
    second = result(1, "success", 10, TAKEN_AT, job_id="", runner="r2")
    store.ci_results_add([first, second, first], TAKEN_AT, KEEP)
    assert sorted(row["runner"] for row in store.ci_results_since(0)) == ["r1", "r2"]


def test_recorded_results_are_not_offered_again_and_unconfirmed_ones_are(snapshot_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    plugin = CiSnapshotPlugin(snapshot_path)
    pending = plugin.take_results(TAKEN_AT)
    assert len(pending) == 6
    assert len(plugin.take_results(TAKEN_AT + 10)) == 6
    plugin.confirm_recorded(pending)
    assert plugin.take_results(TAKEN_AT + 20) == []


def test_recorded_key_memory_is_bounded(snapshot_path, monkeypatch):
    monkeypatch.setattr("dashboard.plugins.ci_snapshot.MAX_RECORDED_KEYS", 3)
    plugin = CiSnapshotPlugin(snapshot_path)
    plugin.confirm_recorded([result(index, "success", 5, TAKEN_AT) for index in range(10)])
    assert len(plugin._recorded) == 3


def test_unknown_result_is_replaced_by_the_real_conclusion(snapshot_path, tmp_path):
    first = fixture("busy.json")
    finished = next(entry for entry in first["recent"] if entry["id"] == "ci-runner-globex-2-164007")
    finished["conclusion"] = "unknown"
    first["runners"] = []
    first["recent"] = [finished]
    publish(snapshot_path, first)
    plugin, store = CiSnapshotPlugin(snapshot_path), Store(tmp_path / "d.db")
    drain_into(plugin, store, TAKEN_AT)
    assert [row["conclusion"] for row in store.ci_results_since(0)] == ["unknown"]
    real = {**finished, "conclusion": "failure", "finishedAt": "2026-11-23T17:45:30Z", "duration": 141}
    first["recent"] = [real]
    first["takenAt"] = "2026-11-23T17:45:31Z"
    publish(snapshot_path, first)
    plugin.status(TAKEN_AT + 200)
    drain_into(plugin, store, TAKEN_AT + 200)
    rows = store.ci_results_since(0)
    assert [(row["job_id"], row["conclusion"]) for row in rows] == [("ci-runner-globex-2-164007", "failure")]


def test_unknown_without_job_id_is_replaced_for_the_same_runner_run_attempt_and_job(tmp_path):
    store = Store(tmp_path / "d.db")
    unknown = result(1, "unknown", 5, TAKEN_AT, job_id="", runner="r1")
    store.ci_results_add([unknown, {**unknown, "runner": "r2"}, {**unknown, "job": "lint"}], TAKEN_AT, KEEP)
    store.ci_results_add([{**unknown, "conclusion": "success", "finished_at": TAKEN_AT + 30}], TAKEN_AT + 30, KEEP)
    assert sorted((row["runner"], row["job"], row["conclusion"]) for row in store.ci_results_since(0)) == [
        ("r1", "check", "success"),
        ("r1", "lint", "unknown"),
        ("r2", "check", "unknown"),
    ]


def test_a_real_conclusion_never_replaces_a_real_one(tmp_path):
    store = Store(tmp_path / "d.db")
    store.ci_results_add([result(1, "failure", 5, TAKEN_AT)], TAKEN_AT, KEEP)
    store.ci_results_add([result(1, "success", 5, TAKEN_AT + 60)], TAKEN_AT + 60, KEEP)
    assert len(store.ci_results_since(0)) == 2


def test_old_ci_table_layout_is_recreated(tmp_path):
    import sqlite3

    database = sqlite3.connect(tmp_path / "d.db")
    database.execute("CREATE TABLE ci_results(runner_id TEXT, job_id TEXT)")
    database.commit()
    database.close()
    store = Store(tmp_path / "d.db")
    store.ci_results_add([result(1, "success", 5, TAKEN_AT)], TAKEN_AT, KEEP)
    assert len(store.ci_results_since(0)) == 1


def test_ephemeral_runner_disappearing_leaves_no_ghost_and_keeps_history(snapshot_path, tmp_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    plugin, store = CiSnapshotPlugin(snapshot_path), Store(tmp_path / "d.db")
    before = plugin.status(TAKEN_AT)
    drain_into(plugin, store, TAKEN_AT)
    assert {runner["id"] for runner in before["runners"]} >= {ACME_1, GLOBEX_3}
    shutil.copy(FIXTURES / "ephemeral_gone.json", snapshot_path)
    after = plugin.status(TAKEN_AT + 10)
    drain_into(plugin, store, TAKEN_AT + 10)
    assert after["error"] is None
    assert ACME_1 not in {runner["id"] for runner in after["runners"]}
    assert GLOBEX_3 not in {runner["id"] for runner in after["runners"]}
    assert len(after["runners"]) == len(before["runners"]) - 2
    assert len(store.ci_results_since(0)) == 6
    assert any(row["runner_id"] == ACME_1 for row in store.ci_results_since(0))


def test_runner_that_comes_back_with_an_empty_roster_is_not_an_error(snapshot_path):
    document = fixture("idle.json")
    document["runners"] = []
    publish(snapshot_path, document)
    status = CiSnapshotPlugin(snapshot_path).status(TAKEN_AT)
    assert status["error"] is None and status["runners"] == []


def test_results_older_than_the_retention_are_not_stored(tmp_path):
    store = Store(tmp_path / "d.db")
    old = {**result(1, "success", 10, TAKEN_AT - KEEP - 1)}
    kept = result(2, "success", 10, TAKEN_AT - KEEP + 60)
    store.ci_results_add([old, kept], TAKEN_AT, KEEP)
    assert [row["job_id"] for row in store.ci_results_since(0)] == ["job-2"]


def test_prune_drops_expired_rows_and_caps_rows_at_most_hourly(tmp_path, monkeypatch):
    monkeypatch.setattr("dashboard.storage.CI_MAX_ROWS", 5)
    store = Store(tmp_path / "d.db")
    store.ci_results_add([result(index, "success", 10, TAKEN_AT - index) for index in range(8)], TAKEN_AT, KEEP)
    assert [row["job_id"] for row in store.ci_results_since(0)] == [f"job-{index}" for index in range(5)]
    store.ci_results_add([result(100, "success", 10, TAKEN_AT)], TAKEN_AT + 60, KEEP)
    assert len(store.ci_results_since(0)) == 6
    store.ci_results_add([], TAKEN_AT + 3601, KEEP)
    assert len(store.ci_results_since(0)) == 5
    store.ci_results_add([], TAKEN_AT + KEEP + 7200, KEEP)
    assert store.ci_results_since(0) == []
    assert CI_MAX_ROWS == 20000


def at(day, hour=12):
    return datetime(2026, 12, day, hour).timestamp()


def result(number, conclusion, seconds, finished_at, repo="acme/widgets", workflow="CI", job="check", sha="", **extra):
    return {
        "runner_id": "runner-1", "runner": "r1", "scope": "acme", "job_id": f"job-{number}", "run_id": number, "attempt": 1,
        "job": job, "repo": repo, "workflow": workflow, "branch": "main", "pr": 0, "actor": "octocat", "sha": sha, "title": f"change {number}",
        "url": "", "conclusion": conclusion, "duration_seconds": float(seconds), "finished_at": finished_at, **extra,
    }


def test_nearest_rank_percentiles():
    assert nearest_rank([10.0], 50) == 10.0
    assert nearest_rank([1.0, 2.0, 3.0, 4.0], 50) == 2.0
    assert nearest_rank([1.0, 2.0, 3.0, 4.0, 5.0], 50) == 3.0
    assert nearest_rank([float(value) for value in range(1, 11)], 90) == 9.0
    assert nearest_rank([float(value) for value in range(1, 12)], 90) == 10.0


def test_insights_days_are_local_dates_zero_filled_with_counts():
    now = at(15)
    results = [
        result(1, "success", 60, at(15, 0) + 1),
        result(2, "failure", 60, at(15, 23)),
        result(3, "cancelled", 5, at(15, 9)),
        result(4, "success", 60, at(13, 8)),
        result(5, "success", 60, at(1, 8)),
    ]
    days = compute_insights(results, now, 3)["days"]
    assert days == [
        {"date": "2026-12-13", "jobs": 1, "passed": 1, "failed": 0},
        {"date": "2026-12-14", "jobs": 0, "passed": 0, "failed": 0},
        {"date": "2026-12-15", "jobs": 3, "passed": 1, "failed": 1},
    ]


def test_insights_days_follow_the_process_timezone(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Jerusalem")
    time.tzset()
    try:
        finished_at = datetime.fromisoformat("2026-12-15T22:30:00+00:00").timestamp()
        days = compute_insights([result(1, "success", 60, finished_at)], finished_at, 2)["days"]
    finally:
        monkeypatch.undo()
        time.tzset()
    assert days[-1] == {"date": "2026-12-16", "jobs": 1, "passed": 1, "failed": 0}


def test_durations_group_by_repo_workflow_job_need_three_runs_and_skip_cancelled():
    now = at(15)
    fast = [result(index, "success", seconds, at(14)) for index, seconds in enumerate([10, 20, 30, 40, 50], start=1)]
    slow = [result(10 + index, "failure" if index == 0 else "success", seconds, at(14), job="deploy") for index, seconds in enumerate([100, 200, 900])]
    few = [result(20, "success", 5, at(14), repo="acme/other"), result(21, "success", 5, at(14), repo="acme/other")]
    cancelled = [result(30 + index, "cancelled", 1, at(14), workflow="Nightly") for index in range(5)]
    other_workflow = [result(40 + index, "success", 7, at(14), workflow="Lint") for index in range(3)]
    rows = compute_insights(fast + slow + few + cancelled + other_workflow, now, 14)["durations"]
    assert rows == [
        {"repo": "acme/widgets", "workflow": "CI", "job": "deploy", "median_seconds": 200.0, "p90_seconds": 900.0, "runs": 3},
        {"repo": "acme/widgets", "workflow": "CI", "job": "check", "median_seconds": 30.0, "p90_seconds": 50.0, "runs": 5},
        {"repo": "acme/widgets", "workflow": "Lint", "job": "check", "median_seconds": 7.0, "p90_seconds": 7.0, "runs": 3},
    ]


def test_costly_failures_are_the_ten_longest_failures():
    now = at(15)
    failures = [result(index, "failure", index * 10, at(14)) for index in range(1, 14)]
    passing = [result(100, "success", 99999, at(14))]
    costly = compute_insights(failures + passing, now, 14)["costly_failures"]
    assert [row["duration_seconds"] for row in costly] == [float(seconds) for seconds in range(130, 30, -10)]
    assert costly[0]["repo"] == "acme/widgets" and costly[0]["title"] == "change 13" and "sha" not in costly[0]


def test_flaky_needs_a_failure_then_a_later_success_for_same_repo_sha_and_job():
    now = at(15)
    flaky = [result(1, "failure", 50, at(14, 8), sha="aaa"), result(2, "failure", 50, at(14, 9), sha="aaa"), result(3, "success", 50, at(14, 10), sha="aaa")]
    success_first = [result(4, "success", 50, at(14, 8), sha="bbb"), result(5, "failure", 50, at(14, 9), sha="bbb")]
    other_job = [result(6, "failure", 50, at(14, 8), sha="ccc"), result(7, "success", 50, at(14, 9), sha="ccc", job="lint")]
    other_workflow = [result(12, "failure", 50, at(14, 8), sha="eee"), result(13, "success", 50, at(14, 9), sha="eee", workflow="Release")]
    other_repo = [result(8, "failure", 50, at(14, 8), sha="ddd"), result(9, "success", 50, at(14, 9), sha="ddd", repo="acme/other")]
    no_sha = [result(10, "failure", 50, at(14, 8)), result(11, "success", 50, at(14, 9))]
    rows = compute_insights(flaky + success_first + other_job + other_workflow + other_repo + no_sha, now, 14)["flaky"]
    assert len(rows) == 1
    assert (rows[0]["repo"], rows[0]["sha"], rows[0]["job"], rows[0]["failures"]) == ("acme/widgets", "aaa", "check", 2)
    assert rows[0]["first_failure_at"] == at(14, 8) and rows[0]["recovered_at"] == at(14, 10)


def test_insights_on_empty_history():
    assert compute_insights([], at(15), 2) == {
        "days": [{"date": "2026-12-14", "jobs": 0, "passed": 0, "failed": 0}, {"date": "2026-12-15", "jobs": 0, "passed": 0, "failed": 0}],
        "durations": [],
        "costly_failures": [],
        "flaky": [],
    }


def test_settings_accept_ci_keys_and_reject_bad_history_days(tmp_path, make_settings):
    settings = make_settings(ci_snapshot_file=tmp_path / "ci.json", ci_history_days=30)
    assert settings.ci_history_days == 30
    assert make_settings().ci_snapshot_file is None and make_settings().ci_history_days == 90
    with pytest.raises(ValidationError):
        make_settings(ci_history_days=0)


def test_api_unconfigured(tmp_path, make_settings):
    with TestClient(create_app(make_settings(), plugins=[])) as client:
        assert client.get("/api/ci").json() == {"configured": False, "stale": False, "error": None, "taken_at": None, "runners": [], "recent": []}
        insights = client.get("/api/ci/insights").json()
    assert len(insights["days"]) == 14 and insights["durations"] == [] and insights["flaky"] == [] and insights["costly_failures"] == []


def test_api_ci_returns_runners_and_recent_history_from_the_scheduler(snapshot_path, tmp_path, make_settings):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    settings = make_settings(ci_snapshot_file=snapshot_path, ci_history_days=100000)
    with TestClient(create_app(settings, plugins=[], store=Store(tmp_path / "d.db"))) as client:
        deadline = time.time() + 5
        body = client.get("/api/ci").json()
        while not body["recent"] and time.time() < deadline:
            time.sleep(0.05)
            body = client.get("/api/ci").json()
    assert body["configured"] is True and body["stale"] is True and body["error"] is None
    assert body["taken_at"] == TAKEN_AT and len(body["runners"]) == 6
    assert [row["finished_at"] for row in body["recent"]] == sorted((row["finished_at"] for row in body["recent"]), reverse=True)
    assert len(body["recent"]) == 6 and body["recent"][0]["job_id"] == "ci-runner-acme-3-173507"


def test_api_ci_recent_is_limited_to_50(snapshot_path, tmp_path, make_settings):
    store = Store(tmp_path / "d.db")
    store.ci_results_add([result(index, "success", 5, TAKEN_AT - index) for index in range(80)], TAKEN_AT, KEEP)
    settings = make_settings(ci_snapshot_file=snapshot_path)
    with TestClient(create_app(settings, plugins=[], store=store)) as client:
        body = client.get("/api/ci").json()
    assert len(body["recent"]) == 50 and body["error"] == "FileNotFoundError"


def test_api_insights_validates_days_and_uses_history(snapshot_path, tmp_path, make_settings):
    store = Store(tmp_path / "d.db")
    now = time.time()
    store.ci_results_add([result(index, "failure" if index == 0 else "success", 30 + index, now - 60 * index) for index in range(4)], now, KEEP)
    settings = make_settings(ci_snapshot_file=snapshot_path)
    with TestClient(create_app(settings, plugins=[], store=store)) as client:
        assert client.get("/api/ci/insights?days=0").status_code == 422
        assert client.get("/api/ci/insights?days=91").status_code == 422
        body = client.get("/api/ci/insights?days=7").json()
    assert len(body["days"]) == 7 and sum(day["jobs"] for day in body["days"]) == 4
    assert body["durations"][0]["runs"] == 4 and len(body["costly_failures"]) == 1


def test_scheduler_records_new_results_and_survives_a_broken_snapshot(snapshot_path, tmp_path):
    shutil.copy(FIXTURES / "busy.json", snapshot_path)
    store = Store(tmp_path / "d.db")

    async def run() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(run_scheduler([], store, Hub(), 60, stop, ci=CiSnapshotPlugin(snapshot_path), ci_history_days=100000))
        for _ in range(100):
            if store.ci_results_since(0):
                break
            await asyncio.sleep(0.05)
        stop.set()
        await task

    asyncio.run(run())
    assert len(store.ci_results_since(0)) == 6


def test_an_older_database_gains_the_actor_and_fills_it_from_the_snapshot(tmp_path):
    path = tmp_path / "d.db"
    store = Store(path)
    store.ci_results_add([result(1, "success", 5, TAKEN_AT)], TAKEN_AT, KEEP)
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE ci_results DROP COLUMN actor")
    store = Store(path)
    assert store.ci_results_since(0)[0]["actor"] == ""
    store.ci_results_add([result(1, "success", 5, TAKEN_AT)], TAKEN_AT, KEEP)
    store.ci_results_add([{**result(1, "success", 5, TAKEN_AT), "actor": "other"}], TAKEN_AT, KEEP)
    assert [row["actor"] for row in store.ci_results_since(0)] == ["octocat"]
    store.close()
