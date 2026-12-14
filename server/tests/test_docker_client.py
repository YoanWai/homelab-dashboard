import json
import shutil
import socketserver
import tempfile
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from dashboard.docker_client import DockerUnavailable, list_containers

SAMPLE = Path(__file__).parent / "fixtures" / "containers" / "containers_json.json"


class FakeDocker(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, socket_path: Path, status: int, body: bytes):
        self.requests: list[str] = []
        self.status = status
        self.body = body
        super().__init__(str(socket_path), FakeDockerHandler)


class FakeDockerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(f"GET {self.path}")
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


@pytest.fixture
def short_dir():
    directory = Path(tempfile.mkdtemp(prefix="dd"))
    yield directory
    shutil.rmtree(directory)


@pytest.fixture
def serve_docker(short_dir):
    servers = []

    def start(status: int = 200, body: bytes | None = None) -> tuple[Path, FakeDocker]:
        socket_path = short_dir / "d.sock"
        server = FakeDocker(socket_path, status, SAMPLE.read_bytes() if body is None else body)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return socket_path, server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_parses_captured_sample_and_sends_only_the_list_request(serve_docker):
    socket_path, server = serve_docker()
    containers = list_containers(socket_path)
    assert server.requests == ["GET /containers/json?all=1"]
    assert [c.name for c in containers] == ["demo-web.1", "demo.db", "demo-job"]
    web = containers[0]
    assert web.id.startswith("1f0c5a7d")
    assert web.image == "nginx:1.27"
    assert web.state == "running"
    assert web.status == "Up 3 hours"
    assert web.project == "demo"
    assert web.created == 1765500000
    assert web.network_mode == "demo_default"
    assert containers[2].state == "exited"


def test_project_is_none_without_compose_label(serve_docker):
    sample = json.loads(SAMPLE.read_text())
    sample[0]["Labels"] = {}
    socket_path, _ = serve_docker(body=json.dumps(sample).encode())
    assert list_containers(socket_path)[0].project is None


def test_missing_socket_raises_docker_unavailable(short_dir):
    with pytest.raises(DockerUnavailable):
        list_containers(short_dir / "absent.sock")


def test_non_200_raises_docker_unavailable(serve_docker):
    socket_path, _ = serve_docker(status=403, body=b'{"message": "forbidden"}')
    with pytest.raises(DockerUnavailable, match="403"):
        list_containers(socket_path)


def test_invalid_json_raises_docker_unavailable(serve_docker):
    socket_path, _ = serve_docker(body=b"not json")
    with pytest.raises(DockerUnavailable):
        list_containers(socket_path)


def test_ports_collapse_ipv6_duplicates_and_skip_unpublished(serve_docker):
    sample = json.loads(SAMPLE.read_text())
    sample[0]["Ports"] = [
        {"IP": "0.0.0.0", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},
        {"IP": "::", "PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"},
        {"IP": "127.0.0.1", "PrivatePort": 53, "PublicPort": 5353, "Type": "udp"},
        {"PrivatePort": 443, "Type": "tcp"},
    ]
    socket_path, _ = serve_docker(body=json.dumps(sample).encode())
    web = list_containers(socket_path)[0]
    assert [port.model_dump() for port in web.ports] == [
        {"private": 80, "public": 8080, "ip": "0.0.0.0", "type": "tcp"},
        {"private": 53, "public": 5353, "ip": "127.0.0.1", "type": "udp"},
    ]




def test_port_without_ip_is_kept_and_only_the_port_label_is_retained(serve_docker):
    sample = json.loads(SAMPLE.read_text())
    sample[0]["Ports"] = [{"PrivatePort": 80, "PublicPort": 8080, "Type": "tcp"}]
    sample[0]["Labels"] = {"app.ports": "3000", "secret.token": "hunter2", "com.docker.compose.project": "demo"}
    socket_path, _ = serve_docker(body=json.dumps(sample).encode())
    web = list_containers(socket_path, port_label="app.ports")[0]
    assert web.ports[0].ip == ""
    assert web.labels == {"app.ports": "3000"}
    assert web.project == "demo"
    assert "labels" not in web.model_dump()
    assert list_containers(socket_path)[0].labels == {}
