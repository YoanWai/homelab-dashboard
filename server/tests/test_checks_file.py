import json
import logging

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard.alerts.engine import AlertEngine
from dashboard.app import create_app
from dashboard.plugins.checks_file import ChecksFilePlugin
from dashboard.settings import AlertSettings, Settings
from dashboard.storage import Store

NOW = 10_000.0


def write(path, checks, generated_at=NOW):
    path.write_text(json.dumps({"generated_at": generated_at, "checks": checks}))


@pytest.fixture
def path(tmp_path):
    return tmp_path / "checks.json"


@pytest.fixture
def plugin(path):
    return ChecksFilePlugin(path, max_age_seconds=600)


def by_key(signals):
    return {signal.key: signal for signal in signals}


def test_failing_check_fires_with_severity_and_message(plugin, path):
    write(path, [{"key": "backup-stale", "ok": False, "severity": "critical", "message": "no backup 3d"}])
    signal = by_key(plugin.signals(NOW))["check:backup-stale"]
    assert (signal.firing, signal.severity, signal.message) == (True, "critical", "no backup 3d")
    assert not by_key(plugin.signals(NOW))["checks:stale"].firing


def test_passing_check_does_not_fire_and_severity_defaults_to_warning(plugin, path):
    write(path, [{"key": "vpn", "ok": True, "message": "up"}, {"key": "smart", "ok": False, "message": "bad"}])
    signals = by_key(plugin.signals(NOW))
    assert signals["check:vpn"].firing is False
    assert signals["check:smart"].severity == "warning"


def test_invalid_entries_are_skipped_with_one_warning_per_key(plugin, path, caplog):
    write(path, [
        {"key": "bad key!", "ok": False, "message": "x"},
        {"key": "sev", "ok": False, "severity": "fatal", "message": "x"},
        {"key": "notbool", "ok": "no", "message": "x"},
        {"key": "good", "ok": False, "message": "x"},
    ])
    with caplog.at_level(logging.WARNING):
        keys = set(by_key(plugin.signals(NOW)))
        plugin.signals(NOW + 31)
    assert "check:good" in keys
    assert not {"check:sev", "check:notbool", "check:bad key!"} & keys
    assert len([r for r in caplog.records if "sev" in r.getMessage()]) == 1
    assert len([r for r in caplog.records if "notbool" in r.getMessage()]) == 1


def test_stale_file_fires_stale_and_emits_no_check_signals(plugin, path):
    write(path, [{"key": "backup", "ok": False, "message": "x"}])
    plugin.signals(NOW)
    signals = plugin.signals(NOW + 601 + 31)
    assert [(s.key, s.firing, s.severity) for s in signals] == [("checks:stale", True, "warning")]
    assert "stale" in signals[0].message


def test_fresh_again_resolves_stale_and_resumes_checks(plugin, path):
    write(path, [{"key": "backup", "ok": False, "message": "x"}])
    plugin.signals(NOW)
    plugin.signals(NOW + 700)
    write(path, [{"key": "backup", "ok": False, "message": "x"}], generated_at=NOW + 800)
    signals = by_key(plugin.signals(NOW + 800))
    assert signals["checks:stale"].firing is False
    assert signals["check:backup"].firing is True


@pytest.mark.parametrize("content", ["not json", "[]", '{"generated_at": "x", "checks": []}', '{"generated_at": 1}'])
def test_unreadable_content_fires_stale_without_leaking_content(plugin, path, content):
    path.write_text(content)
    (signal,) = plugin.signals(NOW)
    assert (signal.key, signal.firing) == ("checks:stale", True)
    assert content not in signal.message


def test_missing_file_fires_stale_with_error_type(plugin):
    (signal,) = plugin.signals(NOW)
    assert signal.key == "checks:stale" and "FileNotFoundError" in signal.message


