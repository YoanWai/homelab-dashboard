from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from dashboard.alerts.rules import ThresholdRule


class AlertSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    silent: bool = True
    ntfy_url: str = "https://ntfy.sh"
    ntfy_topic_file: Path | None = None
    rules: list[ThresholdRule] | None = None
    containers_expected_running: list[str] = []

    @model_validator(mode="after")
    def require_topic_file_when_sending(self) -> "AlertSettings":
        if not self.silent and self.ntfy_topic_file is None:
            raise ValueError("alerts.ntfy_topic_file is required when alerts.silent is false")
        return self


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str
    db_path: Path
    proc_root: Path = Path("/proc")
    sys_root: Path = Path("/sys")
    disk_root: Path = Path("/")
    cgroup_root: Path = Path("/sys/fs/cgroup")
    docker_socket: Path | None = None
    flush_seconds: int = 10
    python_port: int = 8001
    plugins: list[str] = ["server"]
    alerts: AlertSettings | None = None

    @model_validator(mode="after")
    def require_containers_plugin_for_container_rules(self) -> "Settings":
        if self.alerts and self.alerts.containers_expected_running and "containers" not in self.plugins:
            raise ValueError("alerts.containers_expected_running requires the containers plugin")
        return self


def load_settings(path: Path) -> Settings:
    return Settings.model_validate(yaml.safe_load(path.read_text()))
