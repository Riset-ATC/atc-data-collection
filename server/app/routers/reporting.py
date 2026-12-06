"""Kuesioner dan PVT per shift: status dan ekspor.

    GET /api/admin/shifts/{shift_id}/questionnaire   status per peserta + PVT PRE/POST
    GET /api/admin/shifts/{shift_id}/export.xlsx     Video, Sesi, Kuesioner, PVT, PVT_Stimulus
"""

from __future__ import annotations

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

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _with_db(fn):  # noqa: ANN001, ANN202
    with Session(get_engine(), expire_on_commit=False) as db:
        try:
            return fn(db)
        except ShiftError as exc:
            raise HTTPException(exc.status, detail=exc.message) from exc


@router.get("/{shift_id}/questionnaire")
async def shift_questionnaire(shift_id: str) -> dict:
    return await run_in_threadpool(_with_db, lambda db: reporting.shift_questionnaire(db, shift_id, utc_now()))


@router.get("/{shift_id}/export.xlsx")
async def export_xlsx(shift_id: str) -> Response:
    settings = get_settings()
    body, filename = await run_in_threadpool(_with_db, lambda db: reporting.export_xlsx(db, settings, shift_id))
    return Response(
        body,
        media_type=XLSX_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )
