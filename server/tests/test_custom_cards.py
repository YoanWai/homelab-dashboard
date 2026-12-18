import json
import logging
import os
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard.app import create_app
from dashboard.plugins.custom_cards import CustomCardsPlugin
from dashboard.settings import Settings
from dashboard.storage import Store

NOW = 10_000.0


def card(items=None, **overrides):
    document = {"version": 1, "title": "Services", "generated_at": NOW, "max_age_seconds": 300, "items": items if items is not None else []}
    document.update(overrides)
    return document


def write(directory, name, document):
    (directory / name).write_text(document if isinstance(document, str) else json.dumps(document))


@pytest.fixture
def plugin(tmp_path):
    return CustomCardsPlugin(tmp_path)


def test_valid_card_is_returned_with_items(plugin, tmp_path):
    item = {"name": "editor", "status": "ok", "detail": "120 ms", "description": "editor web app"}
    write(tmp_path, "services.json", card([item]))
    result = plugin.status(NOW)
    assert result["configured"] is True
    assert result["errors"] == []
    assert result["cards"] == [{"file": "services.json", "title": "Services", "generated_at": NOW, "stale": False, "max_age_seconds": 300, "items": [item]}]


def test_cards_are_ordered_by_file_name(plugin, tmp_path):
    for name in ("b.json", "c.json", "a.json"):
        write(tmp_path, name, card(title=name))
    assert [c["file"] for c in plugin.status(NOW)["cards"]] == ["a.json", "b.json", "c.json"]


def test_item_defaults_and_unknown_keys_are_ignored(plugin, tmp_path):
    write(tmp_path, "a.json", card([{"name": "x", "status": "warning", "extra": 1}], future="field"))
    assert plugin.status(NOW)["cards"][0]["items"] == [{"name": "x", "status": "warning", "detail": "", "description": ""}]


def test_stale_after_max_age_with_default_600(plugin, tmp_path):
    write(tmp_path, "a.json", card(max_age_seconds=100))
    document = card()
    del document["max_age_seconds"]
    write(tmp_path, "b.json", document)
    cards = {c["file"]: c for c in plugin.status(NOW + 101)["cards"]}
    assert cards["a.json"]["stale"] is True
    assert cards["b.json"]["stale"] is False and cards["b.json"]["max_age_seconds"] == 600


def test_max_age_is_capped_and_must_be_positive_int(plugin, tmp_path):
    write(tmp_path, "big.json", card(max_age_seconds=10**9))
    write(tmp_path, "zero.json", card(max_age_seconds=0))
    write(tmp_path, "bool.json", card(max_age_seconds=True))
    result = plugin.status(NOW)
    assert [c["max_age_seconds"] for c in result["cards"]] == [86400]
    assert sorted(e["file"] for e in result["errors"]) == ["bool.json", "zero.json"]


@pytest.mark.parametrize("generated_at", [NOW + 301, float("inf"), "now", True, None])
def test_bad_generated_at_is_an_error(plugin, tmp_path, generated_at):
    write(tmp_path, "a.json", card(generated_at=generated_at))
    result = plugin.status(NOW)
    assert result["cards"] == []
    assert result["errors"] == [{"file": "a.json", "error": "InvalidDocument"}]


def test_nan_generated_at_is_an_error(plugin, tmp_path):
    write(tmp_path, "a.json", '{"version": 1, "title": "t", "generated_at": NaN, "items": []}')
    assert plugin.status(NOW)["errors"] == [{"file": "a.json", "error": "InvalidDocument"}]


@pytest.mark.parametrize("version", [2, "1", None, True])
def test_version_must_be_one(plugin, tmp_path, version):
    write(tmp_path, "a.json", card(version=version))
    assert plugin.status(NOW)["errors"] == [{"file": "a.json", "error": "UnsupportedVersion"}]


@pytest.mark.parametrize("override", [{"title": 5}, {"title": "  "}, {"items": "no"}, {"items": {"a": 1}}])
def test_wrong_top_level_types_invalidate_the_card(plugin, tmp_path, override):
    write(tmp_path, "a.json", card(**override))
    result = plugin.status(NOW)
    assert result["cards"] == [] and result["errors"][0]["error"] == "InvalidDocument"


def test_non_object_and_invalid_json(plugin, tmp_path):
    write(tmp_path, "list.json", "[1, 2]")
    write(tmp_path, "broken.json", '{"version": 1, "title": ')
    errors = {e["file"]: e["error"] for e in plugin.status(NOW)["errors"]}
    assert errors == {"list.json": "InvalidDocument", "broken.json": "JSONDecodeError"}


