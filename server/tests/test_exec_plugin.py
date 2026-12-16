import json
import sys
import time

import pytest
from pydantic import ValidationError

from dashboard.plugins.exec_plugin import ExecPlugin
from dashboard.settings import ExecPluginSettings

NOW = 10_000.0


def plugin_for(code, **overrides):
    return ExecPlugin(ExecPluginSettings(name="queue", command=[sys.executable, "-c", code], metrics=["size"], **overrides))


def printing(**overrides):
    document = {"version": 1, "title": "Queue", "generated_at": NOW, "items": [], "metrics": {"size": 4, "other": 1}, **overrides}
    return f"print({json.dumps(document)!r})"


def test_output_becomes_a_card_and_declared_metrics():
    plugin = plugin_for(printing())
    points = plugin.collect(NOW)
    assert [(point.series, point.ts, point.value) for point in points] == [("exec.queue.size", NOW, 4.0)]
    assert plugin.card.series == ["exec.queue.size"]
    card, error = plugin.status(NOW)
    assert (card["title"], card["file"], card["stale"], error) == ("Queue", "exec.queue", False, None)
    assert plugin.status(NOW + 601)[0]["stale"] is True


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("raise SystemExit(3)", "ExitCode3"),
        ("print('nope')", "JSONDecodeError"),
        ("print('[]')", "InvalidDocument"),
        ("print('x' * 300000)", "OutputTooLarge"),
        ("while True: print('x' * 1000)", "OutputTooLarge"),
        (printing(metrics={"size": "4"}), "InvalidMetrics"),
        (printing(metrics=[1]), "InvalidMetrics"),
        (printing(metrics={"size": float("inf")}), "InvalidMetrics"),
    ],
)
def test_failures_are_reported(code, error):
    plugin = plugin_for(code)
    assert plugin.collect(NOW) == []
    assert plugin.status(NOW) == (None, error)


def test_missing_program_is_reported():
    plugin = ExecPlugin(ExecPluginSettings(name="gone", command=["/no/such/program"]))
    assert plugin.collect(NOW) == []
    assert plugin.status(NOW) == (None, "FileNotFoundError")


def test_timeout_kills_the_whole_process_group(tmp_path):
    marker = tmp_path / "late"
    child = f"import time; time.sleep(2); open({str(marker)!r}, 'w')"
    plugin = plugin_for(
        f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)", timeout_seconds=1
    )
    plugin.collect(NOW)
    assert plugin.status(NOW)[1] == "Timeout"
    time.sleep(2.5)
    assert not marker.exists()


def test_a_failure_keeps_the_last_good_card(tmp_path):
    flag = tmp_path / "fail"
    plugin = plugin_for(f"import os\nif os.path.exists({str(flag)!r}): raise SystemExit(1)\n{printing()}")
    plugin.collect(NOW)
    flag.touch()
    plugin.collect(NOW)
    card, error = plugin.status(NOW)
    assert card["title"] == "Queue" and error == "ExitCode1"


def test_secrets_in_the_environment_are_not_passed(monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "x")
    plugin = plugin_for(f"import os\nif 'SECRET_TOKEN' in os.environ: raise SystemExit(9)\n{printing()}")
    plugin.collect(NOW)
    assert plugin.status(NOW)[1] is None


@pytest.mark.parametrize("overrides", [{"name": "Bad Name"}, {"command": []}, {"every_seconds": 1}, {"metrics": ["a.b"]}])
def test_bad_settings_are_rejected(overrides):
    with pytest.raises(ValidationError):
        ExecPluginSettings(**{"name": "queue", "command": ["true"], **overrides})
