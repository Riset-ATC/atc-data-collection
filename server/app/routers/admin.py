"""Endpoint admin. Semua route di router ini wajib login (dependency tingkat router).

Endpoint subjek dan shift ada di `routers/shifts.py`.
"""

from datetime import datetime, timedelta, timezone

import time
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app import __version__
from app.auth import LIVE_TOKEN_TTL_S, ensure_auth_configured, issue_live_token, require_admin
from app.config import TOP_SUFFIX, get_settings
from app.db import get_engine, schema_status
from app.models import AdminAccount, Camera, RecordingSegment, SegmentStatus, SessionEvent, ShiftAssignment, Station
from app.schemas import EventOut
from app.services.fps import FpsProbe
from app.services.hooks import recording_shift
from app.services.lifecycle import disk_gb
from app.services.mediamtx import MediaMTXClient, MediaMTXError, summarize_path
from app.services.stations import sync_stations
from app.timeutil import utc_now

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/system")
def system_status() -> dict:
    """Disk rekaman, versi, database, dan jam server untuk halaman Sistem."""
    settings = get_settings()
    recordings_dir = settings.resolved_recordings_dir
    free_gb, total_gb = disk_gb(settings)
    return {
        "version": __version__,
        "server_time_utc": utc_now().isoformat(),
        "database": schema_status(),
        "test_mode": settings.test_mode,
        "disk": {
            "recordings_dir": str(recordings_dir),
            "total_gb": round(total_gb, 2),
            "free_gb": round(free_gb, 2),
            "min_free_gb": settings.min_free_disk_gb,
            "enough": free_gb >= settings.min_free_disk_gb,
        },
    }


# ---- Meja dan status stream ----------------------------------------------------


def _stations_snapshot() -> list[dict]:
    """Bagian database: meja dan subjek yang sedang duduk."""
    settings = get_settings()
    with Session(get_engine()) as db:
        stations = sync_stations(db, settings.stations)
        shift = recording_shift(db)
        current: dict[int, dict] = {}
        if shift is not None:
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
                    "seq": a.seq,
                    "subject_id": a.subject_id,
                    "subject_note": a.subject.note,
                }
        recording: dict[int, dict] = {}
        if shift is not None:
            # Statistik segmen shift yang sedang merekam
            rows = db.execute(
                select(
                    RecordingSegment.station_id,
                    RecordingSegment.camera,
                    func.count(RecordingSegment.id),
                    func.coalesce(func.sum(RecordingSegment.size_bytes), 0),
                    func.sum(case((RecordingSegment.status == SegmentStatus.WRITING.value, 1), else_=0)),
                    func.max(RecordingSegment.created_at),
                )
                .where(RecordingSegment.shift_id == shift.shift_id)
                .group_by(RecordingSegment.station_id, RecordingSegment.camera)
            )
            for station_id, camera, count, total, writing, last in rows:
                recording[(station_id, camera)] = {
                    "segments": count,
                    "completed_bytes": int(total or 0),
                    "writing": int(writing or 0),
                    "last_segment_at": last.replace(tzinfo=timezone.utc).isoformat() if last else None,
                }
        # Event stream terakhir per kamera, untuk "terputus sejak ...".
        # Event tanpa payload.path dianggap kamera wajah.
        last_stream: dict[str, dict] = {}
        for station in stations:
            events = db.scalars(
                select(SessionEvent)
                .where(
                    SessionEvent.station_id == station.id,
                    SessionEvent.type.in_(["stream_available", "stream_unavailable"]),
                )
                .order_by(SessionEvent.id.desc())
                .limit(20)
            )
            for ev in events:
                path = (ev.payload or {}).get("path") or station.name
                last_stream.setdefault(path, {"type": ev.type, "at": ev.server_ts.isoformat()})

        def rec(station: Station, camera: str) -> dict | None:
            if shift is None:
                return None
            empty = {"segments": 0, "completed_bytes": 0, "writing": 0, "last_segment_at": None}
            return {"shift_id": shift.shift_id, "first_segment_at": _iso(shift.first_segment_at)} | recording.get(
                (station.id, camera), empty
            )

        return [
            {
                "name": s.name,
                "label": s.label,
                "current": current.get(s.id),
                "recording": rec(s, Camera.WAJAH.value),
                "last_stream_event": last_stream.get(s.name),
                # null bila ATC_TOP_CAMERAS=false
                "top": (
                    {
                        "path": s.name + TOP_SUFFIX,
                        "recording": rec(s, Camera.ATAS.value),
                        "last_stream_event": last_stream.get(s.name + TOP_SUFFIX),
                    }
                    if settings.top_cameras
                    else None
                ),
            }
            for s in stations
        ]


def _iso(value) -> str | None:  # noqa: ANN001
    return value.isoformat() if value else None


def get_mediamtx(request: Request) -> MediaMTXClient:
    return request.app.state.mediamtx