def test_invalid_items_are_skipped_with_one_warning_per_file_and_index(plugin, tmp_path, caplog):
    good = {"name": "ok", "status": "ok"}
    write(tmp_path, "a.json", card([
        {"name": 5, "status": "ok"},
        {"name": "s", "status": "bogus"},
        {"name": "d", "status": "ok", "detail": 7},
        {"name": "e", "status": "ok", "description": ["x"]},
        "text",
        {"status": "ok"},
        good,
    ]))
    with caplog.at_level(logging.WARNING):
        items = plugin.status(NOW)["cards"][0]["items"]
        plugin.status(NOW + 16)
    assert [i["name"] for i in items] == ["ok"]
    assert len([r for r in caplog.records if "a.json" in r.getMessage()]) == 6


def test_limits_truncate_with_three_dots_after_cleaning(plugin, tmp_path):
    item = {"name": "n" * 100, "status": "ok", "detail": "d" * 500, "description": "x" * 500}
    write(tmp_path, "a.json", card([item], title="t" * 100))
    result = plugin.status(NOW)["cards"][0]
    assert result["title"] == "t" * 57 + "..."
    shown = result["items"][0]
    assert shown["name"] == "n" * 61 + "..."
    assert shown["detail"] == "d" * 117 + "..."
    assert shown["description"] == "x" * 157 + "..."


def test_hostile_text_is_cleaned_and_kept_as_plain_text(plugin, tmp_path):
    write(tmp_path, "a.json", card([{"name": "<script>alert(1)</script>", "status": "ok", "detail": "a\x00b\x1b[31m\nc\u0085d"}], title="<b>t</b>\r\n"))
    result = plugin.status(NOW)["cards"][0]
    assert result["title"] == "<b>t</b>"
    assert result["items"][0]["name"] == "<script>alert(1)</script>"
    assert result["items"][0]["detail"] == "a b [31m c d"


def test_huge_string_is_bounded_without_crash(plugin, tmp_path):
    write(tmp_path, "a.json", card([{"name": "n", "status": "ok", "detail": "z" * 200_000}]))
    assert len(plugin.status(NOW)["cards"][0]["items"][0]["detail"]) == 120


def test_at_most_200_items_per_card(plugin, tmp_path):
    write(tmp_path, "a.json", card([{"name": f"i{n}", "status": "ok"} for n in range(250)]))
    items = plugin.status(NOW)["cards"][0]["items"]
    assert len(items) == 200 and items[-1]["name"] == "i199"


def test_file_over_256_kb_is_an_error_before_parsing(plugin, tmp_path):
    write(tmp_path, "a.json", " " * (256 * 1024 + 1))
    assert plugin.status(NOW)["errors"] == [{"file": "a.json", "error": "FileTooLarge"}]


def test_at_most_20_files_are_read(plugin, tmp_path):
    for number in range(23):
        write(tmp_path, f"c{number:02}.json", card(title=f"c{number}"))
    result = plugin.status(NOW)
    assert [c["file"] for c in result["cards"]] == [f"c{n:02}.json" for n in range(20)]
    assert result["errors"] == [{"file": "c20.json", "error": "TooManyFiles"}, {"file": "c21.json", "error": "TooManyFiles"}, {"file": "c22.json", "error": "TooManyFiles"}]


def test_only_json_regular_files_are_considered(plugin, tmp_path):
    write(tmp_path, "a.json.tmp", card())
    write(tmp_path, ".hidden.json", card())
    write(tmp_path, "notes.txt", "x")
    (tmp_path / "dir.json").mkdir()
    fifo = tmp_path / "pipe.json"
    os.mkfifo(fifo)
    result = plugin.status(NOW)
    assert result["cards"] == []
    assert {e["file"]: e["error"] for e in result["errors"]} == {"dir.json": "NotRegularFile", "pipe.json": "NotRegularFile"}


def test_missing_directory_is_reported(tmp_path):
    result = CustomCardsPlugin(tmp_path / "missing").status(NOW)
    assert result["cards"] == [] and result["errors"] == [{"file": ".", "error": "FileNotFoundError"}]


def test_truncated_file_keeps_previous_card_until_it_ages_out(plugin, tmp_path):
    write(tmp_path, "a.json", card([{"name": "x", "status": "ok"}]))
    plugin.status(NOW)
    (tmp_path / "a.json").write_text('{"version": 1, "title": "Serv')
    result = plugin.status(NOW + 16)
    assert result["cards"][0]["items"] == [{"name": "x", "status": "ok", "detail": "", "description": ""}]
    assert result["cards"][0]["stale"] is False
    assert result["errors"] == [{"file": "a.json", "error": "JSONDecodeError"}]
    assert plugin.status(NOW + 400)["cards"][0]["stale"] is True


def test_valid_replacement_replaces_the_card_and_clears_the_error(plugin, tmp_path):
    write(tmp_path, "a.json", card(title="old"))
    plugin.status(NOW)
    write(tmp_path, "a.json", "{")
    plugin.status(NOW + 16)
    write(tmp_path, "a.json", card(title="new", generated_at=NOW + 20))
    result = plugin.status(NOW + 32)
    assert result["cards"][0]["title"] == "new" and result["errors"] == []


