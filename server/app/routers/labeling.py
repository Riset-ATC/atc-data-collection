"""Pelabelan mata di dashboard peneliti. Semua route wajib login admin; tablet tidak punya akses.

    GET  /api/admin/labeling/overview                       status proses, sesi, kalibrasi, label terakhir
    POST /api/admin/labeling/calibrations                   {station, subject_id}
    POST /api/admin/labeling/calibrations/{id}/capture      {phase: open|closed}
    POST /api/admin/shifts/{shift_id}/labeling/refine       pasangkan ulang dengan SP-7

API tidak menjalankan MediaPipe; inferensi ada di proses `python -m app.labeling run`.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db
from app.labeling import service, store
from app.labeling.config import load_config
from app.models import OPEN_STATUSES, RECORDING_STATUSES, Shift
from app.models_labeling import PerclosWindow
from app.services.stations import sync_stations
from app.timeutil import utc_now

router = APIRouter(prefix="/api/admin", tags=["labeling"], dependencies=[Depends(require_admin)])

# Status proses dianggap mati bila tidak diperbarui selama ini
WORKER_STALE_S = 10


def _http(exc: service.LabelingError) -> HTTPException:
    return HTTPException(exc.status, detail=exc.message)


def _worker_status(station: str, now: datetime) -> dict | None:
    status = store.read_status(get_settings(), station)
    if status is None:
        return None
    try:
        age = (now - datetime.fromisoformat(status["updated_at"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        return None
    return status if age <= WORKER_STALE_S else None


def _calibration_shifts(db: Session) -> list[Shift]:
    """Semua shift yang belum selesai: yang merekam lebih dulu, lalu yang disiapkan (terbaru dulu)."""
    rows = db.scalars(
        select(Shift).where(Shift.status.in_([s.value for s in OPEN_STATUSES])).order_by(Shift.created_at.desc())
    ).all()
    recording = {s.value for s in RECORDING_STATUSES}
    return sorted(rows, key=lambda r: r.status not in recording)


@router.get("/labeling/overview")
def overview(db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    now = utc_now()
    try:
        cfg, config_error = load_config(settings.labeling_config_path), None
    except ValueError as exc:
        cfg, config_error = load_config(None), str(exc)
    stations = []
    for station in sync_stations(db, settings.stations):
        info = service.active_session(db, station.name)
        latest = refined = None
        counts: dict[str, int] = {}
        if info is not None:
            base = select(PerclosWindow).where(
                PerclosWindow.assignment_id == info.assignment_id, PerclosWindow.source == "live"
            )
            latest = db.scalars(base.order_by(PerclosWindow.window_end.desc(), PerclosWindow.id.desc())).first()
            refined = db.scalars(
                base.where(PerclosWindow.sp7_score.is_not(None)).order_by(PerclosWindow.window_end.desc())
            ).first()
            counts = dict(db.execute(
                select(PerclosWindow.refined_label_status, func.count())
                .where(PerclosWindow.assignment_id == info.assignment_id, PerclosWindow.source == "live")
                .group_by(PerclosWindow.refined_label_status)
            ).all())
        stations.append({
            "station": station.name,
            "label": station.label,
            "worker": _worker_status(station.name, now),
            "session": None if info is None else {
                "session_id": info.session_id,
                "seq": info.seq,
                "subject_id": info.subject_id,
                "starts_at": info.starts_at.isoformat(),
            },
            "latest_window": service.window_public(latest),
            "latest_refined": service.window_public(refined),
            "counts": counts,
        })
    return {
        "server_time_utc": now.isoformat(),
        "config_error": config_error,
        "config": {"config_version": cfg.version, **cfg.to_dict()},
        "model_present": settings.face_model_path.is_file(),
        "stations": stations,
        "calibration_shifts": [
            {
                "shift_id": shift.shift_id,
                "label": shift.label,
                "status": shift.status,
                "targets": service.calibration_targets(db, shift, cfg, now),
            }
            for shift in _calibration_shifts(db)
        ],
    }


class CalibrationCreate(BaseModel):
    station: str
    subject_id: str


@router.post("/labeling/calibrations", status_code=201)
def create_calibration(payload: CalibrationCreate, db: Session = Depends(get_db)) -> dict:
    try:
        sync_stations(db, get_settings().stations)
        return service.calibration_public(service.create_calibration(db, payload.station, payload.subject_id))
    except service.LabelingError as exc:
        raise _http(exc) from exc


class Capture(BaseModel):
    phase: str


@router.post("/labeling/calibrations/{calibration_id}/capture")
def capture(calibration_id: str, payload: Capture, db: Session = Depends(get_db)) -> dict:
    try:
        return service.calibration_public(service.request_capture(db, calibration_id, payload.phase, utc_now()))
    except service.LabelingError as exc:
        raise _http(exc) from exc


@router.post("/shifts/{shift_id}/labeling/refine")
def refine(shift_id: str, db: Session = Depends(get_db)) -> dict:
    if db.get(Shift, shift_id) is None:
        raise HTTPException(404, detail=f"Shift {shift_id} tidak ditemukan")
    return {"changed": service.refine_shift(db, shift_id)}
