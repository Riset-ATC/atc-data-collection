"""Model database. Video tidak disimpan di sini; hanya metadata dan path relatif terhadap `ATC_RECORDINGS_DIR`.

Semua waktu adalah jam server dalam UTC. Aturan penting ditegakkan di database:
- format ID subjek dan shift;
- maksimal satu shift `recording`/`stopping` (kolom `recording_lock` unik);
- satu meja dan satu subjek hanya sekali per sesi;
- satu akun admin bersama.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates
from sqlalchemy.types import TypeDecorator

from app.timeutil import ensure_utc, utc_now

STATION_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

# Crockford base32 (tanpa I, L, O, U)
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CROCKFORD_CLASS = "[0-9A-HJKMNP-TV-Z]"
SUBJECT_ID_RE = re.compile(rf"^SUB-{_CROCKFORD_CLASS}{{6}}$")
SHIFT_ID_RE = re.compile(rf"^SH-{_CROCKFORD_CLASS}{{8}}$")

SUBJECT_NOTE_MAX = 80
SHIFT_LABEL_MAX = 48
SHIFT_NOTE_MAX = 200
STATIONS_PER_SHIFT = 2


class UTCDateTime(TypeDecorator):
    """Datetime UTC di SQLite. Datetime tanpa zona ditolak saat ditulis."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        return ensure_utc(value).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)


class Base(DeclarativeBase):
    pass


class ShiftStatus(StrEnum):
    PREPARED = "prepared"
    RECORDING = "recording"
    STOPPING = "stopping"
    FINALIZED = "finalized"
    CANCELLED = "cancelled"
    ERROR = "error"


class StopReason(StrEnum):
    MANUAL = "manual"
    AUTO_DURATION = "auto_duration"
    ERROR = "error"


class EventSource(StrEnum):
    ADMIN = "admin"
    MEDIAMTX = "mediamtx"
    SYSTEM = "system"
    TABLET = "tablet"
    EXTERNAL = "external"  # modul lain, mis. PVT


class SegmentStatus(StrEnum):
    WRITING = "writing"
    COMPLETE = "complete"


class Camera(StrEnum):
    """Wajah = path `<meja>` (dengan mic), atas = `<meja>_atas`."""

    WAJAH = "wajah"
    ATAS = "atas"


# Subjek shift yang belum selesai tidak boleh dipakai shift lain
OPEN_STATUSES = (ShiftStatus.PREPARED, ShiftStatus.RECORDING, ShiftStatus.STOPPING)
RECORDING_STATUSES = (ShiftStatus.RECORDING, ShiftStatus.STOPPING)


def _sql_in(values) -> str:  # noqa: ANN001
    return "(" + ", ".join(f"'{v.value}'" for v in values) + ")"


def _glob_id(column: str, prefix: str, length: int) -> str:
    return f"{column} GLOB '{prefix}-" + _CROCKFORD_CLASS * length + "'"


def new_random_id(prefix: str, length: int) -> str:
    """ID acak, mis. `SUB-7KQ2M9`."""
    return f"{prefix}-" + "".join(secrets.choice(CROCKFORD) for _ in range(length))


def new_subject_id() -> str:
    return new_random_id("SUB", 6)


def new_shift_id() -> str:
    return new_random_id("SH", 8)


def clean_short_text(value: str | None, *, field: str, max_len: int, required: bool = False) -> str | None:
    """Teks pendek: huruf, angka, spasi, dan tanda baca sederhana."""
    text_value = (value or "").strip()
    if not text_value:
        if required:
            raise ValueError(f"{field} wajib diisi")
        return None
    if len(text_value) > max_len:
        raise ValueError(f"{field} maksimal {max_len} karakter")
    if not all(ch.isalnum() or ch in " .,:;()/_#+-" for ch in text_value):
        raise ValueError(f"{field} memuat karakter yang tidak diizinkan")
    return text_value


