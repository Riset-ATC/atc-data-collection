"""Entry point FastAPI.

Jalankan dari folder `server/`:
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError

from app import __version__
from app.auth import LoginRateLimiter
from app.config import REPO_ROOT, get_settings
from app.routers import admin, auth, cameras, internal, participant, pvt, reporting, shifts, system, tablets
from app.services.fps import FpsProbe
from app.services.lifecycle import Lifecycle, run_loop
from app.services.mediamtx import MediaMTXClient
from app.services.metrics import MetricsHistory

logger = logging.getLogger(__name__)


async def _database_unavailable(request: Request, exc: OperationalError) -> JSONResponse:
    # Mis. skema belum dimigrasikan atau file database tidak bisa dibuka.
    logger.error("Database error pada %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database belum siap. Cek /api/health (jalankan alembic upgrade head)."},
    )


# Halaman tablet & PVT milik branch kuesioner (tidak diubah). Header keamanan sama dengan server
# Node branch itu (app.js SECURITY_HEADERS). Produksi: Caddy dapat menyajikannya langsung.
WEB_ROOT = REPO_ROOT / "web"
STATIC_MOUNTS = {"/p": WEB_ROOT / "participant", "/pvt": WEB_ROOT / "pvt", "/shared": WEB_ROOT / "shared"}
TABLET_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


async def _tablet_headers(request: Request, call_next):  # noqa: ANN001
    response = await call_next(request)
    path = request.url.path
    if path.startswith(("/p/", "/pvt/", "/shared/", "/api/participant/", "/api/pvt/")) or path in ("/p", "/pvt"):
        for key, value in TABLET_SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


async def _available_camera_paths(app: FastAPI) -> list[str]:
    """Path kamera yang sedang tersedia di MediaMTX (yang belum tersambung tidak diukur FPS-nya)."""
    paths = await app.state.mediamtx.list_paths()
    return [p for p in get_settings().camera_paths if (paths.get(p) or {}).get("available")]


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Timer tukar subjek & auto-stop berjalan di server (C7), bukan di browser admin.
    settings = get_settings()
    tasks = [asyncio.create_task(run_loop(app.state.lifecycle))]
    if settings.fps_probe:
        tasks.append(asyncio.create_task(app.state.fps.run(lambda: _available_camera_paths(app))))
    if settings.metrics_sampler:
        tasks.append(asyncio.create_task(app.state.metrics.run()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_app() -> FastAPI:
    settings = get_settings()
    is_development = settings.is_development
    app = FastAPI(
        title="ATC Video Collection API",
        version=__version__,
        # Dokumentasi OpenAPI hanya tersedia pada mode pengembangan.
        docs_url="/api/docs" if is_development else None,
        openapi_url="/api/openapi.json" if is_development else None,
        lifespan=_lifespan,
    )
    app.state.login_limiter = LoginRateLimiter()
    app.state.pvt_limiter = pvt.make_limiter()  # tebakan kode PVT per IP (K2)
    app.state.mediamtx = MediaMTXClient(settings.mediamtx_api_url)
    # Lifecycle membaca app.state.mediamtx setiap kali dipakai (test bisa menggantinya).
    app.state.lifecycle = Lifecycle(lambda: app.state.mediamtx)
    # FPS nyata + riwayat CPU/RAM/FPS untuk dashboard (redesign 4/12); loop-nya dinyalakan di lifespan.
    app.state.fps = FpsProbe(settings)
    app.state.metrics = MetricsHistory(settings, app.state.fps)
    app.add_exception_handler(OperationalError, _database_unavailable)
    app.include_router(system.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(shifts.router)
    app.include_router(shifts.events_router)
    app.include_router(internal.router)
    app.include_router(internal.caddy_router)
    app.include_router(tablets.router)
    app.include_router(participant.router)
    app.include_router(pvt.router)
    app.include_router(pvt.admin_router)
    app.include_router(reporting.router)
    app.include_router(cameras.router)
    app.middleware("http")(_tablet_headers)
    for prefix, folder in STATIC_MOUNTS.items():
        if folder.is_dir():
            app.mount(prefix, StaticFiles(directory=folder, html=True), name=prefix.strip("/"))
    return app


app = create_app()
