"""Tabel pelabelan mata: konfigurasi berversi, kalibrasi EAR, dan label per window PERCLOS.

Peserta sesi = satu baris `shift_assignments`. Data per frame tidak disimpan di database
(file CSV di `<ATC_DATA_DIR>/labeling/`). Semua waktu UTC jam server.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, UTCDateTime
from app.timeutil import utc_now

CALIBRATION_STATUSES = ("PENDING", "VALID", "INVALID")
CALIBRATION_PHASES = ("open", "closed")
WINDOW_SOURCES = ("live", "offline")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class LabelingConfigRecord(Base):
    """Isi parameter untuk setiap versi yang pernah dipakai."""

    __tablename__ = "labeling_configs"

    config_version: Mapped[str] = mapped_column(String(16), primary_key=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)


class LabelingShiftConfig(Base):
    """Versi yang dikunci untuk satu shift: parameter tidak berubah saat rekaman berjalan."""

    __tablename__ = "labeling_shift_configs"

    shift_id: Mapped[str] = mapped_column(ForeignKey("shifts.shift_id"), primary_key=True)
    config_version: Mapped[str] = mapped_column(ForeignKey("labeling_configs.config_version"), nullable=False)
    pinned_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)


class EyeCalibration(Base):
    """Baseline EAR satu subjek di satu meja. Kalibrasi VALID tidak diubah lagi."""

    __tablename__ = "eye_calibrations"
    __table_args__ = (
        CheckConstraint(f"status IN {_in(CALIBRATION_STATUSES)}", name="ck_eye_calibrations_status"),
        CheckConstraint(
            f"requested_phase IS NULL OR requested_phase IN {_in(CALIBRATION_PHASES)}",
            name="ck_eye_calibrations_phase",
        ),
        Index("ix_eye_calibrations_subject", "subject_id", "station_id", "created_at"),
    )

    calibration_id: Mapped[str] = mapped_column(String(12), primary_key=True)  # "CAL-" + 8 Crockford
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.subject_id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="PENDING")
    method: Mapped[str] = mapped_column(String(32), nullable=False, default="median_open_closed_p80")
    reason: Mapped[str | None] = mapped_column(Text)

    # Permintaan rekam fase dari dashboard; diproses lalu dikosongkan oleh proses pelabelan
    requested_phase: Mapped[str | None] = mapped_column(String(8))
    requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    capture_starts_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    capture_ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    ear_open_left: Mapped[float | None] = mapped_column()
    ear_open_right: Mapped[float | None] = mapped_column()
    ear_closed_left: Mapped[float | None] = mapped_column()
    ear_closed_right: Mapped[float | None] = mapped_column()
    yaw_ref: Mapped[float | None] = mapped_column()
    pitch_ref: Mapped[float | None] = mapped_column()
    open_samples: Mapped[int | None] = mapped_column(Integer)
    closed_samples: Mapped[int | None] = mapped_column(Integer)
    closure_ratio: Mapped[float | None] = mapped_column()
    threshold_left: Mapped[float | None] = mapped_column()
    threshold_right: Mapped[float | None] = mapped_column()
    config_version: Mapped[str | None] = mapped_column(String(16))

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)


class PerclosWindow(Base):
    """Satu window PERCLOS: label sementara dari mata dan label hasil fusi dengan SP-7.

    `source`: live (dari stream saat rekaman) atau offline (dihitung dari file video).
    """

    __tablename__ = "perclos_windows"
    __table_args__ = (
        CheckConstraint(f"source IN {_in(WINDOW_SOURCES)}", name="ck_perclos_windows_source"),
        CheckConstraint("window_index >= 0", name="ck_perclos_windows_index"),
        CheckConstraint("eye_label IS NULL OR eye_label IN (0, 1)", name="ck_perclos_windows_eye"),
        CheckConstraint("refined_label IS NULL OR refined_label IN (-1, 0, 1)", name="ck_perclos_windows_refined"),
        UniqueConstraint("assignment_id", "source", "config_version", "window_index", name="uq_perclos_windows_slot"),
        Index("ix_perclos_windows_shift", "shift_id", "assignment_id", "window_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    window_id: Mapped[str] = mapped_column(String(64), nullable=False)
    shift_id: Mapped[str] = mapped_column(ForeignKey("shifts.shift_id"), nullable=False)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("shift_assignments.id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(String(24), nullable=False)
    participant_id: Mapped[str] = mapped_column(ForeignKey("subjects.subject_id"), nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    window_index: Mapped[int] = mapped_column(Integer, nullable=False)

    window_start: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    window_end: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    window_size_s: Mapped[float] = mapped_column(nullable=False)
    stride_s: Mapped[float] = mapped_column(nullable=False)
    frames_processed: Mapped[int] = mapped_column(Integer, nullable=False)
    frames_valid: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_fps: Mapped[float] = mapped_column(nullable=False)
    closed_duration_s: Mapped[float] = mapped_column(nullable=False)
    open_duration_s: Mapped[float] = mapped_column(nullable=False)
    unknown_duration_s: Mapped[float] = mapped_column(nullable=False)
    unknown_detail: Mapped[dict] = mapped_column(JSON, nullable=False)
    valid_coverage: Mapped[float] = mapped_column(nullable=False)
    perclos: Mapped[float | None] = mapped_column()  # fraksi 0-1
    perclos_threshold: Mapped[float] = mapped_column(nullable=False)
    window_quality_status: Mapped[str] = mapped_column(String(24), nullable=False)
    eye_label: Mapped[int | None] = mapped_column(Integer)
    eye_label_status: Mapped[str] = mapped_column(String(24), nullable=False)

    sp7_score: Mapped[int | None] = mapped_column(Integer)
    sp7_timestamp: Mapped[datetime | None] = mapped_column(UTCDateTime())
    sp7_assessment_id: Mapped[str | None] = mapped_column(ForeignKey("assessments.assessment_id"))
    sp7_alignment_delta_s: Mapped[float | None] = mapped_column()
    # Terisi bila lebih dari satu SP-7 jatuh pada window yang sama
    sp7_matches: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    refined_label: Mapped[int | None] = mapped_column(Integer)
    refined_label_status: Mapped[str] = mapped_column(String(24), nullable=False)
    fatigue_sp7_min: Mapped[int] = mapped_column(Integer, nullable=False)
    nonfatigue_sp7_max: Mapped[int] = mapped_column(Integer, nullable=False)

    calibration_id: Mapped[str | None] = mapped_column(ForeignKey("eye_calibrations.calibration_id"))
    config_version: Mapped[str] = mapped_column(ForeignKey("labeling_configs.config_version"), nullable=False)
    label_version: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)
