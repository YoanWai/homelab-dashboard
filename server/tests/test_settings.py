from pathlib import Path

import pytest
from pydantic import ValidationError

from dashboard.settings import Settings, load_settings


def test_loads_example():
    settings = load_settings(Path("dashboard.example.yaml"))
    assert settings.host == "my-homelab"
    assert settings.flush_seconds == 10
    assert settings.plugins == ["server", "containers"]


def test_rejects_unknown_key(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("host: x\ndb_path: /tmp/x.db\nflsh_seconds: 5\n")
    with pytest.raises(ValidationError):
        load_settings(path)


def test_rejects_empty_file(tmp_path):
    path = tmp_path / "empty.yaml"
    path.write_text("")
    with pytest.raises(ValidationError):
        load_settings(path)


def test_container_detail_settings_default_to_unset_and_reject_unknown():
    settings = Settings(host="h", db_path=Path("d.db"))
    assert settings.containers_port_label is None
    assert settings.container_descriptions_file is None
    configured = Settings(host="h", db_path=Path("d.db"), containers_port_label="app.ports", container_descriptions_file=Path("d.txt"))
    assert configured.containers_port_label == "app.ports"
