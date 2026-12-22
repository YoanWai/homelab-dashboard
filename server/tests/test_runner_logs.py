import asyncio
import socketserver
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dashboard.app import create_app
from dashboard.auth import SESSION_COOKIE, hash_password
from dashboard.runner_logs import relay
from dashboard.settings import AuthSettings, Settings

SITE = {"x-forwarded-host": "dash.example.com"}
LOCAL = {"x-forwarded-host": "127.0.0.1:7110"}
SAME_ORIGIN = {**SITE, "origin": "https://dash.example.com"}
PASSWORD = "correct horse battery"
STATUS = b'event: status\ndata: {"state": "streaming", "slot": "wainmann-1", "file": "a_b_1.log"}\n\n'
LOG = b'event: log\ndata: {"text": "hello\\n"}\n\n'


class FakeHelper(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path: Path):
        self.requests: list[str] = []
        super().__init__(str(path), FakeHandler)


class FakeHandler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline().decode()
        while self.rfile.readline() not in (b"\r\n", b""):
            pass
        self.server.requests.append(line.strip())
        if "/logs/nobody-1 " in line:
            self.wfile.write(b'HTTP/1.1 404 Not Found\r\nContent-Length: 30\r\n\r\n{"detail": "unknown runner slot"}')
            return
        self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n" + STATUS + LOG)


@pytest.fixture
def helper(tmp_path):
    server = FakeHelper(tmp_path / "logs.sock")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def build_client(tmp_path, socket_path: Path):
    hash_file = tmp_path / "hash"
    hash_file.write_text(hash_password(PASSWORD) + "\n")
    settings = Settings(
        host="test-host",
        db_path=tmp_path / "d.db",
        runner_logs_socket=socket_path,
        auth=AuthSettings(password_hash_file=hash_file, guest_hosts=["127.0.0.1:7110"]),
    )
    return TestClient(create_app(settings, []))


@pytest.fixture
def client(tmp_path, helper):
    with build_client(tmp_path, tmp_path / "logs.sock") as client:
        yield client


def signed_in(client) -> dict[str, str]:
    response = client.post("/api/login", json={"password": PASSWORD}, headers=SAME_ORIGIN)
    token = response.headers["set-cookie"].split("=", 1)[1].split(";")[0]
    client.cookies.clear()
    return {**SITE, "cookie": f"{SESSION_COOKIE}={token}"}


def test_signed_out_viewers_get_no_logs(client, helper):
    assert client.get("/api/ci/runners/wainmann-1/logs", headers=SITE).status_code == 401
    assert client.get("/api/ci/runners/wainmann-1/logs").status_code == 401
    assert helper.requests == []


def test_guests_get_no_logs(client, helper):
    response = client.get("/api/ci/runners/wainmann-1/logs", headers=LOCAL)
    assert response.status_code == 401
    assert response.json() == {"detail": "sign in to view live runner logs"}
    assert helper.requests == []


def test_without_auth_everyone_is_a_guest(tmp_path, helper):
    settings = Settings(host="test-host", db_path=tmp_path / "d.db", runner_logs_socket=tmp_path / "logs.sock")
    with TestClient(create_app(settings, [])) as client:
        assert client.get("/api/ci/runners/wainmann-1/logs").status_code == 401
    assert helper.requests == []


@pytest.mark.parametrize("slot", ["Wainmann-1", "wainmann_1", "-wainmann", "a" * 41, "..", "%2e%2e%2fetc"])
def test_bad_slots_are_refused(client, helper, slot):
    assert client.get(f"/api/ci/runners/{slot}/logs", headers=signed_in(client)).status_code in (400, 404)
    assert helper.requests == []


def test_unknown_slot_is_not_found(client, helper):
    response = client.get("/api/ci/runners/nobody-1/logs", headers=signed_in(client))
    assert response.status_code == 404
    assert helper.requests == ["GET /logs/nobody-1 HTTP/1.1"]


def test_stream_is_relayed(client, helper):
    with client.stream("GET", "/api/ci/runners/wainmann-1/logs", headers=signed_in(client)) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache, no-transform"
        assert response.headers["x-accel-buffering"] == "no"
        body = b"".join(response.iter_bytes())
    assert body == STATUS + LOG
    assert helper.requests == ["GET /logs/wainmann-1 HTTP/1.1"]


def test_missing_helper_is_unavailable(tmp_path):
    with build_client(tmp_path, tmp_path / "missing.sock") as client:
        response = client.get("/api/ci/runners/wainmann-1/logs", headers=signed_in(client))
    assert response.status_code == 503
    assert "not available" in response.json()["detail"]


async def test_relay_closes_the_helper_stream_when_the_viewer_leaves(tmp_path):
    closed = asyncio.Event()

    async def serve(reader, writer):
        writer.write(STATUS)
        await writer.drain()
        await reader.read()  # EOF once the dashboard lets go
        closed.set()
        writer.close()

    server = await asyncio.start_unix_server(serve, path=str(tmp_path / "s.sock"))
    async with server:
        reader, writer = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
        stream = relay(reader, writer, 60)
        assert await anext(stream) == STATUS
        await stream.aclose()
        await asyncio.wait_for(closed.wait(), 2)


async def test_relay_ends_at_the_time_cap(tmp_path):
    async def serve(reader, writer):
        await reader.read()
        writer.close()

    server = await asyncio.start_unix_server(serve, path=str(tmp_path / "s.sock"))
    async with server:
        reader, writer = await asyncio.open_unix_connection(str(tmp_path / "s.sock"))
        chunks = [chunk async for chunk in relay(reader, writer, 0.2)]
    assert chunks == []
    assert writer.is_closing()
