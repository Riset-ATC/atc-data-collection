"""Subjek dan shift di dashboard admin. Semua route wajib login."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_db, get_engine
from app.models import SHIFT_LABEL_MAX, SHIFT_NOTE_MAX, SUBJECT_NOTE_MAX, ShiftStatus, StopReason
from app.schemas import EventOut, SegmentOut, ShiftOut, SubjectOut
from app.services import shifts as shift_service
from app.services import drive_upload, recording_export
from app.services import subjects as subject_service
from app.services.lifecycle import Lifecycle, build_manifest
from app.services.shifts import ShiftError

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _http_error(exc: ShiftError) -> HTTPException:
    return HTTPException(exc.status, detail=exc.message)


# ---- Subjek -------------------------------------------------------------------


class SubjectCreate(BaseModel):
    note: str | None = Field(default=None, max_length=SUBJECT_NOTE_MAX)


class SubjectUpdate(BaseModel):
    note: str | None = Field(max_length=SUBJECT_NOTE_MAX)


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


@router.put("/subjects/{subject_id}", response_model=SubjectOut)
def update_subject(subject_id: str, payload: SubjectUpdate, db: Session = Depends(get_db)):
    try:
        return SubjectOut.of(subject_service.update_subject(db, subject_id, payload.note))
    except subject_service.SubjectError as exc:
        raise HTTPException(exc.status, detail=exc.message) from exc


@router.delete("/subjects/{subject_id}", status_code=204)
def delete_subject(subject_id: str, db: Session = Depends(get_db)):
    try:
        subject_service.delete_subject(db, subject_id)
    except subject_service.SubjectError as exc:
        raise HTTPException(exc.status, detail=exc.message) from exc
    return Response(status_code=204)


# ---- Shift --------------------------------------------------------------------


class ShiftCreate(BaseModel):
    label: str = Field(min_length=1, max_length=SHIFT_LABEL_MAX)
    note: str | None = Field(default=None, max_length=SHIFT_NOTE_MAX)
    # {nama meja: subject_id} untuk sesi 1
    assignments: dict[str, str]
    # Selain ATC_SESSION_MIN hanya di mode uji
    session_duration_min: int | None = Field(default=None, gt=0)
    # Selain ATC_SHIFT_MAX_HOURS × 60 hanya di mode uji
    max_duration_min: int | None = Field(default=None, gt=0)
    # Mode uji, mis. {"period_seconds": 20, "reminder_interval_seconds": 5, "close_grace_seconds": 10}
    questionnaire_intervals: dict | None = None


class ShiftUpdate(BaseModel):
    label: str = Field(min_length=1, max_length=SHIFT_LABEL_MAX)
    note: str | None = Field(default=None, max_length=SHIFT_NOTE_MAX)
    assignments: dict[str, str]
    session_duration_min: int | None = Field(default=None, gt=0)
    max_duration_min: int | None = Field(default=None, gt=0)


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


@router.put("/shifts/{shift_id}", response_model=ShiftOut)
def update_shift(shift_id: str, payload: ShiftUpdate, db: Session = Depends(get_db)):
    try:
        shift = shift_service.update_prepared_shift(
            db,
            get_settings(),
            shift_id,
            label=payload.label,
            note=payload.note,
            assignments=payload.assignments,
            session_duration_min=payload.session_duration_min,
            max_duration_min=payload.max_duration_min,
        )
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return ShiftOut.of(shift)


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


# ---- Lifecycle rekaman ------------------------------------------------------------


def _lifecycle(request: Request) -> Lifecycle:
    return request.app.state.lifecycle


def _reload(shift_id: str) -> ShiftOut:
    with Session(get_engine()) as db:
        return ShiftOut.of(shift_service.get_shift(db, shift_id))


@router.post("/shifts/{shift_id}/start", response_model=ShiftOut)
async def start_shift(shift_id: str, lifecycle: Lifecycle = Depends(_lifecycle)):
    """Mulai merekam; sesi 1 dan auto-stop dipasang saat segmen pertama tiba."""
    try:
        await lifecycle.start(shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return await run_in_threadpool(_reload, shift_id)


@router.post("/shifts/{shift_id}/stop", response_model=ShiftOut)
async def stop_shift(shift_id: str, lifecycle: Lifecycle = Depends(_lifecycle)):
    """Stop manual; finalisasi diselesaikan loop server setelah segmen terakhir tiba."""
    try:
        await lifecycle.stop(shift_id, StopReason.MANUAL)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return await run_in_threadpool(_reload, shift_id)


class NextSession(BaseModel):
    # Sesi yang dilihat peneliti saat menekan tombol (pengaman klik ganda)
    expected_seq: int = Field(ge=1)


@router.post("/shifts/{shift_id}/next-session", response_model=ShiftOut)
async def next_session(shift_id: str, payload: NextSession, lifecycle: Lifecycle = Depends(_lifecycle)):
    """Kedua ATC bertukar meja dan sesi berikutnya dimulai; rekaman jalan terus."""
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
    """Sama dengan manifest.json di folder rekaman."""
    try:
        manifest = build_manifest(db, shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return JSONResponse(
        manifest, headers={"Content-Disposition": f'attachment; filename="{shift_id}_manifest.json"'}
    )


def _recording_plan(shift_id: str) -> recording_export.ExportPlan:
    # Sesi database ditutup sebelum streaming dimulai (unduhan bisa berjam-jam lewat WiFi)
    with Session(get_engine(), expire_on_commit=False) as db:
        return recording_export.plan_export(db, get_settings(), shift_id)


@router.get("/shifts/{shift_id}/recordings.zip")
async def shift_recordings_zip(shift_id: str):
    """Semua hasil rekaman shift dalam satu ZIP: video per sesi/meja, manifest, file lain di folder
    rekaman, dan ekspor Excel (21/12). Ditolak (409) selama shift merekam."""
    try:
        plan = await run_in_threadpool(_recording_plan, shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    chunks = (chunk for chunk in recording_export.stream_zip(plan) if chunk)
    return StreamingResponse(
        chunks,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{plan.filename}"',
            "Cache-Control": "no-store",
            # Ukuran isi tanpa header ZIP (perkiraan untuk peneliti; Content-Length tidak dikirim)
            "X-Recording-Bytes": str(plan.total_bytes),
        },
    )


# ---- Unggah ke Google Drive (22/12) -----------------------------------------------------


@router.get("/shifts/{shift_id}/drive-upload")
def drive_upload_status(shift_id: str, db: Session = Depends(get_db)) -> dict:
    """Status upload Drive shift ini: siap/tidak, progres upload berjalan, dan hasil terakhir."""
    try:
        shift_service.get_shift(db, shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return drive_upload.status(shift_id)


@router.post("/shifts/{shift_id}/drive-upload", status_code=202)
async def drive_upload_start(shift_id: str) -> dict:
    """Mulai unggah semua rekaman + manifest + Excel shift ke folder Drive (latar belakang)."""
    try:
        await run_in_threadpool(drive_upload.uploads.start, shift_id)
    except ShiftError as exc:
        raise _http_error(exc) from exc
    return await run_in_threadpool(drive_upload.status, shift_id)


@router.post("/shifts/{shift_id}/drive-upload/cancel")
def drive_upload_cancel(shift_id: str) -> dict:
    drive_upload.uploads.cancel(shift_id)
    return drive_upload.status(shift_id)
