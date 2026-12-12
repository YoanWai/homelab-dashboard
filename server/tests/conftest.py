import shutil
from pathlib import Path

import pytest

from dashboard.plugins.server import ServerPlugin
from dashboard.settings import Settings

HOST_FIXTURES = Path(__file__).parent / "fixtures" / "host"


def roots_for(snapshot: str, base: Path = HOST_FIXTURES) -> tuple[Path, Path, Path]:
    return base / snapshot / "proc", base / snapshot / "sys", base


class SwitchingServerPlugin(ServerPlugin):
    def __init__(self, tmp_root: Path):
        self.tmp_root = tmp_root
        self._copy_snapshot("a")
        super().__init__(tmp_root / "proc", tmp_root / "sys", tmp_root)

    def _copy_snapshot(self, snapshot: str) -> None:
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.copytree(HOST_FIXTURES / snapshot, self.tmp_root)

    def switch_to_b(self) -> None:
        self._copy_snapshot("b")

    def switch_to_reset(self) -> None:
        self._copy_snapshot("counter_reset")


@pytest.fixture
def host_a():
    return roots_for("a")


@pytest.fixture
def host_no_sensors():
    return roots_for("no_sensors")


@pytest.fixture
def plugin_switching_a_to_b(tmp_path):
    return SwitchingServerPlugin(tmp_path / "host")


@pytest.fixture
def plugin_switching_a_to_reset(tmp_path):
    return SwitchingServerPlugin(tmp_path / "host")


@pytest.fixture
def make_settings(tmp_path):
    def build(**overrides):
        return Settings(host="test", db_path=tmp_path / "d.db", **overrides)

    return build
