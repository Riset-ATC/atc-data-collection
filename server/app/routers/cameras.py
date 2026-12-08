"""Kamera per meja.

    GET /api/admin/cameras             perangkat terdeteksi, pilihan per meja, dan status kunci shift
    PUT /api/admin/cameras/{station}   {"device": <path dari GET> | null, "mic": <id> | "off" | null}
                                       `mic` null = otomatis; tanpa `mic` pilihan mic tidak diubah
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
    device: str | None = Field(default=None, max_length=512)  # nama DirectShow bisa panjang
    mic: str | None = Field(default=None, max_length=512)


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
    mic = (body.mic or None) if "mic" in body.model_fields_set else cameras.KEEP
    return await run_in_threadpool(
        _with_db, lambda db: cameras.assign(db, settings, station, body.device or None, mic)
    )
