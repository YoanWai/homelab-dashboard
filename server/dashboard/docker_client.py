import http.client
import json
import socket
from pathlib import Path

from pydantic import BaseModel

COMPOSE_PROJECT_LABEL = "com.docker.compose.project"
LIST_PATH = "/containers/json?all=1"


class DockerUnavailable(Exception):
    pass


class ContainerInfo(BaseModel):
    id: str
    name: str
    image: str
    state: str
    status: str
    project: str | None
    created: float
    network_mode: str


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: Path, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self._socket_path))


def list_containers(socket_path: Path, timeout: float = 5.0) -> list[ContainerInfo]:
    connection = _UnixHTTPConnection(socket_path, timeout)
    try:
        connection.request("GET", LIST_PATH)
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            raise DockerUnavailable(f"docker answered HTTP {response.status}")
        raw_containers = json.loads(body)
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
        raise DockerUnavailable(f"docker socket {socket_path}: {error!r}") from error
    finally:
        connection.close()
    return [
        ContainerInfo(
            id=raw["Id"],
            name=raw["Names"][0].removeprefix("/"),
            image=raw["Image"],
            state=raw["State"],
            status=raw["Status"],
            project=(raw.get("Labels") or {}).get(COMPOSE_PROJECT_LABEL),
            created=raw["Created"],
            network_mode=raw["HostConfig"]["NetworkMode"],
        )
        for raw in raw_containers
    ]
