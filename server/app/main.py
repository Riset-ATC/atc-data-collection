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
from sqlalchemy.exc import OperationalError

from app import __version__
from app.auth import LoginRateLimiter
from app.config import get_settings
from app.routers import admin, auth, internal, shifts, system
from app.services.lifecycle import Lifecycle, run_loop
from app.services.mediamtx import MediaMTXClient

logger = logging.getLogger(__name__)


async def _database_unavailable(request: Request, exc: OperationalError) -> JSONResponse:
    # Mis. skema belum dimigrasikan atau file database tidak bisa dibuka.
    logger.error("Database error pada %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database belum siap. Cek /api/health (jalankan alembic upgrade head)."},
    )


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Timer tukar subjek & auto-stop berjalan di server (C7), bukan di browser admin.
    task = asyncio.create_task(run_loop(app.state.lifecycle))
    try:
        yield
    finally:
        task.cancel()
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
    app.state.mediamtx = MediaMTXClient(settings.mediamtx_api_url)
    # Lifecycle membaca app.state.mediamtx setiap kali dipakai (test bisa menggantinya).
    app.state.lifecycle = Lifecycle(lambda: app.state.mediamtx)
    app.add_exception_handler(OperationalError, _database_unavailable)
    app.include_router(system.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(shifts.router)
    app.include_router(shifts.events_router)
    app.include_router(internal.router)
    return app


app = create_app()
