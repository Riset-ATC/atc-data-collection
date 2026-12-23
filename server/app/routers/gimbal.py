"""Gimbal kamera (konsol dashboard dan posisi tersimpan).

    GET    /api/admin/gimbal                  semua kamera: gimbal ada?, posisi, batas, posisi tersimpan
    GET    /api/admin/gimbal/{path}           satu kamera (dipakai kartu kamera di dashboard)
    POST   /api/admin/gimbal/{path}/move      {"pan_deg", "tilt_deg", "zoom", "relative", "record"}; ditolak saat merekam
    POST   /api/admin/gimbal/{path}/center    pan 0°, tilt 0°; ditolak saat merekam
    POST   /api/admin/gimbal/{path}/preset    simpan posisi sekarang
    DELETE /api/admin/gimbal/{path}/preset    hapus posisi tersimpan
    POST   /api/admin/gimbal/{path}/restore   pasang posisi tersimpan (boleh saat merekam)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_engine
from app.services import gimbal
from app.services.gimbal import GimbalError
from app.services.hooks import recording_shift

router = APIRouter(prefix="/api/admin/gimbal", tags=["admin"], dependencies=[Depends(require_admin)])


class Move(BaseModel):
    pan_deg: float | None = Field(default=None, ge=-360, le=360)
    tilt_deg: float | None = Field(default=None, ge=-360, le=360)
    zoom: float | None = Field(default=None, ge=-100, le=100)
    relative: bool = False
    # false = langkah perantara saat tombol ditahan; event dicatat sekali saat tombol dilepas
    record: bool = True


def _with_db(fn):  # noqa: ANN001, ANN202
    with Session(get_engine(), expire_on_commit=False) as db:
        try:
            return fn(db)
        except GimbalError as exc:
            raise HTTPException(exc.status, detail=exc.message) from exc


async def _call(fn, *args, **kwargs) -> dict:  # noqa: ANN001
    """Aksi satu kamera; hasilnya ditambah `locked_by_shift` agar kartu tahu konsol terkunci atau tidak."""
    settings = get_settings()

    def run(db: Session) -> dict:
        state = fn(db, settings, *args, **kwargs)
        shift = recording_shift(db)
        return {**state, "locked_by_shift": shift.shift_id if shift else None}

    return await run_in_threadpool(_with_db, run)


def _camera(db: Session, settings, path: str) -> dict:  # noqa: ANN001
    gimbal.station_id(db, settings, path)  # 404 untuk path yang tidak dikenal
    return gimbal.camera_state(settings, path)


@router.get("")
async def gimbal_status() -> dict:
    settings = get_settings()
    return await run_in_threadpool(_with_db, lambda db: gimbal.status(db, settings))


@router.get("/{path}")
async def gimbal_camera(path: str) -> dict:
    return await _call(_camera, path)


@router.post("/{path}/move")
async def gimbal_move(path: str, body: Move) -> dict:
    return await _call(gimbal.move, path, pan_deg=body.pan_deg, tilt_deg=body.tilt_deg, zoom=body.zoom,
                       relative=body.relative, record=body.record)


@router.post("/{path}/center")
async def gimbal_center(path: str) -> dict:
    return await _call(gimbal.center, path)


@router.post("/{path}/preset")
async def gimbal_save_preset(path: str) -> dict:
    return await _call(gimbal.save_preset, path)


@router.delete("/{path}/preset")
async def gimbal_clear_preset(path: str) -> dict:
    return await _call(gimbal.clear_preset, path)


@router.post("/{path}/restore")
async def gimbal_restore(path: str) -> dict:
    return await _call(gimbal.restore, path)
