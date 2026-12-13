import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from dashboard.alerts.channels import ChannelError, NtfyChannel


@pytest.fixture
def ntfy_server():
    received = []

    class Handler(BaseHTTPRequestHandler):
        status = 200

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, dict(self.headers), body))
            self.send_response(Handler.status)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", received, Handler
    server.shutdown()
    server.server_close()


@pytest.fixture
def topic_file(tmp_path):
    path = tmp_path / "topic"
    path.write_text("secret-topic\n")
    return path


def test_send_posts_to_topic_with_headers(ntfy_server, topic_file):
    url, received, _ = ntfy_server
    NtfyChannel(url, topic_file).send("host: warning", "Disk 90%", 3, "warning")
    path, headers, body = received[0]
    assert path == "/secret-topic"
    assert headers["Title"] == "host: warning"
    assert headers["Priority"] == "3"
    assert headers["Tags"] == "warning"
    assert body == b"Disk 90%"


def test_token_file_adds_bearer_header(ntfy_server, topic_file, tmp_path):
    url, received, _ = ntfy_server
    token_file = tmp_path / "token"
    token_file.write_text("tk_secret\n")
    NtfyChannel(url, topic_file, token_file).send("t", "m", 3, "warning")
    NtfyChannel(url, topic_file).send("t", "m", 3, "warning")
    assert received[0][1]["Authorization"] == "Bearer tk_secret"
    assert "Authorization" not in received[1][1]


def test_topic_read_once(ntfy_server, topic_file):
    url, received, _ = ntfy_server
    channel = NtfyChannel(url, topic_file)
    topic_file.write_text("other")
    channel.send("t", "m", 3, "warning")
    assert received[0][0] == "/secret-topic"


def test_missing_topic_file_fails_at_construction(tmp_path):
    with pytest.raises(FileNotFoundError):
        NtfyChannel("http://127.0.0.1:1", tmp_path / "absent")


def test_http_error_raises_channel_error_without_topic(ntfy_server, topic_file):
    url, _, handler = ntfy_server
    handler.status = 500
    with pytest.raises(ChannelError) as error:
        NtfyChannel(url, topic_file).send("t", "m", 3, "warning")
    assert "secret-topic" not in str(error.value)
    assert "500" in str(error.value)


def test_unreachable_raises_channel_error(topic_file):
    with pytest.raises(ChannelError) as error:
        NtfyChannel("http://127.0.0.1:1", topic_file).send("t", "m", 3, "warning")
    assert "secret-topic" not in str(error.value)


@pytest.mark.parametrize("url", ["no-scheme.example", "http://", "http://[bad"])
def test_bad_url_raises_channel_error_without_topic(url, topic_file, caplog):
    with caplog.at_level(logging.DEBUG), pytest.raises(ChannelError) as error:
        NtfyChannel(url, topic_file).send("t", "m", 3, "warning")
    assert "secret-topic" not in str(error.value)
    assert "secret-topic" not in caplog.text
