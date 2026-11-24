"""Shift & penugasan meja (C5; arsitektur §5, §8, §17.5; sesi fleksibel 24/11).

1 shift = dua operator di dua meja. Saat shift dibuat, peneliti menentukan subjek untuk
tiap meja di sesi 1. Sesi berikutnya dibuat saat peneliti menekan "Ganti sesi" (kedua
operator bertukar meja, lihat `lifecycle.Lifecycle.change_session`); jumlah sesi tidak
dibatasi. Shift berhenti lewat Stop manual atau batas pengaman `max_duration_min`.
"""

from __future__ import annotations

from datetime import datetime
from threading import Lock

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.models import (
    OPEN_STATUSES,
    STATIONS_PER_SHIFT,
    EventSource,
    SessionEvent,
    Shift,
    ShiftAssignment,
    ShiftStatus,
    Station,
    Subject,
    new_shift_id,
)
from app.services.events import record_event
from app.services.stations import sync_stations

# Durasi sesi acuan dan batas shift yang boleh dipakai di mode uji (menit).
TEST_DURATION_RANGE = (1, 240)
TEST_MAX_DURATION_RANGE = (1, 24 * 60)
_MAX_ID_ATTEMPTS = 5

# Satu worker Uvicorn (arsitektur §17.1): kunci proses cukup untuk membuat cek
# "subjek belum dipakai shift lain" + insert menjadi satu langkah atomik.
_create_lock = Lock()


class ShiftError(Exception):
    """Kesalahan yang ditampilkan ke peneliti. `status` mengikuti kode HTTP."""

    status = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ShiftNotFound(ShiftError):
    status = 404


class ShiftConflict(ShiftError):
    status = 409


class ShiftInvalid(ShiftError):
    status = 422


def _load_options():
    return (
        selectinload(Shift.assignments).selectinload(ShiftAssignment.station),
        selectinload(Shift.assignments).selectinload(ShiftAssignment.subject),
    )


def list_shifts(db: Session, status: ShiftStatus | None = None) -> list[Shift]:
    query = select(Shift).options(*_load_options()).order_by(Shift.created_at.desc(), Shift.shift_id)
    if status is not None:
        query = query.where(Shift.status == status.value)
    return list(db.scalars(query))


def get_shift(db: Session, shift_id: str) -> Shift:
    shift = db.scalars(select(Shift).options(*_load_options()).where(Shift.shift_id == shift_id)).first()
    if shift is None:
        raise ShiftNotFound(f"Shift {shift_id} tidak ditemukan")
    return shift


def list_shift_events(db: Session, shift_id: str) -> list[SessionEvent]:
    get_shift(db, shift_id)
    return list(
        db.scalars(select(SessionEvent).where(SessionEvent.shift_id == shift_id).order_by(SessionEvent.id))
    )


def configured_stations(db: Session, settings: Settings) -> list[Station]:
    """Meja dari `ATC_STATIONS`, disinkronkan ke database (meja lama tidak dihapus)."""
    return sync_stations(db, settings.stations)


def _resolve_duration(settings: Settings, requested: int | None) -> tuple[int, bool]:
    """Durasi sesi + penanda uji. Durasi selain ATC_SESSION_MIN hanya boleh di mode uji."""
    if requested is None or requested == settings.session_min:
        return settings.session_min, False
    if not settings.test_mode:
        raise ShiftInvalid(
            f"Durasi sesi ditetapkan {settings.session_min} menit. "
            "Durasi lain hanya boleh di mode uji (ATC_TEST_MODE=true)."
        )
    low, high = TEST_DURATION_RANGE
    if not low <= requested <= high:
        raise ShiftInvalid(f"Durasi sesi mode uji harus {low}–{high} menit")
    return requested, True


def _resolve_max_duration(settings: Settings, requested: int | None) -> tuple[int, bool]:
    """Batas pengaman shift (menit) + penanda uji. Selain ATC_SHIFT_MAX_HOURS hanya di mode uji."""
    default = settings.shift_max_hours * 60
    if requested is None or requested == default:
        return default, False
    if not settings.test_mode:
        raise ShiftInvalid(
            f"Batas shift ditetapkan {settings.shift_max_hours} jam (ATC_SHIFT_MAX_HOURS). "
            "Nilai lain hanya boleh di mode uji (ATC_TEST_MODE=true)."
        )
    low, high = TEST_MAX_DURATION_RANGE
    if not low <= requested <= high:
        raise ShiftInvalid(f"Batas shift mode uji harus {low}–{high} menit")
    return requested, True


def _subjects_in_open_shifts(db: Session, subject_ids: list[str]) -> dict[str, str]:
    rows = db.execute(
        select(ShiftAssignment.subject_id, Shift.shift_id)
        .join(Shift, Shift.shift_id == ShiftAssignment.shift_id)
        .where(ShiftAssignment.subject_id.in_(subject_ids))
        .where(Shift.status.in_([s.value for s in OPEN_STATUSES]))
    )
    return {subject_id: shift_id for subject_id, shift_id in rows}


