"""Model database (arsitektur §8, §17.5) — model shift, rev. 2026-11-19 (C5).

Prinsip:
- **Video tidak disimpan di database.** Tabel hanya menyimpan metadata dan path
  file relatif terhadap `ATC_RECORDINGS_DIR`.
- Semua waktu = jam server, UTC, presisi mikrodetik (`UTCDateTime`).
- 1 shift = 2 sesi × N menit. Penugasan subjek ke meja per sesi ada di
  `shift_assignments`. Sesi 2 = kebalikan sesi 1 (operator bertukar meja).
- Aturan penting ditegakkan di database, bukan hanya di kode:
  * `subject_id` berformat `SUB-` + 6 karakter Crockford base32 (sama dengan
    branch kuesioner);
  * status shift terbatas pada nilai yang sah;
  * maksimal satu shift `recording`/`stopping` pada satu waktu (kolom
    `recording_lock` unik, terikat ke status lewat CHECK);
  * satu meja dan satu subjek hanya muncul sekali per sesi dalam satu shift;
  * hanya ada satu akun admin bersama (id = 1).
- Aturan "satu subjek tidak boleh berada di dua shift yang belum selesai"
  ditegakkan di service (`app.services.shifts`), karena melibatkan dua tabel.
- Tabel tablet/kuesioner/PVT ditambahkan di K1–K2 (file model terpisah, §18.4).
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

# Crockford base32 (tanpa I, L, O, U), sama dengan `newId` di branch kuesioner.
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CROCKFORD_CLASS = "[0-9A-HJKMNP-TV-Z]"
SUBJECT_ID_RE = re.compile(rf"^SUB-{_CROCKFORD_CLASS}{{6}}$")
SHIFT_ID_RE = re.compile(rf"^SH-{_CROCKFORD_CLASS}{{8}}$")

SUBJECT_NOTE_MAX = 80
SHIFT_LABEL_MAX = 48
SHIFT_NOTE_MAX = 200
# Model shift (sesi fleksibel 24/11): tepat dua meja, dua operator yang bertukar meja tiap
# "Ganti sesi". Jumlah sesi per shift tidak dibatasi.
STATIONS_PER_SHIFT = 2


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
    EXTERNAL = "external"  # modul lain, mis. audio (arsitektur §13)


class SegmentStatus(StrEnum):
    WRITING = "writing"
    COMPLETE = "complete"


class Camera(StrEnum):
    """Kamera di satu meja (28/11): wajah = path `<meja>` (dengan mic), atas = `<meja>_atas`."""

    WAJAH = "wajah"
    ATAS = "atas"


# Shift yang belum selesai: subjeknya tidak boleh dipakai shift lain.
OPEN_STATUSES = (ShiftStatus.PREPARED, ShiftStatus.RECORDING, ShiftStatus.STOPPING)
RECORDING_STATUSES = (ShiftStatus.RECORDING, ShiftStatus.STOPPING)


def _sql_in(values) -> str:  # noqa: ANN001
    return "(" + ", ".join(f"'{v.value}'" for v in values) + ")"


def _glob_id(column: str, prefix: str, length: int) -> str:
    return f"{column} GLOB '{prefix}-" + _CROCKFORD_CLASS * length + "'"


def new_random_id(prefix: str, length: int) -> str:
    """ID acak tanpa makna, mis. `SUB-7KQ2M9`. Format sama dengan branch kuesioner."""
    return f"{prefix}-" + "".join(secrets.choice(CROCKFORD) for _ in range(length))


def new_subject_id() -> str:
    return new_random_id("SUB", 6)


def new_shift_id() -> str:
    return new_random_id("SH", 8)


def clean_short_text(value: str | None, *, field: str, max_len: int, required: bool = False) -> str | None:
    """Teks pendek non-PII: huruf, angka, spasi, dan tanda baca sederhana.

    Aturannya sama dengan `cleanShortText` di branch kuesioner, agar catatan
    subjek yang tampil di halaman PVT tetap valid.
    """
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


class Subject(Base):
    """Subjek anonim (operator ATC). Pemetaan nama ↔ `subject_id` disimpan di luar sistem."""

    __tablename__ = "subjects"
    __table_args__ = (
        CheckConstraint(_glob_id("subject_id", "SUB", 6), name="ck_subjects_id_format"),
    )

    subject_id: Mapped[str] = mapped_column(String(10), primary_key=True, default=new_subject_id)
    # Catatan non-PII (mis. alias/inisial); tampil di halaman PVT sebagai "nama".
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
    """Meja = kamera wajah (path `meja1`) + kamera atas opsional (path `meja1_atas`, 28/11)."""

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
    """Satu shift = dua operator di dua meja, sesi 1..N (arsitektur §5, §17.5; sesi fleksibel 24/11).

    Sesi berganti hanya saat peneliti menekan "Ganti sesi" (kedua operator bertukar meja).
    `session_duration_min` = durasi sesi acuan (tanda di Monitor, tanpa pergantian otomatis);
    `max_duration_min` = batas pengaman shift (auto-stop sejak segmen pertama).
    `swap_at` hanya terisi pada shift model lama (pergantian otomatis di menit N).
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
        # `sessions_per_shift` = jumlah sesi yang sudah dibuat (1 saat shift dibuat, +1 tiap Ganti sesi).
        CheckConstraint("sessions_per_shift >= 1", name="ck_shifts_sessions_positive"),
        CheckConstraint("max_duration_min IS NULL OR max_duration_min > 0", name="ck_shifts_max_duration_positive"),
        # Maksimal satu shift merekam/menghentikan: `recording_lock` bernilai 1 tepat
        # saat status recording/stopping (selain itu NULL), dan kolomnya unik.
        # `IS NOT NULL` wajib: CHECK yang bernilai NULL dianggap lolos oleh SQL.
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
    # Batas pengaman shift (menit). NULL hanya pada shift model lama (sebelum migrasi 0005).
    max_duration_min: Mapped[int | None] = mapped_column(Integer)
    # Shift uji (durasi dipercepat) diberi label agar tidak tercampur data riset.
    test_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    start_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # Jangkar waktu: segmen pertama (rekaman terbukti aktif), bukan klik Start.
    first_segment_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    swap_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    auto_stop_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    stop_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    stop_reason: Mapped[str | None] = mapped_column(String(16))
    error_message: Mapped[str | None] = mapped_column(Text)

    # Folder rekaman relatif terhadap ATC_RECORDINGS_DIR, mis. "SH-7KQ2M9XA".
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
        # Kolom kunci mengikuti status, sehingga kode tidak perlu mengaturnya sendiri.
        self.recording_lock = 1 if value in {s.value for s in RECORDING_STATUSES} else None
        return value


