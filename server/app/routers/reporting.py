"""Kuesioner & PVT per shift di dashboard admin (K3): status dan ekspor JSON/CSV.

    GET /api/admin/shifts/{shift_id}/questionnaire        panel per peserta sesi + PVT PRE/POST per subjek
    GET /api/admin/shifts/{shift_id}/export.json          ekspor lengkap (unduhan)
    GET /api/admin/shifts/{shift_id}/export/{table}.csv   satu tabel (participants, assessments, reminders,
                                                          pvt_results, pvt_trials, events)
    GET /api/admin/shifts/{shift_id}/summary/{table}.csv  ringkasan mudah dibaca, waktu WIB (22/11)
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_engine
from app.services import reporting
from app.services.shifts import ShiftError
from app.timeutil import utc_now

router = APIRouter(prefix="/api/admin/shifts", tags=["admin"], dependencies=[Depends(require_admin)])


def _with_db(fn):  # noqa: ANN001, ANN202
    with Session(get_engine(), expire_on_commit=False) as db:
        try:
            return fn(db)
        except ShiftError as exc:
            raise HTTPException(exc.status, detail=exc.message) from exc
        except reporting.UnknownTable as exc:
            raise HTTPException(404, detail=str(exc)) from exc


def _download(content: str | bytes, filename: str, media_type: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@router.get("/{shift_id}/questionnaire")
async def shift_questionnaire(shift_id: str) -> dict:
    return await run_in_threadpool(_with_db, lambda db: reporting.shift_questionnaire(db, shift_id, utc_now()))


@router.get("/{shift_id}/export.json")
async def export_json(shift_id: str) -> Response:
    data = await run_in_threadpool(_with_db, lambda db: reporting.export_shift_json(db, shift_id, utc_now()))
    body = json.dumps(data, ensure_ascii=False, indent=2)
    return _download(body, f"{shift_id}_kuesioner.json", "application/json")


@router.get("/{shift_id}/export/{table}.csv")
async def export_csv(shift_id: str, table: str) -> Response:
    csv = await run_in_threadpool(_with_db, lambda db: reporting.export_shift_csv(db, shift_id, table))
    # BOM agar Excel membaca UTF-8 (sama dengan branch kuesioner).
    return _download("﻿" + csv, f"{shift_id}_{table}.csv", "text/csv; charset=utf-8")


@router.get("/{shift_id}/summary/{table}.csv")
async def export_summary(shift_id: str, table: str) -> Response:
    """Ringkasan mudah dibaca (waktu WIB): ringkasan_sesi, ringkasan_kss_sp7, ringkasan_pvt, ringkasan_segmen."""
    settings = get_settings()
    csv = await run_in_threadpool(_with_db, lambda db: reporting.export_summary_csv(db, settings, shift_id, table))
    return _download("\ufeff" + csv, f"{shift_id}_{table}.csv", "text/csv; charset=utf-8")
