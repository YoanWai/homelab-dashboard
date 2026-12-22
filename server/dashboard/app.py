import asyncio
import dataclasses
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from typing import Annotated

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

from dashboard.actions import ActionFailed, Actions, CiVerb, ContainerVerb, EnvironmentVerb, repo_owner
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
from dashboard.plugins.exec_plugin import ExecPlugin
from dashboard.runner_logs import SLOT_PATTERN, RunnerLogsError, open_runner_log, relay
from dashboard.scheduler import run_scheduler
from dashboard.watch_ping import WatchPinger
from dashboard.settings import Settings
from dashboard.storage import Store

KEEPALIVE_SECONDS = 15
STREAM_MAX_SECONDS = 3600
MAX_BATCH_NAMES = 200
RECENT_ALERTS = 50
RECENT_ACTIONS = 30
EVENTS_DEFAULT_WINDOW_SECONDS = 86400
EVENTS_MAX = 500
CI_RECENT = 50
CI_MAX_INSIGHT_DAYS = 90
CI_DEFAULT_INSIGHT_DAYS = 14

logger = logging.getLogger(__name__)


async def event_stream(hub: Hub, keepalive_seconds: float = KEEPALIVE_SECONDS) -> AsyncIterator[str]:
    queue = hub.subscribe()
    # The login is checked when a stream opens. Ending it hourly makes the browser reconnect and be checked again.
    ends_at = time.monotonic() + STREAM_MAX_SECONDS
    try:
        while time.monotonic() < ends_at:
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

    exec_plugins = [plugin for plugin in plugins if isinstance(plugin, ExecPlugin)]

    actions = None if settings.actions is None else Actions(settings.actions, store)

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
        now = time.time()
        status = {"cards": [], "errors": []} if custom_cards is None else custom_cards.status(now)
        cards, errors = list(status["cards"]), list(status["errors"])
        for plugin in exec_plugins:
            card, error = plugin.status(now)
            if card is not None:
                cards.append(card)
            if error is not None:
                errors.append({"file": plugin.name, "error": error})
        return {"configured": custom_cards is not None or bool(exec_plugins), "cards": cards, "errors": errors}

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

    @app.get("/api/ci/runners/{slot}/logs")
    async def runner_logs(slot: str, request: Request) -> Response:
        # Job logs can hold anything a build prints, so guests never get them, not even on a guest host.
        viewer = request.state.viewer
        if viewer is None or not viewer.signed_in:
            return JSONResponse({"detail": "sign in to view live runner logs"}, status_code=401)
        if not SLOT_PATTERN.fullmatch(slot):
            return JSONResponse({"detail": "not a runner slot"}, status_code=400)
        if settings.runner_logs_socket is None:
            return JSONResponse({"detail": "live runner logs are not set up on this server"}, status_code=503)
        try:
            reader, writer = await open_runner_log(settings.runner_logs_socket, slot)
        except RunnerLogsError as error:
            return JSONResponse({"detail": error.detail}, status_code=error.status)
        # Like /api/stream, the stream ends hourly so the browser reconnects and the login is checked again.
        return StreamingResponse(
            relay(reader, writer, STREAM_MAX_SECONDS),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache, no-transform"},
        )

    @app.get("/api/actions")
    def action_status(request: Request) -> dict:
        allowed = actions is not None and request.state.viewer.signed_in
        return {
            "containers": actions.containers if allowed else [],
            "environments": [
                {"name": name, "containers": containers}
                for name, containers in (actions.environments.items() if allowed else ())
            ],
            "jobs": [job.model_dump() for job in actions.jobs.values()] if allowed else [],
            "ci_owners": actions.ci_owners if allowed else [],
            "recent": store.actions_recent(RECENT_ACTIONS) if allowed else [],
        }

    def perform(run: Callable[[], None]) -> dict[str, bool]:
        try:
            run()
        except ActionFailed as error:
            raise HTTPException(status_code=502, detail=str(error)) from error
        return {"ok": True}

    @app.post("/api/containers/{name}/{verb}")
    def container_action(name: str, verb: ContainerVerb, viewer: Annotated[Viewer, Depends(signed_in)]) -> dict[str, bool]:
        if actions is None or name not in actions.containers:
            raise HTTPException(status_code=403, detail="this container is not on the actions list")
        try:
            return perform(lambda: actions.container(viewer.name, name, verb))
        finally:
            refresh_containers()

    @app.post("/api/environments/{name}/{verb}")
    def environment_action(name: str, verb: EnvironmentVerb, viewer: Annotated[Viewer, Depends(signed_in)]) -> dict[str, bool]:
        if actions is None or name not in actions.environments:
            raise HTTPException(status_code=404, detail="unknown environment")
        try:
            return perform(lambda: actions.environment(viewer.name, name, verb))
        finally:
            refresh_containers()

    @app.post("/api/jobs/{name}/run")
    def job_action(name: str, viewer: Annotated[Viewer, Depends(signed_in)]) -> dict[str, bool]:
        if actions is None or name not in actions.jobs:
            raise HTTPException(status_code=404, detail="unknown job")
        return perform(lambda: actions.job(viewer.name, name))

    def refresh_containers() -> None:
        for plugin in plugins:
            if plugin.name == "containers":
                plugin.collect(time.time())

    @app.post("/api/ci/runs/{run_id}/{verb}")
    def ci_action(
        run_id: int,
        verb: CiVerb,
        repo: Annotated[str, Body(embed=True, pattern=r"^[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+$")],
        viewer: Annotated[Viewer, Depends(signed_in)],
    ) -> dict[str, bool]:
        if actions is None or repo_owner(repo) not in actions.ci_owners:
            raise HTTPException(status_code=403, detail="CI actions are off for this owner")
        if not store.ci_run_known(repo, run_id) and not running_now(repo, run_id):
            raise HTTPException(status_code=404, detail="this run is not on the dashboard")
        return perform(lambda: actions.ci_run(viewer.name, repo, run_id, verb))

    def running_now(repo: str, run_id: int) -> bool:
        jobs = [runner["job"] for runner in ci.status(time.time())["runners"]] if ci else []
        return any(job and job["repo"] == repo and job["run_id"] == run_id for job in jobs)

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
