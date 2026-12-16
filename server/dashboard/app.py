import asyncio
import dataclasses
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from typing import Annotated

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse

from dashboard.alerts.engine import AlertEngine, build_engine
from dashboard.auth import (
    MAX_PASSWORD_CHARS,
    SESSION_COOKIE,
    SESSION_SECONDS,
    Authenticator,
    AuthMiddleware,
    TooManyAttempts,
    Viewer,
    session_token,
)
from dashboard.heartbeats import HeartbeatRegistry
from dashboard.live import Hub
from dashboard.plugins import build_plugins
from dashboard.plugins.base import CardSpec, Plugin
from dashboard.plugins.checks_file import ChecksFilePlugin
from dashboard.plugins.ci_insights import compute_insights, window_start
from dashboard.plugins.ci_snapshot import CiSnapshotPlugin
from dashboard.plugins.custom_cards import CustomCardsPlugin
from dashboard.scheduler import run_scheduler
from dashboard.watch_ping import WatchPinger
from dashboard.settings import Settings
from dashboard.storage import Store

KEEPALIVE_SECONDS = 15
MAX_BATCH_NAMES = 200
RECENT_ALERTS = 50
EVENTS_DEFAULT_WINDOW_SECONDS = 86400
EVENTS_MAX = 500
CI_RECENT = 50
CI_MAX_INSIGHT_DAYS = 90
CI_DEFAULT_INSIGHT_DAYS = 14

