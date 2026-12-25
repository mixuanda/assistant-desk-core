"""ADC modular monolith. Run one server process per SQLite state directory."""

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, accounts, maintenance, network, registry
from .adapters.base import AdapterError
from .config import Settings
from .db import SCHEMA_VERSION, Store, control_lock
from .execution import reconcile
from .integrations import execute_one, execute_receipt
from .protocols import authorization, connections, delivery, desk, enterprise, mcp, mcp_events, rest
from .security import now
from .workers.node import supervise

log = logging.getLogger("adc.server")
STATIC = Path(__file__).parent / "static"
MAX_BODY = 2 * 1024 * 1024


async def periodic(store, fn, delay, faults):
    while True:
        try:
            busy = await fn(store)
            faults.discard(fn.__name__)
        except Exception as exc:
            faults.add(fn.__name__)
            log.error("Background service %s needs attention (%s)", fn.__name__, type(exc).__name__)
            busy = False
        await asyncio.sleep(0.05 if busy else delay)


async def reconcile_jobs(store):
    with store.tx() as tx:
        reconcile(tx)


def create_app(settings: Settings | None = None):
    settings = settings or Settings.load()
    store = Store(settings)
    with store.tx(write=False) as tx:
        fenced = tx.meta("fenced", False)
    faults = set()
    tasks = []

    @asynccontextmanager
    async def lifespan(app):
        with control_lock(settings.home):
            async with services():
                yield

    @asynccontextmanager
    async def services():
        tasks.clear()
        faults.clear()
        if settings.run_background and not fenced:
            mcp_events.apply_policy(store)
            tasks.extend(
                asyncio.create_task(periodic(store, fn, delay, faults), name=fn.__name__)
                for fn, delay in (
                    (reconcile_jobs, 2),
                    (delivery.deliver_one, 1),
                    (execute_one, 1),
                    (execute_receipt, 0.5),
                    (maintenance.due_backup, 60),
                )
            )
            if settings.local_worker:
                tasks.append(asyncio.create_task(supervise(store), name="managed_workers"))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(
        title="Assistant Desk Core",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.access = network.AccessKeys(settings.access_team) if settings.access_team else None
    app.state.mcp_streams = mcp.Streams()
    app.state.mcp_pending = mcp_events.Pending()
    app.state.limits = accounts.LoginLimits()
    app.state.oauth_limits = accounts.LoginLimits()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if denial := await network.ingress(request, settings):
            return denial
        origin = request.headers.get("origin")
        path = request.scope["path"]
        if request.method not in ("HEAD", "OPTIONS", "GET"):
            if fenced and path not in {"/api/v1/login", "/api/v1/logout"}:
                return JSONResponse(
                    {"detail": "Restored snapshot is fenced. Activate offline first."}, 423
                )
            if (
                accounts.COOKIE in request.cookies
                and not origin
                and "x-adc-client" not in request.headers
            ):
                return JSONResponse({"detail": "Origin or X-ADC-Client required"}, 403)
            length = request.headers.get("content-length", "0")
            if (
                len(length) > 10
                or not length.isascii()
                or not length.isdigit()
                or int(length) > MAX_BODY
            ):
                return JSONResponse({"detail": "Request too large"}, 413)
            data = bytearray()
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data) > MAX_BODY:
                    return JSONResponse({"detail": "Request too large"}, 413)
            request._body = bytes(data)
        if fenced and path in {"/oauth/authorize", "/oauth/callback", "/mcp"}:
            return JSONResponse({"detail": "Fenced installation"}, 423)
        response = await call_next(request)
        response.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
                "script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'",
            }
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # Never echo validation inputs; these can be a password, OAuth code or private key.
        return JSONResponse(
            {
                "detail": " | ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5]
                )
            },
            422,
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def conflict(request, exc):
        return JSONResponse({"detail": "Conflicting name, active session, or existing reference"}, 409)

    @app.exception_handler(AdapterError)
    async def problem(request, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.get("/healthz")
    def health():
        with store.tx(write=False) as tx:
            tx.one("SELECT 1")
        return {
            "status": "fenced" if fenced else "ok",
            "version": __version__,
            "schema": SCHEMA_VERSION,
            "time": now(),
        }

    @app.get("/readyz")
    def ready():
        """Keep service readiness separate from HTTP liveness and provider status."""
        if fenced:
            return JSONResponse({"status": "fenced"}, 503)
        running = not settings.run_background or (bool(tasks) and not any(job.done() for job in tasks))
        try:
            with store.tx(write=False) as tx:
                valid = (
                    tx.one("PRAGMA user_version")["user_version"] == SCHEMA_VERSION
                    and tx.meta("key_fingerprint") is not None
                    and not tx.meta("fenced", False)
                )
        except (sqlite3.Error, ValueError):
            valid = False
        if not running or faults or not valid:
            return JSONResponse({"status": "unavailable"}, 503)
        return {"status": "ready"}

    for module in (
        accounts,
        registry,
        rest,
        delivery,
        desk,
        enterprise,
        connections,
        authorization,
        mcp,
        maintenance,
        network,
    ):
        app.include_router(module.router)

    @app.get("/", include_in_schema=False)
    def dashboard():
        if not (STATIC / "index.html").is_file():
            return JSONResponse(
                {"detail": "Build the dashboard with npm ci && npm run build in dashboard/"}, 503
            )
        return FileResponse(STATIC / "index.html")

    app.mount("/assets", StaticFiles(directory=STATIC / "assets", check_dir=False), name="assets")
    return app
