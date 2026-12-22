"""Relays a runner's live job log from the host helper (homelab-dashboard-logs) to the browser.

The helper listens on a Unix socket mounted read-only into the container, keeps its own list of runner
slots and answers GET /logs/<slot> with Server-Sent Events. This module only opens that stream and copies
it through, so a viewer costs nothing once the browser closes the stream.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path

SLOT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CONNECT_SECONDS = 5
READ_BYTES = 64 * 1024


class RunnerLogsError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


async def open_runner_log(socket_path: Path, slot: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connects and checks the helper's answer. Raises RunnerLogsError with the status to give the browser."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(socket_path)), CONNECT_SECONDS)
    except (OSError, TimeoutError) as error:
        raise RunnerLogsError(503, "live runner logs are not available on this server") from error
    try:
        writer.write(f"GET /logs/{slot} HTTP/1.1\r\nHost: homelab-dashboard-logs\r\n\r\n".encode())
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), CONNECT_SECONDS)
        parts = head.split(b"\r\n", 1)[0].split(b" ", 2)
        status = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        if status == 200:
            return reader, writer
        body = await asyncio.wait_for(reader.read(4096), CONNECT_SECONDS)
    except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
        writer.close()
        raise RunnerLogsError(503, "live runner logs are not available on this server") from error
    writer.close()
    if status == 404:
        raise RunnerLogsError(404, "unknown runner")
    detail = _detail(body) or "live runner logs are not available on this server"
    raise RunnerLogsError(503, detail)


async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, max_seconds: float) -> AsyncIterator[bytes]:
    """Yields the helper's bytes until it ends, the time cap passes, or the browser leaves (the task is cancelled)."""
    loop = asyncio.get_running_loop()
    ends_at = loop.time() + max_seconds
    try:
        while (left := ends_at - loop.time()) > 0:
            try:
                chunk = await asyncio.wait_for(reader.read(READ_BYTES), left)
            except TimeoutError:
                break
            if not chunk:
                break
            yield chunk
    finally:
        writer.close()


def _detail(body: bytes) -> str | None:
    try:
        detail = json.loads(body).get("detail")
    except (ValueError, AttributeError):
        return None
    return detail if isinstance(detail, str) else None
