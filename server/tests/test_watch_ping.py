import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from dashboard.settings import Settings
from dashboard.watch_ping import WatchPinger


class Receiver:
    def __init__(self, status: int = 204):
        self.status = status
        self.requests: list[tuple[str, str]] = []
        self.user_agents: list[str | None] = []
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                receiver.requests.append((self.command, self.path))
                receiver.user_agents.append(self.headers.get("User-Agent"))
                self.send_response(receiver.status)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/ping/secret-token"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def receiver():
    instance = Receiver()
    yield instance
    instance.close()


def write_url(tmp_path, url):
    path = tmp_path / "watch_url"
    path.write_text(url + "\n")
    return path


def test_ping_posts_to_url_from_file(tmp_path, receiver):
    pinger = WatchPinger(write_url(tmp_path, receiver.url))
    pinger.ping(100.0)
    assert receiver.requests == [("POST", "/ping/secret-token")]
    assert pinger.status() == {"configured": True, "last_ok": 100.0, "last_error": None}


def test_ping_sends_its_own_user_agent(tmp_path, receiver):
    WatchPinger(write_url(tmp_path, receiver.url)).ping(100.0)
    assert receiver.user_agents == ["homelab-dashboard"]


def test_failure_warns_once_per_streak_and_logs_recovery_without_url(tmp_path, receiver, caplog):
    path = write_url(tmp_path, receiver.url)
    pinger = WatchPinger(path)
    receiver.status = 500
    with caplog.at_level(logging.INFO):
        pinger.ping(100.0)
        pinger.ping(160.0)
        receiver.status = 204
        pinger.ping(220.0)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(warnings) == 1
    assert "HTTPError" in warnings[0].getMessage()
    assert len(infos) == 1
    assert all("secret-token" not in r.getMessage() and "127.0.0.1" not in r.getMessage() for r in caplog.records)
    assert pinger.status() == {"configured": True, "last_ok": 220.0, "last_error": None}


def test_failure_exposes_error_type_only(tmp_path, receiver):
    receiver.status = 500
    pinger = WatchPinger(write_url(tmp_path, receiver.url))
    pinger.ping(100.0)
    assert pinger.status() == {"configured": True, "last_ok": None, "last_error": "HTTPError"}


def test_unreadable_url_file_is_reported_not_raised(tmp_path):
    pinger = WatchPinger(tmp_path / "missing")
    pinger.ping(100.0)
    assert pinger.status()["last_error"] == "FileNotFoundError"


def test_unconfigured_status():
    assert WatchPinger.unconfigured_status() == {"configured": False, "last_ok": None, "last_error": None}


def test_settings_defaults():
    settings = Settings(host="x", db_path="/tmp/x.db")
    assert settings.watch_ping_url_file is None
    assert settings.watch_ping_seconds == 60


def test_alerts_endpoint_reports_watch_and_scheduler_pings(tmp_path, receiver):
    from fastapi.testclient import TestClient

    from dashboard.app import create_app
    from dashboard.settings import AlertSettings
    from dashboard.storage import Store

    settings = Settings(
        host="box",
        db_path=tmp_path / "d.db",
        alerts=AlertSettings(rules=[]),
        watch_ping_url_file=write_url(tmp_path, receiver.url),
    )
    with TestClient(create_app(settings, [], Store(tmp_path / "d.db"))) as client:
        for _ in range(50):
            watch = client.get("/api/alerts").json()["watch"]
            if watch["last_ok"] is not None:
                break
            threading.Event().wait(0.05)
    assert watch["configured"] is True
    assert watch["last_error"] is None
    assert receiver.requests == [("POST", "/ping/secret-token")]


def test_raising_watch_ping_does_not_stop_other_loops(tmp_path):
    import asyncio

    from dashboard.live import Hub
    from dashboard.scheduler import run_scheduler
    from dashboard.storage import Store

    class Counting:
        name = "counting"
        every_seconds = 0.05
        runs = 0

        def collect(self, now):
            Counting.runs += 1
            return []

    class RaisingPinger(WatchPinger):
        attempts = 0

        def ping(self, now):
            RaisingPinger.attempts += 1
            raise RuntimeError("boom")

    pinger = RaisingPinger(tmp_path / "missing")

    async def run():
        stop = asyncio.Event()
        task = asyncio.create_task(
            run_scheduler([Counting()], Store(tmp_path / "d.db"), Hub(), 60, stop, watch=pinger, watch_seconds=1)
        )
        await asyncio.sleep(0.4)
        stop.set()
        await task

    asyncio.run(run())
    assert Counting.runs >= 3
    assert RaisingPinger.attempts >= 1
