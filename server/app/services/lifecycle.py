"""Lifecycle shift: start, ganti sesi, auto-stop, finalisasi, dan rekonsiliasi.

- Sesi 1 dan auto-stop dihitung dari segmen pertama, bukan dari klik Start.
- Timer berjalan di loop server dan dipulihkan dari database setelah restart.
- Kamera wajah wajib saat start; bila satu gagal, semua dihentikan dan shift kembali `prepared`.
- Kamera atas opsional: gagal merekam tidak membatalkan shift.
- Ganti sesi menukar subjek antarmeja dan memotong rekaman semua kamera.
- Stop manual dan otomatis memakai prosedur yang sama; semua aksi idempoten.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.models import (
    EventSource,
    RecordingSegment,
    SegmentStatus,
    Shift,
    ShiftAssignment,
    ShiftStatus,
    StopReason,
)
from app.services import questionnaire
from app.services.events import record_event
from app.services.hooks import SEGMENT_NAME_RE, recording_shift, resolve_segment
from app.services.mediamtx import MediaMTXClient, MediaMTXError
from app.services.organize import organize_shift
from app.services.shifts import ShiftConflict, ShiftError, ShiftNotFound
from app.services.stations import sync_stations
from app.timeutil import utc_now

logger = logging.getLogger(__name__)

# Bila hook segmen pertama tidak datang, auto-stop tetap dipasang setelah batas ini
FIRST_SEGMENT_TIMEOUT_S = 30
# Jeda setelah record:false agar hook segmen terakhir sempat masuk
STOP_GRACE_S = 3
# Batas menunggu segmen terakhir sebelum diselesaikan dari disk
FINALIZE_TIMEOUT_S = 60
# Selang cek bahwa MediaMTX masih merekam (PATCH hilang saat MediaMTX restart)
VERIFY_INTERVAL_S = 5
MANIFEST_NAME = "manifest.json"


class ShiftUnavailable(ShiftError):
    """Prasyarat luar (MediaMTX, stream) tidak terpenuhi."""

    status = 503


def record_path(settings: Settings, shift_id: str) -> str:
    """`recordPath` per shift; `%z` wajib karena nama file memakai jam lokal."""
    root = settings.resolved_recordings_dir.as_posix().rstrip("/")
    return f"{root}/{shift_id}/%path_%Y-%m-%d_%H-%M-%S-%f_%z"


def _session() -> Session:
    return Session(get_engine(), expire_on_commit=False)


def _require(db: Session, shift_id: str) -> Shift:
    shift = db.get(Shift, shift_id)
    if shift is None:
        raise ShiftNotFound(f"Shift {shift_id} tidak ditemukan")
    return shift


def _assignments(db: Session, shift_id: str) -> list[ShiftAssignment]:
    return list(
        db.scalars(
            select(ShiftAssignment)
            .where(ShiftAssignment.shift_id == shift_id)
            .order_by(ShiftAssignment.seq, ShiftAssignment.station_id)
        )
    )


def _plan(assignments: list[ShiftAssignment], seq: int) -> dict[str, str]:
    return {a.station.name: a.subject_id for a in assignments if a.seq == seq}


def current_seq(assignments: list[ShiftAssignment]) -> int | None:
    """Nomor sesi yang sedang berjalan."""
    running = [a.seq for a in assignments if a.starts_at is not None and a.ends_at is None]
    return max(running) if running else None


def max_duration(shift: Shift) -> timedelta:
    """Batas durasi shift; bila kolom kosong memakai ATC_SHIFT_MAX_HOURS."""
    minutes = shift.max_duration_min or get_settings().shift_max_hours * 60
    return timedelta(minutes=minutes)


# ---------------------------------------------------------------------------
# Segmen pertama → jadwal
# ---------------------------------------------------------------------------


def mark_first_segment(db: Session, shift: Shift, at: datetime, source: str) -> bool:
    """Mulai sesi 1 dan pasang auto-stop. Tidak commit.

    Hook kedua meja datang hampir bersamaan; UPDATE bersyarat memastikan hanya satu yang menang.
    """
    auto_stop_at = at + max_duration(shift)
    claimed = db.execute(
        update(Shift)
        .where(
            Shift.shift_id == shift.shift_id,
            Shift.status == ShiftStatus.RECORDING.value,
            Shift.first_segment_at.is_(None),
        )
        .values(first_segment_at=at, auto_stop_at=auto_stop_at)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        db.expire(shift)  # pemanggil lain sudah memasang jadwal
        return False
    db.expire(shift, ["first_segment_at", "auto_stop_at"])
    for a in _assignments(db, shift.shift_id):
        if a.seq == 1:
            a.starts_at = at
    record_event(
        db,
        type="recording_started",
        source=EventSource.SYSTEM,
        shift_id=shift.shift_id,
        payload={
            "first_segment_at": at.isoformat(),
            "auto_stop_at": auto_stop_at.isoformat(),
            "max_duration_min": round(max_duration(shift).total_seconds() / 60),
            "source": source,
        },
    )
    return True


# ---------------------------------------------------------------------------
# Manifest: folder dataset bisa dibaca tanpa database
# ---------------------------------------------------------------------------


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def build_manifest(db: Session, shift_id: str) -> dict:
    shift = _require(db, shift_id)
    stations = {s.id: s for s in sync_stations(db, get_settings().stations)}
    assignments = _assignments(db, shift_id)
    segments = list(
        db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == shift_id).order_by(RecordingSegment.id))
    )
    events = shift.events
    return {
        "manifest_version": 1,
        "generated_at": utc_now().isoformat(),
        "shift": {
            "shift_id": shift.shift_id,
            "label": shift.label,
            "note": shift.note,
            "status": shift.status,
            "test_mode": shift.test_mode,
            "session_duration_min": shift.session_duration_min,
            "sessions_per_shift": shift.sessions_per_shift,
            "max_duration_min": shift.max_duration_min,
            "created_at": _iso(shift.created_at),
            "start_requested_at": _iso(shift.start_requested_at),
            "first_segment_at": _iso(shift.first_segment_at),
            "swap_at": _iso(shift.swap_at),
            "auto_stop_at": _iso(shift.auto_stop_at),
            "stop_requested_at": _iso(shift.stop_requested_at),
            "finalized_at": _iso(shift.finalized_at),
            "stop_reason": shift.stop_reason,
            "error_message": shift.error_message,
            "recording_dir": shift.recording_dir,
        },
        "time_reference": "Semua waktu UTC, jam server (chrony). Nama file segmen memakai jam lokal server + zona (%z).",
        "assignments": [
            {
                "seq": a.seq,
                "station": stations[a.station_id].name if a.station_id in stations else a.station_id,
                "subject_id": a.subject_id,
                "starts_at": _iso(a.starts_at),
                "ends_at": _iso(a.ends_at),
            }
            for a in assignments
        ],
        "segments": [
            {
                "station": stations[s.station_id].name if s.station_id in stations else s.station_id,
                "camera": s.camera,
                "file_path": s.file_path,
                "status": s.status,
                "file_start_at": _iso(s.file_start_at),
                "hook_received_at": _iso(s.created_at),
                "completed_at": _iso(s.completed_at),
                "duration_s": s.duration_s,
                "size_bytes": s.size_bytes,
            }
            for s in segments
        ],
        "events": [
            {
                "id": e.id,
                "type": e.type,
                "source": e.source,
                "station": stations[e.station_id].name if e.station_id in stations else None,
                "server_ts": _iso(e.server_ts),
                "client_ts": _iso(e.client_ts),
                "payload": e.payload,
            }
            for e in events
        ],
    }


def _write_manifest(settings: Settings, folder_name: str, manifest: dict) -> Path:
    folder = settings.resolved_recordings_dir / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / MANIFEST_NAME
    tmp = folder / f".{MANIFEST_NAME}.tmp"
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)  # atomik
    return target


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


class Lifecycle:
    """Satu instans per aplikasi (`app.state.lifecycle`); semua aksi diserialkan oleh lock."""

    def __init__(self, get_mediamtx: Callable[[], MediaMTXClient]) -> None:
        self._get_mediamtx = get_mediamtx
        self._lock = asyncio.Lock()
        self._last_verify: datetime | None = None

    @property
    def mediamtx(self) -> MediaMTXClient:
        return self._get_mediamtx()

    # ---- Start ---------------------------------------------------------------

    async def start(self, shift_id: str, now: datetime | None = None) -> None:
        async with self._lock:
            settings = get_settings()
            stations = await run_in_threadpool(self._precheck_start, shift_id)
            await self._check_streams(stations)
            await run_in_threadpool(self._claim_start, shift_id, now or utc_now())
            started: list[str] = []
            try:
                for name in stations:
                    await self.mediamtx.patch_path_config(
                        name, {"record": True, "recordPath": record_path(settings, shift_id)}
                    )
                    started.append(name)
            except MediaMTXError as exc:
                await self._abort_start(shift_id, settings.camera_paths, started, str(exc))
                raise ShiftUnavailable(f"Start dibatalkan, tidak ada meja yang dibiarkan merekam: {exc}") from exc
            await self._start_optional_cameras(shift_id, stations)
            self._last_verify = now or utc_now()

    async def _start_optional_cameras(self, shift_id: str, required: list[str]) -> None:
        """Kamera atas direkam begitu stream muncul; gagal dicoba lagi oleh `_ensure_recording`."""
        settings = get_settings()
        errors = {}
        for name in settings.camera_paths:
            if name in required:
                continue
            try:
                await self.mediamtx.patch_path_config(
                    name, {"record": True, "recordPath": record_path(settings, shift_id)}
                )
            except MediaMTXError as exc:
                errors[name] = str(exc)
        if errors:
            logger.warning("Shift %s: kamera opsional belum bisa direkam: %s", shift_id, errors)

            def log() -> None:
                with _session() as db:
                    record_event(db, type="optional_camera_record_failed", source=EventSource.SYSTEM,
                                 shift_id=shift_id, payload={"errors": errors})
                    db.commit()

            await run_in_threadpool(log)

    def _precheck_start(self, shift_id: str) -> list[str]:
        settings = get_settings()
        with _session() as db:
            shift = _require(db, shift_id)
            if shift.status != ShiftStatus.PREPARED.value:
                raise ShiftConflict(f"Shift berstatus {shift.status}; hanya shift prepared yang bisa di-start")
            other = recording_shift(db)
            if other is not None:
                raise ShiftConflict(f"Shift {other.shift_id} ({other.label}) masih {other.status}")
            free_gb, _ = disk_gb(settings)
            if free_gb < settings.min_free_disk_gb:
                raise ShiftConflict(
                    f"Sisa disk {free_gb:.1f} GB di bawah ambang {settings.min_free_disk_gb:g} GB (ATC_MIN_FREE_DISK_GB)"
                )
            return [s.name for s in sync_stations(db, settings.stations)]

    async def _check_streams(self, stations: list[str]) -> None:
        """Hanya kamera wajah yang wajib tersedia."""
        try:
            paths = await self.mediamtx.list_paths()
        except MediaMTXError as exc:
            raise ShiftUnavailable(str(exc)) from exc
        missing = [name for name in stations if not (paths.get(name) or {}).get("available")]
        if missing:
            raise ShiftUnavailable(f"Stream belum tersedia: {', '.join(missing)}. Cek kamera/FFmpeg meja tersebut.")

    def _claim_start(self, shift_id: str, now: datetime) -> None:
        with _session() as db:
            shift = _require(db, shift_id)
            if shift.status != ShiftStatus.PREPARED.value:
                raise ShiftConflict(f"Shift berstatus {shift.status}")
            shift.status = ShiftStatus.RECORDING.value  # memasang recording_lock (unik)
            shift.start_requested_at = now
            shift.recording_dir = shift_id
            shift.error_message = None
            record_event(db, type="shift_start_requested", source=EventSource.ADMIN, shift_id=shift_id)
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise ShiftConflict("Ada shift lain yang sedang merekam") from exc

    async def _abort_start(self, shift_id: str, stations: list[str], started: list[str], reason: str) -> None:
        errors = {}
        for name in stations:  # semua kamera, bukan hanya yang tercatat berhasil
            try:
                await self.mediamtx.patch_path_config(name, {"record": False})
            except MediaMTXError as exc:
                errors[name] = str(exc)

        def revert() -> None:
            with _session() as db:
                shift = _require(db, shift_id)
                shift.status = ShiftStatus.PREPARED.value
                shift.start_requested_at = None
                shift.error_message = f"Start gagal: {reason}"
                record_event(
                    db,
                    type="shift_start_failed",
                    source=EventSource.SYSTEM,
                    shift_id=shift_id,
                    payload={"reason": reason, "stations_started": started, "stop_errors": errors},
                )
                db.commit()

        logger.error("Start shift %s gagal: %s (meja sempat merekam: %s)", shift_id, reason, started)
        await run_in_threadpool(revert)

    # ---- Stop ----------------------------------------------------------------

    async def stop(self, shift_id: str, reason: StopReason = StopReason.MANUAL, now: datetime | None = None) -> None:
        async with self._lock:
            await self._stop_locked(shift_id, reason, now or utc_now())

    async def _stop_locked(self, shift_id: str, reason: StopReason, now: datetime) -> None:
        begun = await run_in_threadpool(self._begin_stop, shift_id, reason, now)
        if not begun:
            return  # sudah stopping/finalized: idempoten
        await self._ensure_record_off(shift_id)

    def _begin_stop(self, shift_id: str, reason: StopReason, now: datetime) -> bool:
        with _session() as db:
            shift = _require(db, shift_id)
            if shift.status in (ShiftStatus.STOPPING.value, ShiftStatus.FINALIZED.value):
                return False
            if shift.status != ShiftStatus.RECORDING.value:
                raise ShiftConflict(f"Shift berstatus {shift.status}; tidak sedang merekam")
            # Auto-stop memakai waktu terjadwal sebagai waktu efektif
            effective = shift.auto_stop_at if reason == StopReason.AUTO_DURATION and shift.auto_stop_at else now
            shift.status = ShiftStatus.STOPPING.value
            shift.stop_requested_at = now
            shift.stop_reason = reason.value
            for a in _assignments(db, shift_id):
                if a.starts_at is not None and a.ends_at is None:
                    a.ends_at = effective
            record_event(
                db,
                type="stop_requested",
                source=EventSource.ADMIN if reason == StopReason.MANUAL else EventSource.SYSTEM,
                shift_id=shift_id,
                payload={
                    "reason": reason.value,
                    "effective_at": effective.isoformat(),
                    "delay_s": round((now - effective).total_seconds(), 3),
                },
            )
            db.commit()
            return True

    async def _ensure_record_off(self, shift_id: str) -> bool:
        """PATCH record:false ke semua kamera. True bila semua kamera dipastikan berhenti."""
        ok = True
        for name in get_settings().camera_paths:
            try:
                conf = await self.mediamtx.get_path_config(name)
                if conf.get("record"):
                    await self.mediamtx.patch_path_config(name, {"record": False})
            except MediaMTXError as exc:
                ok = False
                logger.error("Gagal menghentikan rekaman %s (shift %s): %s", name, shift_id, exc)
        return ok

    # ---- Tick (loop latar) ----------------------------------------------------

    async def tick(self, now: datetime | None = None, force_verify: bool = False) -> None:
        async with self._lock:
            now = now or utc_now()
            state = await run_in_threadpool(self._advance, now)
            if state is None:
                return
            shift_id, status, due_stop = state
            if due_stop:
                await self._stop_locked(shift_id, StopReason.AUTO_DURATION, now)
                status = ShiftStatus.STOPPING.value
            if status == ShiftStatus.RECORDING.value:
                if force_verify or self._last_verify is None or (now - self._last_verify).total_seconds() >= VERIFY_INTERVAL_S:
                    self._last_verify = now
                    await self._ensure_recording(shift_id)
            elif status == ShiftStatus.STOPPING.value:
                confirmed = await self._ensure_record_off(shift_id)
                await run_in_threadpool(self._try_finalize, shift_id, now, confirmed)

    def _advance(self, now: datetime) -> tuple[str, str, bool] | None:
        """Bagian database tick: fallback segmen pertama dan cek auto-stop."""
        with _session() as db:
            shift = recording_shift(db)
            if shift is None:
                return None
            if shift.status == ShiftStatus.RECORDING.value:
                if shift.first_segment_at is None:
                    self._first_segment_fallback(db, shift, now)
                db.commit()
                due = shift.auto_stop_at is not None and now >= shift.auto_stop_at
                return shift.shift_id, shift.status, due
            return shift.shift_id, shift.status, False

    def _first_segment_fallback(self, db: Session, shift: Shift, now: datetime) -> None:
        started = shift.start_requested_at or now
        if (now - started).total_seconds() < FIRST_SEGMENT_TIMEOUT_S:
            return
        earliest = db.scalars(
            select(RecordingSegment.file_start_at)
            .where(RecordingSegment.shift_id == shift.shift_id, RecordingSegment.file_start_at.is_not(None))
            .order_by(RecordingSegment.file_start_at)
        ).first()
        at = earliest or started
        logger.warning("Shift %s: hook segmen pertama tidak datang; jadwal dipasang dari %s", shift.shift_id, at)
        mark_first_segment(db, shift, at, source="fallback_segmen_di_db" if earliest else "fallback_waktu_start")

    # ---- Ganti sesi ---------------------------------------------------------------

    async def change_session(self, shift_id: str, expected_seq: int, now: datetime | None = None) -> None:
        """Kedua ATC bertukar meja dan sesi berikutnya dimulai sekarang.

        `expected_seq` mencegah klik ganda melompati satu sesi.
        """
        async with self._lock:
            now = now or utc_now()
            changed = await run_in_threadpool(self._change_session, shift_id, expected_seq, now)
            if changed:
                await self._cut_recording(shift_id, "session_changed", now)

    async def _cut_recording(self, shift_id: str, reason: str, now: datetime) -> None:
        """Tutup segmen lama dan buka segmen baru di semua kamera yang merekam.

        Gagal tidak membatalkan Ganti sesi; `_ensure_recording` menyalakan lagi kamera yang berhenti.
        """
        settings = get_settings()
        expected = record_path(settings, shift_id)
        cut: list[str] = []
        errors: dict[str, str] = {}
        for name in settings.camera_paths:
            try:
                conf = await self.mediamtx.get_path_config(name)
                if not conf.get("record"):
                    continue
                await self.mediamtx.patch_path_config(name, {"record": False})
                await self.mediamtx.patch_path_config(name, {"record": True, "recordPath": expected})
                cut.append(name)
            except MediaMTXError as exc:
                errors[name] = str(exc)
                logger.error("Gagal memotong rekaman %s (shift %s): %s", name, shift_id, exc)

        def log() -> None:
            with _session() as db:
                record_event(db, type="recording_cut", source=EventSource.SYSTEM, shift_id=shift_id,
                             payload={"reason": reason, "at": now.isoformat(), "paths": cut, "errors": errors})
                db.commit()

        await run_in_threadpool(log)

    def _change_session(self, shift_id: str, expected_seq: int, now: datetime) -> bool:
        """False bila sesi sudah diganti oleh klik sebelumnya."""
        with _session() as db:
            shift = _require(db, shift_id)
            if shift.status != ShiftStatus.RECORDING.value:
                raise ShiftConflict(f"Shift berstatus {shift.status}; tidak sedang merekam")
            assignments = _assignments(db, shift_id)
            current = current_seq(assignments)
            if current is None:
                raise ShiftConflict("Sesi 1 belum dimulai: tunggu rekaman benar-benar berjalan (segmen pertama)")
            if current == expected_seq + 1:
                return False  # sudah diganti oleh klik sebelumnya: idempoten
            if current != expected_seq:
                raise ShiftConflict(
                    f"Sesi yang berjalan sekarang sesi {current}, bukan sesi {expected_seq}. Muat ulang halaman."
                )
            running = sorted((a for a in assignments if a.seq == current), key=lambda a: a.station_id)
            if len(running) != 2 or running[0].station_id == running[1].station_id:
                raise ShiftConflict(f"Penugasan sesi {current} tidak lengkap; ganti sesi butuh dua meja terisi")
            nxt = current + 1
            # Subjek meja A pindah ke meja B dan sebaliknya
            swapped = [running[1].subject_id, running[0].subject_id]
            for a in running:
                a.ends_at = now
            for a, subject_id in zip(running, swapped, strict=True):
                db.add(ShiftAssignment(shift_id=shift_id, seq=nxt, station_id=a.station_id,
                                       subject_id=subject_id, starts_at=now))
            shift.sessions_per_shift = nxt
            db.flush()
            plan = _assignments(db, shift_id)
            record_event(
                db,
                type="session_changed",
                source=EventSource.ADMIN,
                shift_id=shift_id,
                payload={
                    "effective_at": now.isoformat(),
                    "from_seq": current,
                    "to_seq": nxt,
                    "session_duration_s": round((now - min(a.starts_at for a in running)).total_seconds(), 3),
                    "previous": _plan(plan, current),
                    "next": _plan(plan, nxt),
                },
            )
            db.commit()
            return True

    async def _ensure_recording(self, shift_id: str) -> None:
        """Nyalakan lagi rekaman yang hilang setelah MediaMTX restart."""
        settings = get_settings()
        for name in settings.camera_paths:
            try:
                conf = await self.mediamtx.get_path_config(name)
                expected = record_path(settings, shift_id)
                if conf.get("record") and conf.get("recordPath") == expected:
                    continue
                # File yang sedang ditulis sebelum MediaMTX mati tidak akan mendapat hook selesai
                await run_in_threadpool(self._close_abandoned, shift_id, name, utc_now())
                await self.mediamtx.patch_path_config(name, {"record": True, "recordPath": expected})
            except MediaMTXError as exc:
                logger.error("Tidak bisa memastikan rekaman %s (shift %s): %s", name, shift_id, exc)
                continue

            def log(name: str = name, conf: dict = conf) -> None:
                with _session() as db:
                    station_name = settings.path_info(name)[0]
                    station = next(s for s in sync_stations(db, settings.stations) if s.name == station_name)
                    record_event(
                        db,
                        type="recording_resumed",
                        source=EventSource.SYSTEM,
                        shift_id=shift_id,
                        station_id=station.id,
                        payload={"path": name, "found_record": conf.get("record"),
                                 "found_record_path": conf.get("recordPath")},
                    )
                    db.commit()

            logger.warning("Rekaman %s tidak aktif di MediaMTX (shift %s); dinyalakan ulang", name, shift_id)
            await run_in_threadpool(log)

    # ---- Finalisasi -------------------------------------------------------------

    def _try_finalize(self, shift_id: str, now: datetime, record_off_confirmed: bool) -> None:
        settings = get_settings()
        with _session() as db:
            shift = _require(db, shift_id)
            if shift.status != ShiftStatus.STOPPING.value:
                return
            elapsed = (now - (shift.stop_requested_at or now)).total_seconds()
            writing = list(
                db.scalars(
                    select(RecordingSegment).where(
                        RecordingSegment.shift_id == shift_id,
                        RecordingSegment.status == SegmentStatus.WRITING.value,
                    )
                )
            )
            problems: list[str] = []
            if not (record_off_confirmed and not writing and elapsed >= STOP_GRACE_S):
                if elapsed < FINALIZE_TIMEOUT_S:
                    return  # tunggu hook segmen terakhir
                if not record_off_confirmed:
                    problems.append("MediaMTX tidak bisa dipastikan berhenti merekam")
                for seg in writing:
                    problems += _close_from_disk(db, settings, seg, now, "finalize_timeout")

            if problems:
                shift.status = ShiftStatus.ERROR.value
                shift.error_message = "; ".join(problems)
                record_event(db, type="finalize_failed", source=EventSource.SYSTEM, shift_id=shift_id,
                             payload={"problems": problems})
                logger.error("Finalisasi shift %s bermasalah: %s", shift_id, problems)
            else:
                shift.status = ShiftStatus.FINALIZED.value
                shift.finalized_at = now
                record_event(db, type="shift_finalized", source=EventSource.SYSTEM, shift_id=shift_id)
            db.commit()
            if shift.status == ShiftStatus.FINALIZED.value:
                # Gagal merapikan tidak menggagalkan shift; file tetap di lokasi yang tercatat
                try:
                    problems = organize_shift(db, settings, shift)["problems"]
                except OSError as exc:
                    db.rollback()
                    problems = [str(exc)]
                if problems:
                    logger.error("Penataan rekaman shift %s bermasalah: %s", shift_id, problems)
            try:
                _write_manifest(settings, shift.recording_dir or shift_id, build_manifest(db, shift_id))
            except OSError as exc:
                shift.status = ShiftStatus.ERROR.value
                shift.finalized_at = None
                shift.error_message = f"Manifest gagal ditulis: {exc}"
                record_event(db, type="finalize_failed", source=EventSource.SYSTEM, shift_id=shift_id,
                             payload={"problems": [shift.error_message]})
                db.commit()
                logger.error("Manifest shift %s gagal ditulis: %s", shift_id, exc)

    @staticmethod
    def _close_abandoned(shift_id: str, path_name: str, now: datetime) -> None:
        """Tutup segmen kamera ini yang masih `writing` saat MediaMTX tidak lagi merekamnya."""
        settings = get_settings()
        info = settings.path_info(path_name)
        if info is None:
            return
        with _session() as db:
            station = next((s for s in sync_stations(db, settings.stations) if s.name == info[0]), None)
            if station is None:
                return
            segments = db.scalars(select(RecordingSegment).where(
                RecordingSegment.shift_id == shift_id,
                RecordingSegment.station_id == station.id,
                RecordingSegment.camera == info[1],
                RecordingSegment.status == SegmentStatus.WRITING.value,
            )).all()
            for seg in segments:
                problems = _close_from_disk(db, settings, seg, now, "mediamtx_restarted")
                if problems:
                    logger.error("Segmen yatim %s: %s", seg.file_path, problems)
            db.commit()

    # ---- Rekonsiliasi saat startup ------------------------------------------------

    async def reconcile(self, now: datetime | None = None) -> None:
        """Cocokkan shift recording/stopping dengan file di disk dan MediaMTX."""
        now = now or utc_now()
        shift_id = await run_in_threadpool(self._scan_disk, now)
        if shift_id is not None:
            await self.tick(now, force_verify=True)

    def _scan_disk(self, now: datetime) -> str | None:
        settings = get_settings()
        with _session() as db:
            shift = recording_shift(db)
            if shift is None:
                return None
            stations = {s.name: s for s in sync_stations(db, settings.stations)}
            folder = settings.resolved_recordings_dir / shift.shift_id
            known = {
                s.file_path: s
                for s in db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == shift.shift_id))
            }
            files = sorted(p for p in folder.glob("*.mp4") if SEGMENT_NAME_RE.fullmatch(p.name)) if folder.is_dir() else []
            newest = {}
            for p in files:  # urut nama = urut waktu
                newest[SEGMENT_NAME_RE.fullmatch(p.name).group("path")] = p.name
            found = []
            for p in files:
                path_name = SEGMENT_NAME_RE.fullmatch(p.name).group("path")
                info = settings.path_info(path_name)
                if info is None or info[0] not in stations:
                    continue
                rel = f"{shift.shift_id}/{p.name}"
                still_open = shift.status == ShiftStatus.RECORDING.value and newest.get(path_name) == p.name
                seg = known.get(rel)
                if seg is None:
                    ref = resolve_segment(settings, path_name, p.as_posix())
                    seg = RecordingSegment(
                        shift_id=shift.shift_id,
                        station_id=stations[info[0]].id,
                        camera=info[1],
                        file_path=rel,
                        file_start_at=ref.file_start_at,
                        status=SegmentStatus.WRITING.value,
                    )
                    db.add(seg)
                    found.append(rel)
                if seg.status == SegmentStatus.WRITING.value and not still_open:
                    seg.status = SegmentStatus.COMPLETE.value
                    seg.completed_at = now
                    seg.size_bytes = p.stat().st_size
            record_event(
                db,
                type="reconciled",
                source=EventSource.SYSTEM,
                shift_id=shift.shift_id,
                payload={"status": shift.status, "segments_found_on_disk": found},
            )
            face = [p for p in files if SEGMENT_NAME_RE.fullmatch(p.name).group("path") in stations]
            if shift.status == ShiftStatus.RECORDING.value and shift.first_segment_at is None and face:
                first = resolve_segment(settings, SEGMENT_NAME_RE.fullmatch(face[0].name).group("path"), face[0].as_posix())
                mark_first_segment(db, shift, first.file_start_at or shift.start_requested_at or now, "rekonsiliasi_disk")
            db.commit()
            logger.warning("Rekonsiliasi shift %s (%s): %d segmen ditemukan di disk", shift.shift_id, shift.status, len(found))
            return shift.shift_id


def _close_from_disk(db: Session, settings: Settings, seg: RecordingSegment, now: datetime, reason: str) -> list[str]:
    """Tutup segmen dari file di disk bila hook selesai tidak datang.

    Durasi diperkirakan dari waktu tulis terakhir file dikurangi awal file.
    """
    path = settings.resolved_recordings_dir / seg.file_path
    try:
        stat = path.stat()
    except OSError:
        return [f"segmen {seg.file_path} tidak ditemukan di disk"]
    seg.status = SegmentStatus.COMPLETE.value
    seg.completed_at = now
    seg.size_bytes = stat.st_size
    if seg.duration_s is None and seg.file_start_at is not None:
        last_write = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
        seg.duration_s = round(max(0.0, (last_write - seg.file_start_at).total_seconds()), 3)
    record_event(db, type="segment_completed_from_disk", source=EventSource.SYSTEM, shift_id=seg.shift_id,
                 station_id=seg.station_id, payload={"file_path": seg.file_path, "size_bytes": stat.st_size,
                                                     "duration_s_estimated": seg.duration_s, "reason": reason})
    return []


def disk_gb(settings: Settings) -> tuple[float, float]:
    """(sisa, total) GB disk folder rekaman, atau induk terdekat bila folder belum ada."""
    path = settings.resolved_recordings_dir
    existing = next((p for p in (path, *path.parents) if p.exists()), Path.cwd())
    usage = shutil.disk_usage(existing)
    return usage.free / 1024**3, usage.total / 1024**3


async def run_loop(lifecycle: Lifecycle, interval_s: float = 1.0) -> None:
    """Rekonsiliasi sekali, lalu tick tiap detik. Error dicatat tanpa menghentikan loop."""
    try:
        await lifecycle.reconcile()
    except Exception:  # noqa: BLE001
        logger.exception("Rekonsiliasi saat startup gagal")
    while True:
        await asyncio.sleep(interval_s)
        try:
            await lifecycle.tick()
        except Exception:  # noqa: BLE001
            logger.exception("Tick lifecycle gagal")
        try:
            # Setelah lifecycle, karena kuesioner memakai mulai/akhir sesi dari tick ini
            await run_in_threadpool(_questionnaire_tick)
        except Exception:  # noqa: BLE001
            logger.exception("Tick kuesioner gagal")


def _questionnaire_tick() -> None:
    with _session() as db:
        questionnaire.tick(db, utc_now())