def create_shift(
    db: Session,
    settings: Settings,
    *,
    label: str,
    assignments: dict[str, str],
    note: str | None = None,
    session_duration_min: int | None = None,
    max_duration_min: int | None = None,
    questionnaire_intervals: dict | None = None,
) -> Shift:
    """Buat shift `prepared` beserta penugasan sesi 1.

    `assignments` = {nama meja: subject_id} untuk sesi 1. Sesi berikutnya dibuat saat Ganti sesi.
    `session_duration_min` (durasi sesi acuan) dan `max_duration_min` (batas shift) selain
    bawaan hanya di MODE UJI.
    `questionnaire_intervals` (K1): interval kuesioner uji (period/reminder/grace/defer, detik);
    hanya di MODE UJI, sama dengan aturan branch kuesioner.
    """
    stations = configured_stations(db, settings)
    if len(stations) != STATIONS_PER_SHIFT:
        raise ShiftInvalid(
            f"Model shift membutuhkan tepat {STATIONS_PER_SHIFT} meja; konfigurasi ATC_STATIONS "
            f"berisi {len(stations)}."
        )
    names = [s.name for s in stations]
    if set(assignments) != set(names):
        raise ShiftInvalid(f"Isi subjek untuk setiap meja: {', '.join(names)}")
    subject_ids = [assignments[name].strip().upper() for name in names]
    if len(set(subject_ids)) != len(subject_ids):
        raise ShiftInvalid("Satu subjek tidak boleh berada di dua meja sekaligus")

    duration, test_mode = _resolve_duration(settings, session_duration_min)
    max_duration, max_test = _resolve_max_duration(settings, max_duration_min)
    test_mode = test_mode or max_test
    from app.services.questionnaire import QError, create_protocol, resolve_intervals

    try:
        protocol = resolve_intervals(settings, questionnaire_intervals)
    except QError as exc:
        raise ShiftInvalid(exc.message) from exc
    test_mode = test_mode or protocol["test_mode"]

    with _create_lock:
        known = set(db.scalars(select(Subject.subject_id).where(Subject.subject_id.in_(subject_ids))))
        unknown = [s for s in subject_ids if s not in known]
        if unknown:
            raise ShiftInvalid(f"Subjek tidak terdaftar: {', '.join(unknown)}")
        busy = _subjects_in_open_shifts(db, subject_ids)
        if busy:
            detail = ", ".join(f"{subj} (shift {shift})" for subj, shift in busy.items())
            raise ShiftConflict(f"Subjek masih terdaftar di shift yang belum selesai: {detail}")

        for _ in range(_MAX_ID_ATTEMPTS):
            try:
                shift = Shift(
                    shift_id=new_shift_id(),
                    label=label,
                    note=note,
                    status=ShiftStatus.PREPARED.value,
                    session_duration_min=duration,
                    sessions_per_shift=1,
                    max_duration_min=max_duration,
                    test_mode=test_mode,
                )
            except ValueError as exc:  # validasi label/catatan
                raise ShiftInvalid(str(exc)) from exc
            # Hanya sesi 1; sesi berikutnya dibuat saat Ganti sesi (operator bertukar meja).
            for station, subject_id in zip(stations, subject_ids, strict=True):
                shift.assignments.append(ShiftAssignment(seq=1, station_id=station.id, subject_id=subject_id))
            db.add(shift)
            create_protocol(db, shift.shift_id, protocol)
            record_event(
                db,
                type="shift_created",
                source=EventSource.ADMIN,
                shift_id=shift.shift_id,
                payload={
                    "label": shift.label,
                    "session_duration_min": duration,
                    "max_duration_min": max_duration,
                    "test_mode": test_mode,
                    "questionnaire_protocol": {k: v for k, v in protocol.items() if k != "test_mode"},
                    "assignments": {"1": dict(zip(names, subject_ids, strict=True))},
                },
            )
            try:
                db.commit()
            except IntegrityError:
                db.rollback()  # tabrakan shift_id acak (sangat jarang): coba ID lain
                continue
            return get_shift(db, shift.shift_id)
    raise RuntimeError("Gagal membuat shift_id unik")


def cancel_shift(db: Session, shift_id: str) -> Shift:
    """Batalkan shift yang belum direkam. Subjeknya bebas dipakai shift lain."""
    shift = get_shift(db, shift_id)
    if shift.status == ShiftStatus.CANCELLED.value:
        return shift  # idempoten
    if shift.status != ShiftStatus.PREPARED.value:
        raise ShiftConflict(f"Shift berstatus {shift.status}; hanya shift prepared yang bisa dibatalkan")
    shift.status = ShiftStatus.CANCELLED.value
    record_event(db, type="shift_cancelled", source=EventSource.ADMIN, shift_id=shift.shift_id)
    db.commit()
    return shift


def add_external_event(
    db: Session,
    settings: Settings,
    shift_id: str,
    *,
    type: str,
    station: str | None = None,
    payload: dict | None = None,
    client_ts: datetime | None = None,
) -> SessionEvent:
    """Event generik dari modul lain (mis. audio) dengan waktu server (arsitektur §13, §18)."""
    shift = get_shift(db, shift_id)
    station_id = None
    if station is not None:
        by_name = {s.name: s for s in configured_stations(db, settings)}
        if station not in by_name:
            raise ShiftInvalid(f"Meja {station} tidak dikenal")
        station_id = by_name[station].id
    event = record_event(
        db,
        type=type,
        source=EventSource.EXTERNAL,
        shift_id=shift.shift_id,
        station_id=station_id,
        payload=payload,
        client_ts=client_ts,
    )
    db.commit()
    return event
