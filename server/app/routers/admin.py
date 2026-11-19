"""Endpoint admin. Semua route di router ini wajib login (dependency tingkat router).

Endpoint subjek dan shift ada di `routers/shifts.py` (C5).
"""

import shutil
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.auth import LIVE_TOKEN_TTL_S, ensure_auth_configured, issue_live_token, require_admin
from app.config import get_settings
from app.db import get_engine
from app.models import AdminAccount, ShiftAssignment
from app.services.hooks import recording_shift
from app.services.mediamtx import MediaMTXClient, MediaMTXError, summarize_path
from app.services.stations import sync_stations
from app.timeutil import utc_now

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

_GB = 1024**3


def _nearest_existing(path: Path) -> Path:
    """Folder rekaman mungkin belum dibuat; ukur disk dari induk terdekat yang ada."""
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return Path.cwd()


@router.get("/system")
def system_status() -> dict:
    """Sisa disk penyimpanan rekaman, versi, dan jam server (arsitektur §16 layar Sistem)."""
    settings = get_settings()
    recordings_dir = settings.resolved_recordings_dir
    usage = shutil.disk_usage(_nearest_existing(recordings_dir))
    free_gb = usage.free / _GB
    return {
        "version": __version__,
        "server_time_utc": utc_now().isoformat(),
        "disk": {
            "recordings_dir": str(recordings_dir),
            "total_gb": round(usage.total / _GB, 2),
            "free_gb": round(free_gb, 2),
            "min_free_gb": settings.min_free_disk_gb,
            "enough": free_gb >= settings.min_free_disk_gb,
        },
    }


# ---- Meja + status stream (C6) ----------------------------------------------------


def _stations_snapshot() -> list[dict]:
    """Bagian database: meja dan subjek yang sedang duduk (diisi lifecycle C7)."""
    settings = get_settings()
    with Session(get_engine()) as db:
        stations = sync_stations(db, settings.stations)
        shift = recording_shift(db)
        current: dict[int, dict] = {}
        if shift is not None:
            from app.services.lifecycle import shift_phase

            phase = shift_phase(list(shift.assignments))
            if phase == "handover":
                # Masa pergantian operator: belum ada subjek yang tercatat duduk di meja.
                for s in stations:
                    current[s.id] = {"shift_id": shift.shift_id, "shift_label": shift.label,
                                     "shift_status": shift.status, "phase": phase, "seq": None, "subject_id": None}
            active = db.scalars(
                select(ShiftAssignment).where(
                    ShiftAssignment.shift_id == shift.shift_id,
                    ShiftAssignment.starts_at.is_not(None),
                    ShiftAssignment.ends_at.is_(None),
                )
            )
            for a in active:
                current[a.station_id] = {
                    "shift_id": shift.shift_id,
                    "shift_label": shift.label,
                    "shift_status": shift.status,
                    "phase": phase,
                    "seq": a.seq,
                    "subject_id": a.subject_id,
                }
        return [{"name": s.name, "label": s.label, "current": current.get(s.id)} for s in stations]


def get_mediamtx(request: Request) -> MediaMTXClient:
    return request.app.state.mediamtx


@router.get("/stations")
async def stations_status(mediamtx: MediaMTXClient = Depends(get_mediamtx)) -> list[dict]:
    """Per meja: label, subjek saat ini, dan status stream MediaMTX (arsitektur §17.6).

    Bila MediaMTX tidak bisa dihubungi, `stream` = null dan `stream_error` berisi alasannya;
    data meja dari database tetap dikembalikan.
    """
    stations = await run_in_threadpool(_stations_snapshot)
    try:
        paths = await mediamtx.list_paths()
        error = None
    except MediaMTXError as exc:
        paths, error = {}, str(exc)
    for station in stations:
        station["stream"] = None if error else summarize_path(paths.get(station["name"]))
        station["stream_error"] = error
    return stations


# ---- Token live view (C6) -----------------------------------------------------------


class LiveToken(BaseModel):
    token: str
    expires_at: str


@router.post("/live-token", response_model=LiveToken)
def live_token(account: AdminAccount = Depends(require_admin)) -> LiveToken:
    """Token berumur pendek untuk membuka live view WHEP (dicek MediaMTX lewat /internal/mediamtx/auth)."""
    settings = get_settings()
    ensure_auth_configured(settings)
    expires = utc_now() + timedelta(seconds=LIVE_TOKEN_TTL_S)
    return LiveToken(token=issue_live_token(settings, account), expires_at=expires.isoformat())
