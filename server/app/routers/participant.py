"""API halaman tablet (K1): path, bentuk respons, dan format error SAMA dengan branch kuesioner.

Halaman `web/participant` (milik branch kuesioner, tidak diubah) memanggil:
    GET  /api/participant/me/status
    POST /api/participant/assessments/{id}/start | submit | defer | resume
    POST /api/participant/reminders/{id}/ack
dengan `Authorization: Bearer <token tablet>`. Identitas peserta TIDAK pernah dikirim dari
tablet: server mencari penghuni meja pada setiap request.

Error: `{"error": {"code", "message", "detail"}}` (bukan `{"detail"}` FastAPI), karena
halaman tablet membaca `json.error.message` dan status 401 untuk "tautan tidak berlaku".
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import ShiftAssignment, Station
from app.services import questionnaire as q
from app.services.questionnaire import QError
from app.timeutil import utc_now

router = APIRouter(prefix="/api/participant", tags=["tablet"])

JSON_LIMIT = 64 * 1024  # sama dengan branch kuesioner


def error_response(exc: QError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={"error": {"code": exc.code, "message": exc.message, "detail": exc.detail}},
        headers={"Cache-Control": "no-store"},
    )


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


async def _body(request: Request, limit: int = JSON_LIMIT) -> dict:
    raw = await request.body()
    if len(raw) > limit:
        raise QError(413, "payload_too_large", "Payload terlalu besar")
    if not raw:
        return {}
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise QError(415, "unsupported_media_type", "Content-Type harus application/json")
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise QError(400, "invalid_json", "Body bukan JSON valid") from exc
    return parsed if isinstance(parsed, dict) else {}


def _run(token: str, action):  # noqa: ANN001
    """Satu request tablet: token → meja → penghuni → aksi, dalam satu sesi DB."""
    now = utc_now()
    with Session(get_engine(), expire_on_commit=False) as db:
        station: Station | None = q.resolve_tablet_token(db, token, now)
        if station is None:
            raise QError(401, "unauthorized", "Akses ditolak")
        assignment: ShiftAssignment | None = q.occupant(db, station, now)
        return action(db, station, assignment, now)


async def _handle(request: Request, action, *, needs_body: bool = False) -> JSONResponse:  # noqa: ANN001
    try:
        body = await _body(request) if needs_body else {}
        result = await run_in_threadpool(_run, _bearer(request), lambda db, st, a, now: action(db, st, a, now, body))
    except QError as exc:
        return error_response(exc)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def _ctx(db: Session, assignment: ShiftAssignment | None) -> q.Ctx:
    if assignment is None:
        raise QError(409, "no_active_session", "Tidak ada sesi aktif untuk perangkat ini. Tunggu peneliti memulai sesi.")
    return q.load_ctx(db, assignment)


@router.get("/me/status")
async def me_status(request: Request) -> JSONResponse:
    def action(db, station, assignment, now, _body):  # noqa: ANN001
        if assignment is None:
            return q.idle_status(db, station, now)
        return q.participant_status(db, q.load_ctx(db, assignment), now)

    return await _handle(request, action)


@router.post("/assessments/{assessment_id}/start")
async def start(assessment_id: str, request: Request) -> JSONResponse:
    return await _handle(
        request,
        lambda db, st, a, now, body: q.start_assessment(db, _ctx(db, a), assessment_id, body, now),
        needs_body=True,
    )


@router.post("/assessments/{assessment_id}/submit")
async def submit(assessment_id: str, request: Request) -> JSONResponse:
    key = request.headers.get("idempotency-key")
    return await _handle(
        request,
        lambda db, st, a, now, body: q.submit_assessment(db, _ctx(db, a), assessment_id, body, key, now),
        needs_body=True,
    )


@router.post("/assessments/{assessment_id}/defer")
async def defer(assessment_id: str, request: Request) -> JSONResponse:
    return await _handle(
        request,
        lambda db, st, a, now, body: q.defer_assessment(db, _ctx(db, a), assessment_id, body, now),
        needs_body=True,
    )


@router.post("/assessments/{assessment_id}/resume")
async def resume(assessment_id: str, request: Request) -> JSONResponse:
    return await _handle(
        request,
        lambda db, st, a, now, body: q.resume_assessment(db, _ctx(db, a), assessment_id, now),
        needs_body=True,
    )


@router.post("/reminders/{reminder_id}/ack")
async def ack(reminder_id: str, request: Request) -> JSONResponse:
    return await _handle(
        request,
        lambda db, st, a, now, body: q.ack_reminder(db, _ctx(db, a), reminder_id, now),
        needs_body=True,
    )

