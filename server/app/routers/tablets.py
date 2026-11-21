"""Kelola tablet per meja di dashboard admin (K1; tampilan lengkap di K3).

Tablet tetap di meja (keputusan 19/11), jadi satu meja = satu tautan tablet `/p/#s=<token>`.
Menukar subjek tidak perlu menyentuh tablet: penghuni tablet dihitung server dari penugasan shift.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.config import get_settings
from app.db import get_engine
from app.models_questionnaire import TabletLink
from app.services import questionnaire as q
from app.services import reporting
from app.services.stations import sync_stations
from app.timeutil import utc_now

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _list(now) -> list[dict]:  # noqa: ANN001
    settings = get_settings()
    with Session(get_engine(), expire_on_commit=False) as db:
        out = []
        for station in sync_stations(db, settings.stations):
            link = db.scalars(
                select(TabletLink)
                .where(TabletLink.station_id == station.id, TabletLink.revoked_at.is_(None))
                .order_by(TabletLink.created_at.desc())
            ).first()
            valid = link is not None and link.expires_at > now
            occ = q.occupant(db, station, now)
            out.append({
                "station": station.name,
                "label": station.label,
                "has_link": valid,
                "link_expired": link is not None and not valid,
                "link_created_at": q.iso(link.created_at) if link else None,
                "link_expires_at": q.iso(link.expires_at) if link else None,
                "last_seen_at": q.iso(link.last_seen_at) if link and link.last_seen_at else None,
                "online": bool(link and link.last_seen_at and now - link.last_seen_at <= timedelta(seconds=30)),
                "occupant": None if occ is None else {
                    "shift_id": occ.shift_id, "seq": occ.seq, "subject_id": occ.subject_id,
                },
                # Ringkasan KSS/SP-7 penghuni (K3, kartu meja di Monitor).
                "questionnaire": None if occ is None else reporting.participant_panel(db, occ, now),
            })
        return out


@router.get("/tablets")
async def list_tablets() -> list[dict]:
    """Status tablet per meja: tautan, online (permintaan terakhir ≤ 30 dtk), penghuni, dan status KSS/SP-7-nya."""
    return await run_in_threadpool(_list, utc_now())


def _issue(station_name: str) -> dict:
    settings = get_settings()
    now = utc_now()
    with Session(get_engine(), expire_on_commit=False) as db:
        stations = {s.name: s for s in sync_stations(db, settings.stations)}
        station = stations.get(station_name)
        if station is None:
            raise HTTPException(404, detail=f"Meja {station_name} tidak dikenal")
        token = q.issue_tablet_link(db, settings, station, now)
        return {
            "station": station.name,
            "label": station.label,
            "token": token,
            "tablet_url_path": f"/p/#s={token}",
            "expires_at": q.iso(now + timedelta(hours=settings.tablet_link_ttl_hours)),
        }


@router.post("/stations/{station_name}/tablet-link", status_code=201)
async def issue_tablet_link(station_name: str) -> dict:
    """Tautan tablet baru untuk meja ini (tautan lama dicabut). Token hanya ditampilkan sekali."""
    return await run_in_threadpool(_issue, station_name)
