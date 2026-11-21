"""API PVT (K2): path, bentuk respons, dan format error SAMA dengan branch kuesioner (DEC-27/28).

Halaman `web/pvt` (milik branch kuesioner, tidak diubah) memanggil:
    POST /api/pvt/session                              (publik: kode → token perangkat)
    GET  /api/pvt/config
    GET  /api/pvt/shifts
    GET  /api/pvt/shifts/{shift_id}/subjects
    GET  /api/pvt/shifts/{shift_id}/subjects/{subject_id}
    POST /api/pvt/results
dengan `Authorization: Bearer <token perangkat PVT>`. Token perangkat PVT hanya berlaku di
rute ini; token tablet dan login admin tidak berlaku di sini, dan sebaliknya.

Admin (wajib login; tampilan di dashboard pada K3):
    GET  /api/admin/pvt-access          kode yang berlaku + jumlah perangkat
    POST /api/admin/pvt-access/code     buat/ganti kode (mencabut semua perangkat)

Tebakan kode dibatasi per IP seperti branch kuesioner: setelah 30 kegagalan per menit
(kode salah atau token perangkat tidak berlaku), semua permintaan PVT dari IP itu ditolak 429.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth import LoginRateLimiter, client_key, require_admin
from app.config import get_settings
from app.db import get_engine
from app.routers.participant import _bearer, _body, error_response
from app.services import pvt
from app.services.questionnaire import QError
from app.timeutil import utc_now

router = APIRouter(prefix="/api/pvt", tags=["pvt"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

RESULT_LIMIT = 5 * 1024 * 1024  # IMPORT_LIMIT branch kuesioner (hasil PVT bisa ratusan trial)
PATH_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # pola parameter rute branch kuesioner


def make_limiter() -> LoginRateLimiter:
    return LoginRateLimiter(max_failures=30, window_s=60)


def _limiter(request: Request) -> LoginRateLimiter:
    return request.app.state.pvt_limiter


def _json(content: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(content, status_code=status_code, headers={"Cache-Control": "no-store"})


async def _device(request: Request, action, *, body_limit: int | None = None) -> JSONResponse:  # noqa: ANN001
    """Satu request perangkat PVT: batas IP → token perangkat → aksi, dalam satu sesi DB."""
    limiter, key = _limiter(request), client_key(request)
    token = _bearer(request)

    def run(body: dict | None):  # noqa: ANN202
        now = utc_now()
        with Session(get_engine(), expire_on_commit=False) as db:
            if not pvt.resolve_device_token(db, token, now):
                limiter.record_failure(key)
                raise QError(401, "unauthorized", "Akses ditolak")
            return action(db, now, body)

    try:
        if limiter.is_blocked(key):
            raise QError(429, "rate_limited", "Terlalu banyak permintaan, coba lagi sebentar")
        body = await _body(request, body_limit) if body_limit else None
        result = await run_in_threadpool(run, body)
    except QError as exc:
        return error_response(exc)
    status_code, content = result if isinstance(result, tuple) else (200, result)
    return _json(content, status_code)


def _path_ids(*values: str) -> None:
    if not all(PATH_ID.fullmatch(v) for v in values):
        raise QError(404, "not_found", "Endpoint tidak ditemukan")


@router.post("/session")
async def open_session(request: Request) -> JSONResponse:
    """Publik: tukar kode PVT dengan token perangkat. Kode salah dihitung sebagai kegagalan (batas per IP)."""
    limiter, key = _limiter(request), client_key(request)
    try:
        if limiter.is_blocked(key):
            raise QError(429, "rate_limited", "Terlalu banyak permintaan, coba lagi sebentar")
        body = await _body(request)

        def run() -> dict:
            with Session(get_engine(), expire_on_commit=False) as db:
                return pvt.open_device_session(db, body.get("code"), utc_now())

        try:
            result = await run_in_threadpool(run)
        except QError:
            limiter.record_failure(key)
            raise
    except QError as exc:
        return error_response(exc)
    return _json(result, 201)


@router.get("/config")
async def config(request: Request) -> JSONResponse:
    settings = get_settings()
    return await _device(request, lambda db, now, body: {"protocol": pvt.protocol(settings)})


@router.get("/shifts")
async def shifts(request: Request) -> JSONResponse:
    return await _device(request, lambda db, now, body: {"shifts": pvt.list_shifts(db)})


@router.get("/shifts/{shift_id}/subjects")
async def shift_subjects(shift_id: str, request: Request) -> JSONResponse:
    def action(db, now, body):  # noqa: ANN001, ANN202
        _path_ids(shift_id)
        return pvt.shift_subjects(db, shift_id)

    return await _device(request, action)


@router.get("/shifts/{shift_id}/subjects/{subject_id}")
async def subject_overview(shift_id: str, subject_id: str, request: Request) -> JSONResponse:
    settings = get_settings()

    def action(db, now, body):  # noqa: ANN001, ANN202
        _path_ids(shift_id, subject_id)
        return pvt.subject_overview(db, settings, shift_id, subject_id)

    return await _device(request, action)


@router.post("/results")
async def results(request: Request) -> JSONResponse:
    settings = get_settings()

    def action(db, now, body):  # noqa: ANN001, ANN202
        out = pvt.record_result(db, settings, body, now)
        return (201 if out["outcome"] == "created" else 200), out

    return await _device(request, action, body_limit=RESULT_LIMIT)


# ---- Admin -------------------------------------------------------------------


def _with_db(fn):  # noqa: ANN001, ANN202
    with Session(get_engine(), expire_on_commit=False) as db:
        return fn(db)


@admin_router.get("/pvt-access")
async def pvt_access() -> dict:
    """Kode PVT yang berlaku, jumlah perangkat yang masuk dengannya, dan yang online (≤ 30 dtk)."""
    return await run_in_threadpool(_with_db, lambda db: pvt.access_status(db, utc_now()))


@admin_router.post("/pvt-access/code", status_code=201)
async def rotate_pvt_code() -> dict:
    """Buat kode PVT baru. Kode lama dan semua perangkat yang masuk dengannya dicabut."""
    settings = get_settings()
    return await run_in_threadpool(_with_db, lambda db: pvt.rotate_access_code(db, settings, utc_now()))
