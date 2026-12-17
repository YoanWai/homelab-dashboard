import http.server
import socketserver
import tempfile
import threading
import time
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard import actions
from dashboard.app import create_app
from dashboard.auth import SESSION_COOKIE, hash_password
from dashboard.plugins.base import CardSpec
from dashboard.settings import ActionSettings, AuthSettings, Settings
from dashboard.storage import Store

SITE = {"x-forwarded-host": "dash.example.com", "origin": "https://dash.example.com"}
GUEST = {"x-forwarded-host": "localhost:1", "origin": "http://localhost:1"}
RESULT = {
    "job_id": "1", "runner_id": "r", "run_id": 7, "attempt": 1, "job": "t", "finished_at": 0.0, "runner": "r", "scope": "s",
    "conclusion": "failure", "duration_seconds": 1.0, "repo": "acme/app", "workflow": "ci", "branch": "b", "pr": 0, "sha": "",
    "title": "", "url": "", "actor": "",
}


class Server(socketserver.ThreadingUnixStreamServer):
    status = 204
    body = b""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.seen.append(self.path)
        self.send_response(self.server.status)
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def address_string(self):
        return "unix"

    def log_message(self, *args):
        pass


@pytest.fixture
def docker():
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        server = Server(f"{folder}/d.sock", Handler)
        server.seen = []
        server.path = Path(folder) / "d.sock"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()
        server.server_close()


class CountingContainers:
    name = "containers"
    every_seconds = 3600
    card = CardSpec(plugin="containers", type="containers", title="Containers", series=[])
    collected = 0

    def collect(self, now):
        self.collected += 1
        return []


@pytest.fixture
def containers():
    return CountingContainers()


@pytest.fixture
def client(tmp_path, docker, containers):
    (tmp_path / "hash").write_text(hash_password("a long password"))
    (tmp_path / "token").write_text("github-secret\n")
    store = Store(tmp_path / "d.db")
    store.ci_results_add([{**RESULT, "finished_at": time.time()}], time.time(), 86400)
    settings = Settings(
        host="h",
        db_path=tmp_path / "d.db",
        auth=AuthSettings(password_hash_file=tmp_path / "hash", guest_hosts=["localhost:1"]),
        actions=ActionSettings(docker_socket=docker.path, containers=["web-1"], github_token_files={"Acme": tmp_path / "token"}),
    )
    with TestClient(create_app(settings, [containers], store)) as client:
        token = client.post("/api/login", json={"password": "a long password"}, headers=SITE).cookies[SESSION_COOKIE]
        client.cookies.clear()
        client.signed_in = {**SITE, "cookie": f"{SESSION_COOKIE}={token}"}
        yield client


def test_the_container_list_is_read_again_after_an_action(client, containers):
    before = containers.collected
    client.post("/api/containers/web-1/stop", headers=client.signed_in)
    assert containers.collected == before + 1


def test_listed_container_is_restarted_and_logged(client, docker):
    assert client.post("/api/containers/web-1/restart", headers=client.signed_in).json() == {"ok": True}
    assert docker.seen == ["/containers/web-1/restart?t=10"]
    status = client.get("/api/actions", headers=client.signed_in).json()
    assert status["containers"] == ["web-1"] and status["ci_owners"] == ["acme"]
    entry = status["recent"][0]
    assert (entry["user"], entry["action"], entry["target"], entry["result"]) == ("owner", "restart", "web-1", "ok")


def test_docker_failure_is_shown_and_logged(client, docker):
    docker.status, docker.body = 500, b'{"message": "port in use"}'
    response = client.post("/api/containers/web-1/start", headers=client.signed_in)
    assert (response.status_code, response.json()["detail"]) == (502, "Docker answered 500: port in use")
    assert client.get("/api/actions", headers=client.signed_in).json()["recent"][0]["result"] == "failed: Docker answered 500: port in use"


@pytest.mark.parametrize("path", ["/api/containers/db-1/restart", "/api/containers/web-1%2Fx/restart", "/api/containers/web-1/kill"])
def test_anything_off_the_list_is_refused(client, docker, path):
    assert client.post(path, headers=client.signed_in).status_code in (403, 404, 422)
    assert docker.seen == []


def test_guests_and_other_sites_cannot_act(client, docker):
    assert client.post("/api/containers/web-1/stop", headers=GUEST).status_code == 403
    assert client.post("/api/containers/web-1/stop", headers=SITE).status_code == 401
    assert client.post("/api/containers/web-1/stop", headers={**client.signed_in, "origin": "https://evil.example"}).status_code == 403
    assert docker.seen == []
    assert client.get("/api/actions", headers=GUEST).json() == {"containers": [], "ci_owners": [], "recent": []}


def test_ci_rerun_calls_github_for_known_runs_only(client, monkeypatch):
    calls = []

    class Answer:
        __enter__ = lambda self: self
        __exit__ = lambda self, *args: None

    monkeypatch.setattr(actions.urllib.request, "urlopen", lambda request, timeout: calls.append(request) or Answer())
    post = lambda run, repo, verb="rerun-failed": client.post(f"/api/ci/runs/{run}/{verb}", json={"repo": repo}, headers=client.signed_in)
    assert post(7, "acme/app").status_code == 200
    assert calls[0].full_url == "https://api.github.com/repos/acme/app/actions/runs/7/rerun-failed-jobs"
    assert calls[0].get_method() == "POST" and calls[0].get_header("Authorization") == "Bearer github-secret"
    assert post(8, "acme/app").status_code == 404
    assert post(7, "acme/other").status_code == 404
    assert post(7, "other/app").status_code == 403
    assert post(7, "acme/../x").status_code == 422
    assert post(7, "acme/app", "delete").status_code == 422
    assert len(calls) == 1


def test_github_refusal_is_shown_without_the_token(client, monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "no", {}, None)

    monkeypatch.setattr(actions.urllib.request, "urlopen", refuse)
    response = client.post("/api/ci/runs/7/cancel", json={"repo": "acme/app"}, headers=client.signed_in)
    assert response.status_code == 502 and "github-secret" not in response.text and "403" in response.text


def test_actions_need_a_login(tmp_path):
    with pytest.raises(ValidationError):
        Settings(host="h", db_path=tmp_path / "d", actions=ActionSettings())
    with pytest.raises(ValidationError):
        ActionSettings(containers=["a"])
