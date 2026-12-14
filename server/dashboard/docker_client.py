import http.client
import json
import socket
from pathlib import Path

from pydantic import BaseModel, Field

COMPOSE_PROJECT_LABEL = "com.docker.compose.project"
LIST_PATH = "/containers/json?all=1"


class DockerUnavailable(Exception):
    pass


class PortBinding(BaseModel):
    private: int
    public: int
    ip: str
    type: str


class ContainerInfo(BaseModel):
    id: str
    name: str
    image: str
    state: str
    status: str
    project: str | None
    created: float
    network_mode: str
    ports: list[PortBinding] = []
    labels: dict[str, str] = Field(default={}, exclude=True)


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: Path, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self._socket_path))


def _published_ports(raw_ports: list[dict]) -> list[PortBinding]:
    ports: dict[tuple[int, int, str], PortBinding] = {}
    for raw in raw_ports:
        if "PublicPort" not in raw:
            continue
        key = (raw["PublicPort"], raw["PrivatePort"], raw["Type"])
        ports.setdefault(key, PortBinding(private=raw["PrivatePort"], public=raw["PublicPort"], ip=raw.get("IP", ""), type=raw["Type"]))
    return list(ports.values())


def list_containers(socket_path: Path, timeout: float = 5.0, port_label: str | None = None) -> list[ContainerInfo]:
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
            ports=_published_ports(raw.get("Ports") or []),
            labels={} if port_label is None else {k: v for k, v in (raw.get("Labels") or {}).items() if k == port_label},
            created=raw["Created"],
            network_mode=raw["HostConfig"]["NetworkMode"],
        )
        for raw in raw_containers
    ]
