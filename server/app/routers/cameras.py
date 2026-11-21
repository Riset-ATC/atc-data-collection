"""Kamera per meja (C9): daftar kamera yang terdeteksi server dan pilihan per meja.

    GET /api/admin/cameras                 perangkat terdeteksi + pilihan per meja + kunci shift
    PUT /api/admin/cameras/{station}       {"device": "/dev/v4l/by-path/...-video-index0" | null}
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_engine
from app.services import cameras
from app.services.cameras import CameraError

router = APIRouter(prefix="/api/admin/cameras", tags=["admin"], dependencies=[Depends(require_admin)])


class CameraChoice(BaseModel):
    device: str | None = Field(default=None, max_length=255)


def _with_db(fn):  # noqa: ANN001, ANN202
    with Session(get_engine(), expire_on_commit=False) as db:
        try:
            return fn(db)
        except CameraError as exc:
            raise HTTPException(exc.status, detail=exc.message) from exc


@router.get("")
async def list_cameras() -> dict:
    settings = get_settings()
    return await run_in_threadpool(_with_db, lambda db: cameras.status(db, settings))


@router.put("/{station}")
async def choose_camera(station: str, body: CameraChoice) -> dict:
    settings = get_settings()
    return await run_in_threadpool(_with_db, lambda db: cameras.assign(db, settings, station, body.device or None))
