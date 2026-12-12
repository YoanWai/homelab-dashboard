import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from dashboard.live import Hub
from dashboard.plugins import build_plugins
from dashboard.plugins.base import CardSpec, Plugin
from dashboard.scheduler import run_scheduler
from dashboard.settings import Settings
from dashboard.storage import Store

KEEPALIVE_SECONDS = 15


async def event_stream(hub: Hub, keepalive_seconds: float = KEEPALIVE_SECONDS) -> AsyncIterator[str]:
    queue = hub.subscribe()
    try:
        while True:
            try:
                points = await asyncio.wait_for(queue.get(), keepalive_seconds)
            except TimeoutError:
                yield ": keepalive\n\n"
                continue
            rows = [[point.series, point.ts, point.value] for point in points]
            yield f"event: points\ndata: {json.dumps(rows)}\n\n"
    finally:
        hub.unsubscribe(queue)


def create_app(
    settings: Settings,
    plugins: list[Plugin] | None = None,
    store: Store | None = None,
    hub: Hub | None = None,
) -> FastAPI:
    plugins = build_plugins(settings) if plugins is None else plugins
    store = Store(settings.db_path) if store is None else store
    hub = Hub() if hub is None else hub

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = asyncio.Event()
        scheduler = asyncio.create_task(
            run_scheduler(plugins, store, hub, settings.flush_seconds, stop)
        )
        yield
        stop.set()
        try:
            await scheduler
        finally:
            store.close()

    app = FastAPI(lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "host": settings.host}

    @app.get("/api/cards")
    def cards() -> list[CardSpec]:
        return [plugin.card for plugin in plugins]

    @app.get("/api/series")
    def series(name: str, start: float, end: float) -> dict:
        if start >= end:
            raise HTTPException(status_code=422, detail="start must be before end")
        resolution, stored = store.query(name, start, end)
        merged = dict(stored)
        if resolution == 60:
            merged.update(store.buffered(name, start, end))
        return {
            "series": name,
            "resolution": resolution,
            "points": [[ts, value] for ts, value in sorted(merged.items())],
        }

    @app.get("/api/stream")
    def stream() -> StreamingResponse:
        return StreamingResponse(
            event_stream(hub),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
        )

    return app
