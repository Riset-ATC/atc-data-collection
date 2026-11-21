"""Tabel PVT (K2) — dipindah dari branch `test-questionnaire` (Node, DEC-27/28/29) ke FastAPI.

PVT adalah sistem terpisah dari kuesioner (halaman `/pvt/`, rute `/api/pvt/*`, token perangkat
sendiri), tetapi satu server dan satu DB. PVT hanya MEMBACA `shifts`, `shift_assignments`, dan
`subjects`; tidak ada tabel video yang ditulis.

Struktur mengikuti `migrations/006..008*.sql` branch kuesioner, dengan penyesuaian sisi admin:
- hasil selalu terikat ke `shift_id` + `subject_id` (kolom `session_id`/`session_participant_id`
  model lama tidak dipakai: impor file `pvt-result.v1` tidak dipindah, keputusan 21/11);
- `device_tokens` (kind = 'PVT') menjadi `pvt_device_tokens`;
- audit ditulis ke `session_events`, bukan tabel `audit_events` sendiri.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, Float, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, UTCDateTime

PVT_PHASES = ("PRE", "POST")
PVT_RESULT_STATUSES = ("COMPLETED", "INTERRUPTED", "ABORTED", "FAILED")
PVT_OUTCOMES = ("VALID", "LAPSE", "FALSE_START", "TIMEOUT")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class PvtAccessCode(Base):
    """Kode akses PVT 6 karakter (DEC-28). Disimpan apa adanya agar bisa ditampilkan ulang di dashboard."""

    __tablename__ = "pvt_access_codes"

    code_id: Mapped[str] = mapped_column(String(11), primary_key=True)  # "PC-" + 8 Crockford
    code: Mapped[str] = mapped_column(String(6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class PvtDeviceToken(Base):
    """Token perangkat PVT (didapat dengan kode akses). Hanya hash SHA-256 yang disimpan."""

    __tablename__ = "pvt_device_tokens"
    __table_args__ = (Index("ix_pvt_device_tokens_code", "access_code_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    access_code_id: Mapped[str] = mapped_column(ForeignKey("pvt_access_codes.code_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class PvtResult(Base):
    """Satu percobaan PVT (PRE/POST) per shift + subjek. Klasifikasi & ringkasan dihitung ulang server."""

    __tablename__ = "pvt_results"
    __table_args__ = (
        CheckConstraint(f"phase IN {_in(PVT_PHASES)}", name="ck_pvt_results_phase"),
        CheckConstraint(f"status IN {_in(PVT_RESULT_STATUSES)}", name="ck_pvt_results_status"),
        # Maksimal satu COMPLETED per shift + subjek + fase; percobaan ABORTED boleh berulang.
        Index(
            "uq_pvt_results_one_completed",
            "shift_id", "subject_id", "phase",
            unique=True,
            sqlite_where=text("status = 'COMPLETED'"),
        ),
        Index("ix_pvt_results_subject", "subject_id", "shift_id"),
    )

    pvt_result_id: Mapped[str] = mapped_column(String(13), primary_key=True)  # "PV-" + 10 Crockford
    pvt_run_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)  # kunci idempotency
    source_system: Mapped[str] = mapped_column(String(64), nullable=False)
    shift_id: Mapped[str] = mapped_column(ForeignKey("shifts.shift_id"), nullable=False)
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.subject_id"), nullable=False)
    phase: Mapped[str] = mapped_column(String(4), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    # Jam perangkat (ISO 8601 UTC apa adanya dari klien); acuan waktu tetap `received_at`.
    test_started_at: Mapped[str] = mapped_column(String(40), nullable=False)
    test_ended_at: Mapped[str | None] = mapped_column(String(40))
    duration_s: Mapped[float | None] = mapped_column(Float)
    protocol_name: Mapped[str] = mapped_column(String(32), nullable=False)
    protocol_version: Mapped[str] = mapped_column(String(16), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(16), nullable=False)
    n_trials: Mapped[int | None] = mapped_column(Integer)
    median_rt_ms: Mapped[float | None] = mapped_column(Float)
    mean_rt_ms: Mapped[float | None] = mapped_column(Float)
    lapses: Mapped[int | None] = mapped_column(Integer)
    false_starts: Mapped[int | None] = mapped_column(Integer)
    # Metrik PVT-B (DEC-29, migrasi 008 branch kuesioner).
    mean_inv_rt: Mapped[float | None] = mapped_column(Float)
    slowest10_inv_rt: Mapped[float | None] = mapped_column(Float)
    fastest10_rt_ms: Mapped[float | None] = mapped_column(Float)
    timeouts: Mapped[int | None] = mapped_column(Integer)
    performance_score: Mapped[float | None] = mapped_column(Float)
    flags: Mapped[list] = mapped_column(JSON, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)  # salinan utuh + protokol + ringkasan
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    received_via: Mapped[str] = mapped_column(String(32), nullable=False)
    source_file: Mapped[str | None] = mapped_column(String(255))


class PvtTrial(Base):
    """Data per stimulus. `outcome` = klasifikasi server (bukan kiriman klien)."""

    __tablename__ = "pvt_trials"
    __table_args__ = (CheckConstraint(f"outcome IN {_in(PVT_OUTCOMES)}", name="ck_pvt_trials_outcome"),)

    pvt_result_id: Mapped[str] = mapped_column(ForeignKey("pvt_results.pvt_result_id"), primary_key=True)
    trial_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    stimulus_onset_ms: Mapped[float | None] = mapped_column(Float)
    response_ms: Mapped[float | None] = mapped_column(Float)
    rt_ms: Mapped[float | None] = mapped_column(Float)
    outcome: Mapped[str] = mapped_column(String(12), nullable=False)
