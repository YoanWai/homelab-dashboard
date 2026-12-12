from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict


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


def load_settings(path: Path) -> Settings:
    return Settings.model_validate(yaml.safe_load(path.read_text()))
