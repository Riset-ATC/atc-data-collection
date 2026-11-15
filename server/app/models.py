"""Model database (arsitektur §8, §17.5).

Prinsip:
- **Video tidak disimpan di database.** Tabel hanya menyimpan metadata dan path
  file relatif terhadap `ATC_RECORDINGS_DIR`.
- Semua waktu = jam server, UTC, presisi mikrodetik (`UTCDateTime`).
- Aturan penting ditegakkan di database, bukan hanya di kode:
  * kode peserta berformat `P` + 2–3 digit (dipakai sebagai nama folder);
  * status sesi terbatas pada nilai yang sah;
  * satu meja maksimal punya satu sesi `recording`/`stopping`;
  * satu peserta maksimal punya satu sesi aktif (`prepared`/`recording`/`stopping`);
  * hanya ada satu akun admin bersama (id = 1).
- KSS, tablet, dan sinkronisasi jam tablet *disiapkan* di arsitektur, tetapi
  tabelnya baru dibuat lewat migrasi di fase KSS (skemanya belum final).
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates
from sqlalchemy.types import TypeDecorator

from app.timeutil import ensure_utc, utc_now

PARTICIPANT_CODE_RE = re.compile(r"^P\d{2,3}$")
STATION_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class UTCDateTime(TypeDecorator):
    """Menyimpan datetime sebagai UTC.

    SQLite tidak punya tipe ber-zona waktu: nilai disimpan sebagai UTC naif dan
    dikembalikan sebagai datetime UTC yang timezone-aware. Datetime naif ditolak
    saat ditulis agar tidak ada waktu lokal yang tersimpan tanpa sengaja.
    """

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


class SessionStatus(StrEnum):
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
    EXTERNAL = "external"  # modul lain, mis. audio (arsitektur §13)


class SegmentStatus(StrEnum):
    WRITING = "writing"
    COMPLETE = "complete"


ACTIVE_STATUSES = (SessionStatus.PREPARED, SessionStatus.RECORDING, SessionStatus.STOPPING)
RECORDING_STATUSES = (SessionStatus.RECORDING, SessionStatus.STOPPING)


def _sql_in(values) -> str:  # noqa: ANN001
    return "(" + ", ".join(f"'{v.value}'" for v in values) + ")"


def _new_uuid() -> str:
    return str(uuid.uuid4())


class AdminAccount(Base):
    """Satu akun bersama untuk seluruh tim peneliti (keputusan §1)."""

    __tablename__ = "admin_account"
    __table_args__ = (CheckConstraint("id = 1", name="ck_admin_account_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now
    )


class Participant(Base):
    __tablename__ = "participants"
    __table_args__ = (
        CheckConstraint(
            "code GLOB 'P[0-9][0-9]' OR code GLOB 'P[0-9][0-9][0-9]'",
            name="ck_participants_code_format",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Kode dipakai sebagai nama folder rekaman; nama asli tidak disimpan di path.
    code: Mapped[str] = mapped_column(String(4), nullable=False, unique=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)

    sessions: Mapped[list[RecordingSession]] = relationship(back_populates="participant")

    @validates("code")
    def _validate_code(self, _key: str, value: str) -> str:
        return normalize_participant_code(value)


def normalize_participant_code(value: str) -> str:
    """Normalisasi (trim + huruf besar) lalu validasi `P` + 2–3 digit."""
    code = (value or "").strip().upper()
    if not PARTICIPANT_CODE_RE.fullmatch(code):
        raise ValueError("Kode peserta harus berformat P + 2–3 digit, mis. P01 atau P101")
    return code


class Station(Base):
    """Meja = satu kamera = satu path MediaMTX (`meja1`, `meja2`)."""

    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)

    sessions: Mapped[list[RecordingSession]] = relationship(back_populates="station")

    @validates("name")
    def _validate_name(self, _key: str, value: str) -> str:
        if not STATION_NAME_RE.fullmatch(value or ""):
            raise ValueError("Nama meja harus huruf kecil/angka/underscore, diawali huruf (mis. meja1)")
        return value


class RecordingSession(Base):
    """Satu sesi = satu peserta di satu meja (arsitektur §17.5)."""

    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint(
            f"status IN {_sql_in(SessionStatus)}", name="ck_sessions_status"
        ),
        CheckConstraint(
            f"stop_reason IS NULL OR stop_reason IN {_sql_in(StopReason)}",
            name="ck_sessions_stop_reason",
        ),
        CheckConstraint("target_duration_min > 0", name="ck_sessions_target_positive"),
        # Satu meja maksimal punya satu sesi yang sedang merekam/menghentikan.
        Index(
            "uq_sessions_station_recording",
            "station_id",
            unique=True,
            sqlite_where=text(f"status IN {_sql_in(RECORDING_STATUSES)}"),
        ),
        # Satu peserta maksimal punya satu sesi aktif.
        Index(
            "uq_sessions_participant_active",
            "participant_id",
            unique=True,
            sqlite_where=text(f"status IN {_sql_in(ACTIVE_STATUSES)}"),
        ),
        Index("ix_sessions_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    participant_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SessionStatus.PREPARED.value)
    note: Mapped[str | None] = mapped_column(Text)

    # Auto-stop (arsitektur §17.5): durasi target per sesi; timer dari segmen pertama.
    target_duration_min: Mapped[int] = mapped_column(Integer, nullable=False)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    start_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    first_segment_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    auto_stop_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    stop_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    stop_reason: Mapped[str | None] = mapped_column(String(16))
    error_message: Mapped[str | None] = mapped_column(Text)

    # Folder rekaman relatif terhadap ATC_RECORDINGS_DIR, mis. "P01/<session_id>".
    recording_dir: Mapped[str | None] = mapped_column(String(255))

    # Jadwal & PVT — disiapkan (bukan Fase 1), arsitektur §5.
    planned_start: Mapped[datetime | None] = mapped_column(UTCDateTime())
    planned_end: Mapped[datetime | None] = mapped_column(UTCDateTime())
    pvt_duration_min: Mapped[int | None] = mapped_column(Integer)
    pvt_buffer_min: Mapped[int | None] = mapped_column(Integer)

    participant: Mapped[Participant] = relationship(back_populates="sessions")
    station: Mapped[Station] = relationship(back_populates="sessions")
    events: Mapped[list[SessionEvent]] = relationship(back_populates="session", order_by="SessionEvent.id")
    segments: Mapped[list[RecordingSegment]] = relationship(
        back_populates="session", order_by="RecordingSegment.id"
    )


class SessionEvent(Base):
    """Event log bertimestamp server (arsitektur §7).

    `session_id` boleh kosong untuk event sistem tanpa sesi (mis. kamera meja
    terputus saat tidak ada sesi). `client_ts` hanya informasi tambahan;
    acuan waktu tetap `server_ts`.
    """

    __tablename__ = "session_events"
    __table_args__ = (
        CheckConstraint(f"source IN {_sql_in(EventSource)}", name="ck_session_events_source"),
        Index("ix_session_events_session", "session_id", "id"),
        Index("ix_session_events_server_ts", "server_ts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("sessions.id"))
    station_id: Mapped[int | None] = mapped_column(ForeignKey("stations.id"))
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    server_ts: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    client_ts: Mapped[datetime | None] = mapped_column(UTCDateTime())
    payload: Mapped[dict | None] = mapped_column(JSON)

    session: Mapped[RecordingSession | None] = relationship(back_populates="events")


class RecordingSegment(Base):
    """Satu file segmen fMP4 yang ditulis MediaMTX. File-nya sendiri ada di disk."""

    __tablename__ = "recording_segments"
    __table_args__ = (
        CheckConstraint(f"status IN {_sql_in(SegmentStatus)}", name="ck_recording_segments_status"),
        Index("ix_recording_segments_session", "session_id", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), nullable=False)
    # Path relatif terhadap ATC_RECORDINGS_DIR; unik agar hook berulang idempoten.
    file_path: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SegmentStatus.WRITING.value)
    # Waktu mulai dari nama file MediaMTX (timeline stream) vs waktu hook diterima.
    file_start_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_s: Mapped[float | None] = mapped_column()
    size_bytes: Mapped[int | None] = mapped_column(Integer)

    session: Mapped[RecordingSession] = relationship(back_populates="segments")