@router.get("/stations")
async def stations_status(request: Request, mediamtx: MediaMTXClient = Depends(get_mediamtx)) -> list[dict]:
    """Per meja: label, subjek saat ini, dan status stream. Bila MediaMTX mati, `stream` = null."""
    stations = await run_in_threadpool(_stations_snapshot)
    try:
        paths = await mediamtx.list_paths()
        error = None
    except MediaMTXError as exc:
        paths, error = {}, str(exc)
    fps: FpsProbe = request.app.state.fps

    def stream_for(path: str) -> dict | None:
        if error:
            return None
        summary = summarize_path(paths.get(path))
        reading = fps.current(path) if summary.get("available") else None
        summary["fps"] = reading.fps if reading else None
        summary["fps_measured_at"] = (
            datetime.fromtimestamp(reading.measured_at, timezone.utc).isoformat() if reading else None
        )
        return summary

    for station in stations:
        station["stream"] = stream_for(station["name"])
        station["stream_error"] = error
        if station["top"] is not None:
            station["top"]["stream"] = stream_for(station["top"]["path"])
    return stations


@router.get("/metrics")
def metrics_history(request: Request) -> dict:
    """Riwayat CPU, RAM, dan FPS per kamera untuk grafik halaman Sistem."""
    return request.app.state.metrics.snapshot()


# ---- Event terbaru ---------------------------------------------------------------


def _recent_events(after_id: int | None, limit: int) -> list[EventOut]:
    with Session(get_engine()) as db:
        query = select(SessionEvent).options(selectinload(SessionEvent.station))
        if after_id is not None:
            # Polling: hanya event baru, urut naik
            query = query.where(SessionEvent.id > after_id).order_by(SessionEvent.id).limit(limit)
            events = list(db.scalars(query))
        else:
            events = list(reversed(list(db.scalars(query.order_by(SessionEvent.id.desc()).limit(limit)))))
        return [EventOut.of(e) for e in events]


@router.get("/events", response_model=list[EventOut])
async def recent_events(
    after_id: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
) -> list[EventOut]:
    """Event semua shift, urut naik. Tanpa `after_id`: `limit` event terakhir."""
    return await run_in_threadpool(_recent_events, after_id, limit)


# ---- Token live view ---------------------------------------------------------------


class LiveToken(BaseModel):
    token: str
    expires_at: str


@router.post("/live-token", response_model=LiveToken)
def live_token(account: AdminAccount = Depends(require_admin)) -> LiveToken:
    """Token berumur pendek untuk live view WHEP."""
    settings = get_settings()
    ensure_auth_configured(settings)
    expires = utc_now() + timedelta(seconds=LIVE_TOKEN_TTL_S)
    return LiveToken(token=issue_live_token(settings, account), expires_at=expires.isoformat())


# ---- Log kondisi server (22/12) ---------------------------------------------------------


def condition_log_lines(path: Path, since: str | None) -> Iterator[str]:
    """Baris CSV log kondisi: header sekali, lalu data berkas lama (.1) dan aktif, urut waktu.

    `since` = "YYYY-MM-DD HH:MM:SS" (jam lokal server, sama dengan kolom `waktu`); baris lebih
    lama dilewati (perbandingan teks cukup karena formatnya tetap).
    """
    header_sent = False
    for part in (path.with_name(path.name + ".1"), path):
        try:
            handle = part.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                if line.startswith("waktu;"):
                    if not header_sent:
                        header_sent = True
                        yield line
                    continue
                if since is not None and line[:19] < since:
                    continue
                if not header_sent:  # berkas tanpa header (mis. terpotong): tetap beri header
                    header_sent = True
                    yield "waktu;uptime_s;peristiwa;...\n"
                yield line


@router.get("/system/condition-log.csv")
def condition_log(hours: float | None = Query(default=None, gt=0, le=24 * 366)) -> StreamingResponse:
    """Unduh log kondisi server (CPU, RAM, suhu, daya APU, kamera, USB, jaringan) per 2 detik.

    `hours` = hanya N jam terakhir; tanpa `hours` = seluruh log yang tersimpan.
    """
    path = get_settings().condition_log_path
    if not path.exists() and not path.with_name(path.name + ".1").exists():
        raise HTTPException(404, detail="Log kondisi server belum ada (layanan atc-condition-log belum berjalan)")
    since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - hours * 3600)) if hours else None
    stamp = time.strftime("%Y%m%d-%H%M")
    suffix = f"{hours:g}jam" if hours else "semua"

    def body() -> Iterator[bytes]:
        yield "\ufeff".encode()  # BOM: Excel membaca UTF-8 dengan benar
        batch: list[str] = []
        for line in condition_log_lines(path, since):
            batch.append(line)
            if len(batch) >= 2000:
                yield "".join(batch).encode()
                batch.clear()
        if batch:
            yield "".join(batch).encode()

    return StreamingResponse(
        body(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="kondisi-server_{stamp}_{suffix}.csv"',
            "Cache-Control": "no-store",
        },
    )
