"""Subjek & shift di dashboard admin (C5; arsitektur §17.6). Semua route wajib login."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy.orm import Session

from fastapi.responses import JSONResponse

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db, get_engine
from app.models import SHIFT_LABEL_MAX, SHIFT_NOTE_MAX, SUBJECT_NOTE_MAX, ShiftStatus, StopReason
from app.schemas import EventOut, SegmentOut, ShiftOut, SubjectOut
from app.services import shifts as shift_service
from app.services import subjects as subject_service
from app.services.lifecycle import Lifecycle, build_manifest
from app.services.shifts import ShiftError

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

# Endpoint event generik untuk modul lain (arsitektur §13, §18). Untuk sementara
# wajib login admin; otorisasi khusus modul (mis. token audio) ditambahkan oleh
# modul pemakainya.
events_router = APIRouter(prefix="/api/shifts", tags=["events"], dependencies=[Depends(require_admin)])


def _http_error(exc: ShiftError) -> HTTPException:
    return HTTPException(exc.status, detail=exc.message)


# ---- Subjek -------------------------------------------------------------------


class SubjectCreate(BaseModel):
    note: str | None = Field(default=None, max_length=SUBJECT_NOTE_MAX)


@router.get("/subjects", response_model=list[SubjectOut])
def list_subjects(db: Session = Depends(get_db)):
    return [SubjectOut.of(s) for s in subject_service.list_subjects(db)]


@router.post("/subjects", response_model=SubjectOut, status_code=201)
def create_subject(payload: SubjectCreate, db: Session = Depends(get_db)):
    try:
        subject = subject_service.create_subject(db, payload.note)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    return SubjectOut.of(subject)


# ---- Shift --------------------------------------------------------------------


class ShiftCreate(BaseModel):
    label: str = Field(min_length=1, max_length=SHIFT_LABEL_MAX)
    note: str | None = Field(default=None, max_length=SHIFT_NOTE_MAX)
    # {nama meja: subject_id} untuk sesi 1; sesi berikutnya dibuat saat Ganti sesi (operator bertukar meja).
    assignments: dict[str, str]
    # Durasi sesi acuan (tanda di Monitor). Hanya boleh berbeda dari ATC_SESSION_MIN di mode uji.
    session_duration_min: int | None = Field(default=None, gt=0)
    # Batas pengaman shift (menit). Hanya boleh berbeda dari ATC_SHIFT_MAX_HOURS × 60 di mode uji.
    max_duration_min: int | None = Field(default=None, gt=0)
    # K1: interval kuesioner uji, mis. {"period_seconds": 20, "reminder_interval_seconds": 5,
    # "close_grace_seconds": 10}. Hanya di mode uji; tanpa ini dipakai protokol 15/2/5/5 menit.
    questionnaire_intervals: dict | None = None


@router.get("/shifts", response_model=list[ShiftOut])
def list_shifts(status: ShiftStatus | None = Query(default=None), db: Session = Depends(get_db)):
    return [ShiftOut.of(s) for s in shift_service.list_shifts(db, status)]


@router.post("/shifts", response_model=ShiftOut, status_code=201)
def create_shift(payload: ShiftCreate, db: Session = Depends(get_db)):
    try:
        shift = shift_service.create_shift(
            db,
            get_settings(),
            label=payload.label,
            note=payload.note,
            assignments=payload.assignments,
            session_duration_min=payload.session_duration_min,
            max_duration_min=payload.max_duration_min,
            questionnaire_intervals=payload.questionnaire_intervals,
        )
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return ShiftOut.of(shift)


@router.get("/shifts/{shift_id}", response_model=ShiftOut)
def get_shift(shift_id: str, db: Session = Depends(get_db)):
    try:
        return ShiftOut.of(shift_service.get_shift(db, shift_id))
    except ShiftError as exc:
        raise _http_error(exc) from exc


@router.get("/shifts/{shift_id}/events", response_model=list[EventOut])
def list_shift_events(shift_id: str, db: Session = Depends(get_db)):
    try:
        return [EventOut.of(e) for e in shift_service.list_shift_events(db, shift_id)]
    except ShiftError as exc:
        raise _http_error(exc) from exc


@router.post("/shifts/{shift_id}/cancel", response_model=ShiftOut)
def cancel_shift(shift_id: str, db: Session = Depends(get_db)):
    try:
        return ShiftOut.of(shift_service.cancel_shift(db, shift_id))
    except ShiftError as exc:
        raise _http_error(exc) from exc


# ---- Lifecycle rekaman (C7) ---------------------------------------------------------


def _lifecycle(request: Request) -> Lifecycle:
    return request.app.state.lifecycle


def _reload(shift_id: str) -> ShiftOut:
    with Session(get_engine()) as db:
        return ShiftOut.of(shift_service.get_shift(db, shift_id))


@router.post("/shifts/{shift_id}/start", response_model=ShiftOut)
async def start_shift(shift_id: str, lifecycle: Lifecycle = Depends(_lifecycle)):
    """Start shift: kedua meja mulai merekam. Sesi 1 dan auto-stop dipasang saat segmen pertama tiba."""
    try:
        await lifecycle.start(shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return await run_in_threadpool(_reload, shift_id)


@router.post("/shifts/{shift_id}/stop", response_model=ShiftOut)
async def stop_shift(shift_id: str, lifecycle: Lifecycle = Depends(_lifecycle)):
    """Stop manual (idempoten). Finalisasi & manifest diselesaikan loop server setelah segmen akhir tiba."""
    try:
        await lifecycle.stop(shift_id, StopReason.MANUAL)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return await run_in_threadpool(_reload, shift_id)


class NextSession(BaseModel):
    # Sesi yang sedang dilihat peneliti saat menekan tombol (pengaman klik ganda).
    expected_seq: int = Field(ge=1)


@router.post("/shifts/{shift_id}/next-session", response_model=ShiftOut)
async def next_session(shift_id: str, payload: NextSession, lifecycle: Lifecycle = Depends(_lifecycle)):
    """Ganti sesi: kedua operator bertukar meja, sesi berikutnya dimulai sekarang (rekaman jalan terus).

    Idempoten terhadap klik ganda: bila sesi sudah berganti ke `expected_seq + 1`, tidak ada perubahan.
    """
    try:
        await lifecycle.change_session(shift_id, payload.expected_seq)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return await run_in_threadpool(_reload, shift_id)


@router.get("/shifts/{shift_id}/segments", response_model=list[SegmentOut])
def list_segments(shift_id: str, db: Session = Depends(get_db)):
    try:
        shift = shift_service.get_shift(db, shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return [SegmentOut.of(s) for s in shift.segments]


@router.get("/shifts/{shift_id}/manifest")
def shift_manifest(shift_id: str, db: Session = Depends(get_db)):
    """Manifest JSON (sama dengan manifest.json di folder rekaman setelah finalisasi)."""
    try:
        manifest = build_manifest(db, shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return JSONResponse(
        manifest, headers={"Content-Disposition": f'attachment; filename="{shift_id}_manifest.json"'}
    )


# ---- Event modul lain -----------------------------------------------------------


class ExternalEventCreate(BaseModel):
    type: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    station: str | None = None
    payload: dict | None = None
    # Jam perangkat pengirim (informasi tambahan); acuan waktu tetap server_ts.
    client_ts: AwareDatetime | None = None


@events_router.post("/{shift_id}/events", response_model=EventOut, status_code=201)
def add_event(shift_id: str, payload: ExternalEventCreate, db: Session = Depends(get_db)):
    client_ts: datetime | None = payload.client_ts
    try:
        event = shift_service.add_external_event(
            db,
            get_settings(),
            shift_id,
            type=payload.type,
            station=payload.station,
            payload=payload.payload,
            client_ts=client_ts,
        )
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return EventOut.of(event)
