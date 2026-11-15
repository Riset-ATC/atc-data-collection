"""Entry point FastAPI.

Jalankan dari folder `server/`:
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
"""

from fastapi import FastAPI

from app import __version__
from app.config import get_settings
from app.routers import system


def create_app() -> FastAPI:
    settings = get_settings()
    is_development = settings.environment.lower() == "development"
    app = FastAPI(
        title="ATC Video Collection API",
        version=__version__,
        # Dokumentasi OpenAPI hanya tersedia pada mode pengembangan.
        docs_url="/api/docs" if is_development else None,
        openapi_url="/api/openapi.json" if is_development else None,
    )
    app.include_router(system.router)
    return app


app = create_app()