class AdminAccount(Base):
    """Satu akun bersama untuk seluruh tim peneliti."""

    __tablename__ = "admin_account"
    __table_args__ = (CheckConstraint("id = 1", name="ck_admin_account_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now
    )


class Subject(Base):
    """Subjek (ATC) dengan ID acak."""

    __tablename__ = "subjects"
    __table_args__ = (
        CheckConstraint(_glob_id("subject_id", "SUB", 6), name="ck_subjects_id_format"),
    )

    subject_id: Mapped[str] = mapped_column(String(10), primary_key=True, default=new_subject_id)
    # Nama atau alias; tampil sebagai nama di dashboard dan PVT
    note: Mapped[str | None] = mapped_column(String(SUBJECT_NOTE_MAX))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)

    @validates("subject_id")
    def _validate_id(self, _key: str, value: str) -> str:
        if not SUBJECT_ID_RE.fullmatch(value or ""):
            raise ValueError("subject_id harus berformat SUB-XXXXXX (Crockford base32)")
        return value

    @validates("note")
    def _validate_note(self, _key: str, value: str | None) -> str | None:
        return clean_short_text(value, field="Catatan subjek", max_len=SUBJECT_NOTE_MAX)


class Station(Base):
    """Meja dengan kamera wajah (`meja1`) dan kamera atas opsional (`meja1_atas`)."""

    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)

    @validates("name")
    def _validate_name(self, _key: str, value: str) -> str:
        if not STATION_NAME_RE.fullmatch(value or ""):
            raise ValueError("Nama meja harus huruf kecil/angka/underscore, diawali huruf (mis. meja1)")
        return value


class Shift(Base):
    """Dua ATC di dua meja, sesi 1..N; sesi berganti lewat "Ganti sesi".

    `session_duration_min` = durasi sesi acuan; `max_duration_min` = batas auto-stop.
    `swap_at` hanya terisi pada shift lama.
    """

    __tablename__ = "shifts"
    __table_args__ = (
        CheckConstraint(_glob_id("shift_id", "SH", 8), name="ck_shifts_id_format"),
        CheckConstraint(f"status IN {_sql_in(ShiftStatus)}", name="ck_shifts_status"),
        CheckConstraint(
            f"stop_reason IS NULL OR stop_reason IN {_sql_in(StopReason)}",
            name="ck_shifts_stop_reason",
        ),
        CheckConstraint("session_duration_min > 0", name="ck_shifts_duration_positive"),
        # Jumlah sesi yang sudah dibuat
        CheckConstraint("sessions_per_shift >= 1", name="ck_shifts_sessions_positive"),
        CheckConstraint("max_duration_min IS NULL OR max_duration_min > 0", name="ck_shifts_max_duration_positive"),
        # `recording_lock` = 1 saat recording/stopping, unik → maksimal satu shift merekam.
        # `IS NOT NULL` wajib karena CHECK bernilai NULL dianggap lolos.
        CheckConstraint(
            f"(status IN {_sql_in(RECORDING_STATUSES)} AND recording_lock IS NOT NULL AND recording_lock = 1) "
            f"OR (status NOT IN {_sql_in(RECORDING_STATUSES)} AND recording_lock IS NULL)",
            name="ck_shifts_recording_lock",
        ),
        UniqueConstraint("recording_lock", name="uq_shifts_recording_lock"),
        Index("ix_shifts_status", "status"),
    )

    shift_id: Mapped[str] = mapped_column(String(11), primary_key=True, default=new_shift_id)
    label: Mapped[str] = mapped_column(String(SHIFT_LABEL_MAX), nullable=False)
    note: Mapped[str | None] = mapped_column(String(SHIFT_NOTE_MAX))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ShiftStatus.PREPARED.value)
    recording_lock: Mapped[int | None] = mapped_column(Integer)

    session_duration_min: Mapped[int] = mapped_column(Integer, nullable=False)
    sessions_per_shift: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Batas auto-stop (menit); NULL pada shift lama
    max_duration_min: Mapped[int | None] = mapped_column(Integer)
    test_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    start_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Segmen pertama, bukan klik Start
    first_segment_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    swap_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    auto_stop_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    stop_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    stop_reason: Mapped[str | None] = mapped_column(String(16))
    error_message: Mapped[str | None] = mapped_column(Text)

    # Relatif terhadap ATC_RECORDINGS_DIR
    recording_dir: Mapped[str | None] = mapped_column(String(255))

    assignments: Mapped[list[ShiftAssignment]] = relationship(
        back_populates="shift",
        order_by=lambda: [ShiftAssignment.seq, ShiftAssignment.station_id],
        cascade="all, delete-orphan",
    )
    events: Mapped[list[SessionEvent]] = relationship(back_populates="shift", order_by="SessionEvent.id")
    segments: Mapped[list[RecordingSegment]] = relationship(
        back_populates="shift", order_by="RecordingSegment.id"
    )

    @validates("label")
    def _validate_label(self, _key: str, value: str) -> str:
        return clean_short_text(value, field="Label shift", max_len=SHIFT_LABEL_MAX, required=True)

    @validates("note")
    def _validate_note(self, _key: str, value: str | None) -> str | None:
        return clean_short_text(value, field="Catatan shift", max_len=SHIFT_NOTE_MAX)

    @validates("status")
    def _sync_recording_lock(self, _key: str, value: str) -> str:
        self.recording_lock = 1 if value in {s.value for s in RECORDING_STATUSES} else None
        return value