logger = logging.getLogger(__name__)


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
    engine: AlertEngine | None = None,
) -> FastAPI:
    store = Store(settings.db_path) if store is None else store
    plugins = build_plugins(settings, store) if plugins is None else plugins
    hub = Hub() if hub is None else hub
    engine = build_engine(settings, store) if engine is None else engine
    heartbeats = HeartbeatRegistry(store, settings.heartbeats)
    if settings.heartbeats and engine is None:
        logger.warning("heartbeats are configured but alerts are not, so heartbeats will never alert")
    checks = (
        None
        if settings.checks_file is None
        else ChecksFilePlugin(
            settings.checks_file,
            settings.checks_max_age_seconds,
            lambda: {state.key for state in store.alerts_active()},
        )
    )

    custom_cards = None if settings.cards_dir is None else CustomCardsPlugin(settings.cards_dir)

    ci = None if settings.ci_snapshot_file is None else CiSnapshotPlugin(settings.ci_snapshot_file)

    watch = None if settings.watch_ping_url_file is None else WatchPinger(settings.watch_ping_url_file)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = asyncio.Event()
        scheduler = asyncio.create_task(
            run_scheduler(
                plugins,
                store,
                hub,
                settings.flush_seconds,
                stop,
                engine,
                heartbeats,
                checks,
                watch,
                settings.watch_ping_seconds,
                ci,
                settings.ci_history_days,
            )
        )
        yield
        stop.set()
        try:
            await scheduler
        finally:
            store.close()

    authenticator = Authenticator(settings.auth, store)
    if not authenticator.configured:
        logger.warning("auth is not configured, anyone who can reach the dashboard can read it")

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(AuthMiddleware, authenticator=authenticator)
    app.state.alert_engine = engine

    def signed_in(request: Request) -> Viewer:
        viewer = request.state.viewer
        if authenticator.configured and not viewer.signed_in:
            raise HTTPException(status_code=403, detail="sign in to do this")
        return viewer

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/session")
    def session(request: Request) -> dict:
        viewer = request.state.viewer
        return {
            "host": settings.host if viewer else None,
            "viewer": viewer and {"name": viewer.name, "method": viewer.method},
            "password_login": authenticator.password is not None,
            "login_required": authenticator.configured,
        }

    @app.post("/api/login")
    def login(
        request: Request,
        response: Response,
        password: Annotated[str, Body(embed=True, max_length=MAX_PASSWORD_CHARS)],
    ) -> dict[str, bool]:
        if authenticator.password is None:
            raise HTTPException(status_code=404, detail="password login is off")
        try:
            token = authenticator.password.login(password, time.time())
        except TooManyAttempts as error:
            wait = str(int(error.wait_seconds) + 1)
            raise HTTPException(status_code=429, detail="too many attempts", headers={"Retry-After": wait}) from error
        if token is None:
            raise HTTPException(status_code=401, detail="wrong password")
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_SECONDS,
            httponly=True,
            samesite="strict",
            secure=request.headers.get("x-forwarded-proto", "http").startswith("https"),
        )
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        token = session_token(request.headers)
        if authenticator.password and token:
            authenticator.password.logout(token)
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    @app.get("/api/cards")
    def cards() -> list[CardSpec]:
        return [plugin.card for plugin in plugins]

    def merged_points(name: str, start: float, end: float) -> tuple[int, list[list[float]]]:
        if start >= end:
            raise HTTPException(status_code=422, detail="start must be before end")
        resolution, stored = store.query(name, start, end)
        merged = dict(stored)
        if resolution == 60:
            merged.update(store.buffered(name, start, end))
        return resolution, [[ts, value] for ts, value in sorted(merged.items())]

    @app.get("/api/series")
    def series(name: str, start: float, end: float) -> dict:
        resolution, points = merged_points(name, start, end)
        return {"series": name, "resolution": resolution, "points": points}

    @app.get("/api/series/batch")
    def series_batch(
        names: Annotated[list[str], Query(min_length=1, max_length=MAX_BATCH_NAMES)],
        start: float,
        end: float,
    ) -> dict:
        results = {name: merged_points(name, start, end) for name in names}
        resolution = next(iter(results.values()))[0]
        return {"resolution": resolution, "series": {name: points for name, (_, points) in results.items()}}

    def containers_plugin() -> Plugin:
        plugin = next((plugin for plugin in plugins if plugin.name == "containers"), None)
        if plugin is None:
            raise HTTPException(status_code=404, detail="containers plugin disabled")
        return plugin

    @app.get("/api/containers")
    def containers() -> dict:
        return getattr(containers_plugin(), "snapshot")()

    @app.get("/api/containers/events")
    def container_events(since: float | None = None) -> dict:
        containers_plugin()
        start = time.time() - EVENTS_DEFAULT_WINDOW_SECONDS if since is None else since
        return {"events": store.container_events_since(start, EVENTS_MAX)}

    def alert_json(state) -> dict:
        row = dataclasses.asdict(state)
        return {name: row[name] for name in ("key", "severity", "message", "since", "resolved_at")}

    @app.get("/api/alerts")
    def alerts() -> dict:
        if engine is None:
            raise HTTPException(status_code=404, detail="alerts disabled")
        return {
            "silent": engine.silent,
            "active": [alert_json(state) for state in store.alerts_active()],
            "recent": [alert_json(state) for state in store.alerts_recent(RECENT_ALERTS)],
            "watch": WatchPinger.unconfigured_status() if watch is None else watch.status(),
        }

    @app.get("/api/checks")
    def checks_status() -> dict:
        if checks is None:
            return {"configured": False, "generated_at": None, "stale": False, "error": None, "checks": []}
        return checks.status(time.time())

    @app.get("/api/custom-cards")
    def custom_cards_status() -> dict:
        if custom_cards is None:
            return {"configured": False, "cards": [], "errors": []}
        return custom_cards.status(time.time())

    @app.get("/api/ci")
    def ci_status() -> dict:
        if ci is None:
            return {"configured": False, "stale": False, "error": None, "taken_at": None, "runners": [], "recent": []}
        return {**ci.status(time.time()), "recent": store.ci_results_since(0, CI_RECENT)}

    @app.get("/api/ci/insights")
    def ci_insights(days: Annotated[int, Query(ge=1, le=CI_MAX_INSIGHT_DAYS)] = CI_DEFAULT_INSIGHT_DAYS) -> dict:
        now = time.time()
        results = [] if ci is None else store.ci_results_since(window_start(now, days))
        return compute_insights(results, now, days)

    @app.get("/api/heartbeats")
    def heartbeat_list() -> list[dict]:
        return [dataclasses.asdict(status) for status in heartbeats.states(time.time())]

    @app.get("/api/heartbeats/{name}/url", dependencies=[Depends(signed_in)])
    def heartbeat_url(name: str) -> dict[str, str]:
        if name not in heartbeats.specs:
            raise HTTPException(status_code=404, detail="unknown heartbeat")
        return {"path": f"/ping/{heartbeats.token_for(name)}"}

    @app.api_route("/ping/{token}", methods=["GET", "POST", "HEAD"], response_class=PlainTextResponse)
    def ping(token: str) -> str:
        if not heartbeats.record_ping(token, time.time()):
            raise HTTPException(status_code=404, detail="not found")
        return "ok"

    @app.get("/api/stream")
    def stream() -> StreamingResponse:
        return StreamingResponse(
            event_stream(hub),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
        )

    return app