class ShiftAssignment(Base):
    """Subjek yang duduk di satu meja selama satu sesi shift.

    `starts_at`/`ends_at` diisi dengan waktu server saat sesi benar-benar
    berjalan (C7): mulai = segmen pertama / tukar, selesai = tukar / stop.
    """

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
    """Event log bertimestamp server (arsitektur §7).

    `shift_id` boleh kosong untuk event tanpa shift (mis. subjek dibuat, atau
    kamera meja terputus saat tidak ada shift). `client_ts` hanya informasi
    tambahan; acuan waktu tetap `server_ts`.
    """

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
    """Satu file segmen fMP4 yang ditulis MediaMTX untuk satu kamera meja. File-nya sendiri ada di disk."""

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
    # Path relatif terhadap ATC_RECORDINGS_DIR; unik agar hook berulang idempoten.
    file_path: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SegmentStatus.WRITING.value)
    # Waktu mulai dari nama file MediaMTX (timeline stream) vs waktu hook diterima.
    file_start_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_s: Mapped[float | None] = mapped_column()
    size_bytes: Mapped[int | None] = mapped_column(Integer)

    shift: Mapped[Shift] = relationship(back_populates="segments")
    station: Mapped[Station] = relationship()


# Tabel kuesioner (K1) di file terpisah (arsitektur §18.4); diimpor di sini agar selalu
# terdaftar di Base.metadata (migrasi Alembic, test kecocokan model).
from app import models_questionnaire as _models_questionnaire  # noqa: E402,F401
from app import models_pvt as _models_pvt  # noqa: E402,F401  (PVT, K2)