def test_oversized_file_is_unreadable_with_one_warning(plugin, path, caplog):
    path.write_text(" " * (1024 * 1024 + 1))
    with caplog.at_level(logging.WARNING):
        (signal,) = plugin.signals(NOW)
        plugin.signals(NOW + 31)
    assert signal.key == "checks:stale"
    assert len([r for r in caplog.records if "checks file" in r.getMessage()]) == 1


def test_key_missing_from_fresh_file_resolves_once(plugin, path):
    write(path, [{"key": "a", "ok": False, "message": "x"}, {"key": "b", "ok": False, "message": "x"}])
    plugin.signals(NOW)
    write(path, [{"key": "b", "ok": False, "message": "x"}], generated_at=NOW + 40)
    second = by_key(plugin.signals(NOW + 40))
    assert second["check:a"].firing is False
    third = by_key(plugin.signals(NOW + 80))
    assert "check:a" not in third


def test_file_is_read_at_most_every_30_seconds(plugin, path):
    write(path, [{"key": "a", "ok": False, "message": "x"}])
    plugin.signals(NOW)
    write(path, [{"key": "a", "ok": True, "message": "x"}], generated_at=NOW + 10)
    assert by_key(plugin.signals(NOW + 10))["check:a"].firing is True
    assert by_key(plugin.signals(NOW + 31))["check:a"].firing is False


def test_status_for_the_page(plugin, path):
    write(path, [{"key": "a", "ok": False, "severity": "critical", "message": "m"}])
    status = plugin.status(NOW)
    assert status == {
        "configured": True, "generated_at": NOW, "stale": False, "error": None,
        "checks": [{"key": "a", "ok": False, "severity": "critical", "message": "m"}],
    }
    broken = ChecksFilePlugin(path.parent / "missing.json", 600).status(NOW)
    assert broken["stale"] is True and broken["error"] == "FileNotFoundError" and broken["checks"] == []


def test_settings_defaults_and_validation(tmp_path):
    settings = Settings(host="h", db_path=tmp_path / "d.db", checks_file=tmp_path / "c.json")
    assert settings.checks_max_age_seconds == 600
    with pytest.raises(ValidationError):
        Settings(host="h", db_path=tmp_path / "d.db", checks_max_age_seconds=0)


def test_engine_stale_keeps_check_alerts_active(path, tmp_path):
    store = Store(tmp_path / "d.db")
    settings = Settings(host="h", db_path=tmp_path / "d.db", alerts=AlertSettings(silent=True, rules=[]))
    engine = AlertEngine(store, None, settings)
    plugin = ChecksFilePlugin(path, 600)
    write(path, [{"key": "backup", "ok": False, "message": "no backup"}])
    engine.evaluate(NOW, {}, plugin.signals(NOW))
    assert [s.key for s in store.alerts_active()] == ["check:backup"]
    engine.evaluate(NOW + 1000, {}, plugin.signals(NOW + 1000))
    assert sorted(s.key for s in store.alerts_active()) == ["check:backup", "checks:stale"]
    write(path, [{"key": "backup", "ok": False, "message": "no backup"}], generated_at=NOW + 1100)
    engine.evaluate(NOW + 1100, {}, plugin.signals(NOW + 1100))
    assert [s.key for s in store.alerts_active()] == ["check:backup"]


def test_api_checks_endpoint(path, tmp_path):
    write(path, [{"key": "a", "ok": True, "message": "m"}], generated_at=1.0)
    settings = Settings(host="h", db_path=tmp_path / "d.db", checks_file=path, checks_max_age_seconds=10)
    with TestClient(create_app(settings, plugins=[])) as client:
        body = client.get("/api/checks").json()
    assert body["configured"] is True and body["stale"] is True and body["checks"][0]["key"] == "a"


def test_api_checks_unconfigured(tmp_path):
    settings = Settings(host="h", db_path=tmp_path / "d.db")
    with TestClient(create_app(settings, plugins=[])) as client:
        assert client.get("/api/checks").json() == {
            "configured": False, "generated_at": None, "stale": False, "error": None, "checks": [],
        }