def test_deleted_file_removes_its_card_on_next_read(plugin, tmp_path):
    write(tmp_path, "a.json", card())
    write(tmp_path, "b.json", card())
    plugin.status(NOW)
    (tmp_path / "a.json").unlink()
    assert [c["file"] for c in plugin.status(NOW + 16)["cards"]] == ["b.json"]


def test_reads_at_most_every_15_seconds(plugin, tmp_path):
    write(tmp_path, "a.json", card(title="one"))
    plugin.status(NOW)
    write(tmp_path, "a.json", card(title="two"))
    assert plugin.status(NOW + 14)["cards"][0]["title"] == "one"
    assert plugin.status(NOW + 15)["cards"][0]["title"] == "two"


def test_one_warning_per_file_while_the_error_persists(plugin, tmp_path, caplog):
    write(tmp_path, "a.json", "{")
    with caplog.at_level(logging.WARNING):
        plugin.status(NOW)
        plugin.status(NOW + 16)
        plugin.status(NOW + 32)
    assert len([r for r in caplog.records if "a.json" in r.getMessage()]) == 1


def test_settings_accept_cards_dir_and_reject_unknown(tmp_path):
    assert Settings(host="h", db_path=tmp_path / "d.db", cards_dir=tmp_path).cards_dir == tmp_path
    assert Settings(host="h", db_path=tmp_path / "d.db").cards_dir is None
    with pytest.raises(ValidationError):
        Settings(host="h", db_path=tmp_path / "d.db", cards_dirs=tmp_path)


def test_api_unconfigured(tmp_path):
    app = create_app(Settings(host="h", db_path=tmp_path / "d.db"), plugins=[], store=Store(tmp_path / "d.db"))
    with TestClient(app) as client:
        assert client.get("/api/custom-cards").json() == {"configured": False, "cards": [], "errors": []}


def test_api_configured_returns_cards_and_errors(tmp_path):
    directory = tmp_path / "cards"
    directory.mkdir()
    write(directory, "a.json", card(generated_at=time.time()))
    write(directory, "bad.json", "{")
    settings = Settings(host="h", db_path=tmp_path / "d.db", cards_dir=directory)
    with TestClient(create_app(settings, plugins=[], store=Store(tmp_path / "d.db"))) as client:
        body = client.get("/api/custom-cards").json()
    assert body["configured"] is True
    assert [c["file"] for c in body["cards"]] == ["a.json"]
    assert body["errors"] == [{"file": "bad.json", "error": "JSONDecodeError"}]


def open_descriptor_count():
    return len(os.listdir("/dev/fd"))


def test_repeated_reads_of_a_directory_do_not_leak_descriptors(tmp_path):
    (tmp_path / "dir.json").mkdir()
    plugin = CustomCardsPlugin(tmp_path)
    plugin.status(NOW)
    before = open_descriptor_count()
    for step in range(1, 51):
        plugin.status(NOW + step * 20)
    assert open_descriptor_count() == before


def test_item_warning_repeats_after_the_file_is_deleted_and_returns(plugin, tmp_path, caplog):
    bad = card([{"name": 1, "status": "ok"}])
    write(tmp_path, "a.json", bad)
    with caplog.at_level(logging.WARNING):
        plugin.status(NOW)
        (tmp_path / "a.json").unlink()
        plugin.status(NOW + 16)
        write(tmp_path, "a.json", bad)
        plugin.status(NOW + 32)
    assert len([r for r in caplog.records if "item 0" in r.getMessage()]) == 2


def test_item_warning_repeats_after_the_item_becomes_valid_then_invalid(plugin, tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        write(tmp_path, "a.json", card([{"name": 1, "status": "ok"}]))
        plugin.status(NOW)
        write(tmp_path, "a.json", card([{"name": "fixed", "status": "ok"}]))
        plugin.status(NOW + 16)
        write(tmp_path, "a.json", card([{"name": 1, "status": "ok"}]))
        plugin.status(NOW + 32)
    assert len([r for r in caplog.records if "item 0" in r.getMessage()]) == 2


def test_directory_scan_failure_keeps_old_cards_and_reports_dot(tmp_path):
    directory = tmp_path / "cards"
    directory.mkdir()
    write(directory, "a.json", card())
    plugin = CustomCardsPlugin(directory)
    plugin.status(NOW)
    (directory / "a.json").unlink()
    directory.rmdir()
    result = plugin.status(NOW + 16)
    assert [c["file"] for c in result["cards"]] == ["a.json"]
    assert result["errors"] == [{"file": ".", "error": "FileNotFoundError"}]


def test_an_item_can_be_off_on_purpose(plugin, tmp_path):
    write(tmp_path, "a.json", card([{"name": "editor", "status": "off", "detail": "Off"}]))
    assert plugin.status(NOW)["cards"][0]["items"][0]["status"] == "off"
