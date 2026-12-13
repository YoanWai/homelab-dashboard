import http.client
import ssl
import urllib.error
import urllib.request
from pathlib import Path

REQUEST_TIMEOUT_SECONDS = 10
TLS_CONTEXT = ssl.create_default_context()


class ChannelError(Exception):
    pass


class NtfyChannel:
    def __init__(self, url: str, topic_file: Path, token_file: Path | None = None):
        self._url = url.rstrip("/")
        self._topic = topic_file.read_text().strip()
        self._headers = {} if token_file is None else {"Authorization": f"Bearer {token_file.read_text().strip()}"}

    def send(self, title: str, message: str, priority: int, tags: str) -> None:
        try:
            request = urllib.request.Request(
                f"{self._url}/{self._topic}",
                data=message.encode(),
                headers={**self._headers, "Title": title, "Priority": str(priority), "Tags": tags},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS, context=TLS_CONTEXT):
                pass
        except urllib.error.HTTPError as error:
            raise ChannelError(f"ntfy answered HTTP {error.code}") from None
        except (ValueError, http.client.HTTPException, OSError) as error:
            raise ChannelError(f"ntfy request failed: {type(error).__name__}") from None
