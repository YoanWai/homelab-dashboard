import re
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from dashboard.alerts.rules import Severity, ThresholdRule

HEARTBEAT_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
ENVIRONMENT_NAME = r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$"
EXEC_NAME = r"^[a-z0-9_-]{1,40}$"
CONTAINER_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"


class HeartbeatSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    period_seconds: int = Field(gt=0)
    grace_seconds: int = Field(ge=0)
    severity: Severity = "warning"

    @field_validator("name")
    @classmethod
    def validate_name(cls, name: str) -> str:
        if not HEARTBEAT_NAME.fullmatch(name):
            raise ValueError("heartbeat name must match [A-Za-z0-9_.-]{1,64}")
        return name


class AlertSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    silent: bool = True
    ntfy_url: str = "https://ntfy.sh"
    ntfy_topic_file: Path | None = None
    ntfy_token_file: Path | None = None
    rules: list[ThresholdRule] | None = None
    containers_expected_running: list[str] = []

    @model_validator(mode="after")
    def validate_url_and_rules(self) -> "AlertSettings":
        parsed = urlparse(self.ntfy_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("alerts.ntfy_url must be an http(s) URL with a host")
        keys = [rule.key for rule in self.rules or []]
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"duplicate alert rule keys: {', '.join(duplicates)}")
        return self

    @model_validator(mode="after")
    def require_topic_file_when_sending(self) -> "AlertSettings":
        if not self.silent and self.ntfy_topic_file is None:
            raise ValueError("alerts.ntfy_topic_file is required when alerts.silent is false")
        return self


class CloudflareAccessSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_domain: str = Field(pattern=r"^[a-z0-9-]+\.cloudflareaccess\.com$")
    audience: str = Field(min_length=1)
    emails: list[str] = Field(min_length=1)


class AuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cloudflare_access: CloudflareAccessSettings | None = None
    password_hash_file: Path | None = None
    guest_hosts: list[str] = []

    @model_validator(mode="after")
    def require_a_login(self) -> "AuthSettings":
        if self.cloudflare_access is None and self.password_hash_file is None:
            raise ValueError("auth needs cloudflare_access or password_hash_file")
        return self


class ExecPluginSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=EXEC_NAME)
    command: list[str] = Field(min_length=1)
    every_seconds: int = Field(default=60, ge=5)
    timeout_seconds: int = Field(default=10, gt=0, le=300)
    metrics: list[Annotated[str, Field(pattern=EXEC_NAME)]] = Field(default=[], max_length=10)


class EnvironmentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=ENVIRONMENT_NAME)
    containers: list[str] = Field(min_length=1)


class JobSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=EXEC_NAME)
    label: str = Field(min_length=1, max_length=40)
    card: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.json$")


class ActionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    docker_socket: Path | None = None
    containers: list[Annotated[str, Field(pattern=CONTAINER_NAME)]] = []
    environments: list[EnvironmentSettings] = []
    jobs_dir: Path | None = None
    jobs: list[JobSettings] = []
    github_token_files: dict[str, Path] = {}

    @model_validator(mode="after")
    def require_socket_for_containers(self) -> "ActionSettings":
        if self.containers and self.docker_socket is None:
            raise ValueError("actions.containers requires actions.docker_socket")
        return self

    @model_validator(mode="after")
    def check_jobs(self) -> "ActionSettings":
        if self.jobs and self.jobs_dir is None:
            raise ValueError("actions.jobs requires actions.jobs_dir")
        names = [job.name for job in self.jobs]
        if len(names) != len(set(names)):
            raise ValueError("actions.jobs names must be unique")
        return self

    @model_validator(mode="after")
    def check_environments(self) -> "ActionSettings":
        names = [environment.name for environment in self.environments]
        if len(names) != len(set(names)):
            raise ValueError("actions.environments names must be unique")
        unlisted = sorted({name for item in self.environments for name in item.containers} - set(self.containers))
        if unlisted:
            raise ValueError(f"actions.environments uses containers missing from actions.containers: {', '.join(unlisted)}")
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
    exec_plugins: list[ExecPluginSettings] = Field(default=[], max_length=20)
    actions: ActionSettings | None = None
    auth: AuthSettings | None = None
    alerts: AlertSettings | None = None
    heartbeats: list[HeartbeatSpec] = []
    checks_file: Path | None = None
    checks_max_age_seconds: int = Field(default=600, gt=0)
    cards_dir: Path | None = None
    containers_port_label: str | None = None
    container_descriptions_file: Path | None = None
    ci_snapshot_file: Path | None = None
    ci_history_days: int = Field(default=90, gt=0)
    runner_logs_socket: Path | None = Path("/logs-socket/logs.sock")
    watch_ping_url_file: Path | None = None
    watch_ping_seconds: int = Field(default=60, gt=0)

    @model_validator(mode="after")
    def reject_duplicate_heartbeats(self) -> "Settings":
        names = [spec.name for spec in self.heartbeats]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"duplicate heartbeat names: {', '.join(duplicates)}")
        return self

    @model_validator(mode="after")
    def require_containers_plugin_for_container_rules(self) -> "Settings":
        if self.alerts and self.alerts.containers_expected_running and "containers" not in self.plugins:
            raise ValueError("alerts.containers_expected_running requires the containers plugin")
        return self

    @field_validator("auth", mode="before")
    @classmethod
    def reject_empty_auth(cls, auth):
        if auth is None:
            raise ValueError("auth is empty, fill it in or remove the key")
        return auth

    @model_validator(mode="after")
    def require_login_for_actions(self) -> "Settings":
        if self.actions is not None and self.auth is None:
            raise ValueError("actions require auth, so every action has a signed-in user")
        return self

    @model_validator(mode="after")
    def reject_duplicate_exec_plugins(self) -> "Settings":
        names = [plugin.name for plugin in self.exec_plugins]
        if len(names) != len(set(names)):
            raise ValueError("exec_plugins names must be unique")
        return self


def load_settings(path: Path) -> Settings:
    return Settings.model_validate(yaml.safe_load(path.read_text()))