class ShiftAssignment(Base):
    """Subjek di satu meja selama satu sesi; `starts_at`/`ends_at` = waktu sesi benar-benar berjalan."""

    __tablename__ = "shift_assignments"
    __table_args__ = (
        CheckConstraint("seq >= 1", name="ck_shift_assignments_seq"),
        UniqueConstraint("shift_id", "seq", "station_id", name="uq_shift_assignments_station"),
        UniqueConstraint("shift_id", "seq", "subject_id", name="uq_shift_assignments_subject"),
        Index("ix_shift_assignments_subject", "subject_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shift_id: Mapped[str] = mapped_column(ForeignKey("shifts.shift_id"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.subject_id"), nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    shift: Mapped[Shift] = relationship(back_populates="assignments")
    station: Mapped[Station] = relationship()
    subject: Mapped[Subject] = relationship()


class SessionEvent(Base):
    """Event log. Acuan waktu `server_ts`; `client_ts` hanya informasi."""

    __tablename__ = "session_events"
    __table_args__ = (
        CheckConstraint(f"source IN {_sql_in(EventSource)}", name="ck_session_events_source"),
        Index("ix_session_events_shift", "shift_id", "id"),
        Index("ix_session_events_server_ts", "server_ts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("shifts.shift_id"))
    station_id: Mapped[int | None] = mapped_column(ForeignKey("stations.id"))
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    server_ts: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    client_ts: Mapped[datetime | None] = mapped_column(UTCDateTime())
    payload: Mapped[dict | None] = mapped_column(JSON)

    shift: Mapped[Shift | None] = relationship(back_populates="events")
    station: Mapped[Station | None] = relationship()


class RecordingSegment(Base):
    """Satu file segmen fMP4 dari MediaMTX untuk satu kamera."""

    __tablename__ = "recording_segments"
    __table_args__ = (
        CheckConstraint(f"status IN {_sql_in(SegmentStatus)}", name="ck_recording_segments_status"),
        CheckConstraint(f"camera IN {_sql_in(Camera)}", name="ck_recording_segments_camera"),
        Index("ix_recording_segments_shift", "shift_id", "station_id", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shift_id: Mapped[str] = mapped_column(ForeignKey("shifts.shift_id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    camera: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Camera.WAJAH.value, server_default=Camera.WAJAH.value
    )
    # Relatif terhadap ATC_RECORDINGS_DIR; unik agar hook berulang idempoten
    file_path: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SegmentStatus.WRITING.value)
    # Dari nama file MediaMTX, bukan waktu hook diterima
    file_start_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_s: Mapped[float | None] = mapped_column()
    size_bytes: Mapped[int | None] = mapped_column(Integer)

    shift: Mapped[Shift] = relationship(back_populates="segments")
    station: Mapped[Station] = relationship()


# Daftarkan tabel kuesioner, PVT, dan pelabelan mata ke Base.metadata
from app import models_questionnaire as _models_questionnaire  # noqa: E402,F401
from app import models_pvt as _models_pvt  # noqa: E402,F401
from app import models_labeling as _models_labeling  # noqa: E402,F401
