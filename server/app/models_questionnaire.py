"""Tabel kuesioner KSS/SP-7 (K1) — dipindah dari branch `test-questionnaire` (Node) ke FastAPI.

Aturan (arsitektur §18, keputusan 19/11):
- Perilaku sisi tablet SAMA PERSIS dengan branch kuesioner; struktur tabel mengikuti
  `migrations/001..005*.sql` di branch itu.
- Yang disesuaikan hanya sambungan ke sisi admin:
  * "peserta sesi" (`session_participants`) = baris `shift_assignments` (shift, sesi, meja, subjek);
  * "sesi" kuesioner = satu sesi shift (seq 1/2); mulai/berakhirnya mengikuti penugasan
    (segmen pertama, masa pergantian, stop) — bukan tombol terpisah;
  * tautan tablet terikat ke **meja** (`stations`), bukan ke kode TABLET-N;
  * audit ditulis ke `session_events` (bukan tabel `audit_events` sendiri).
Semua waktu UTC (UTCDateTime). Skor tidak punya nilai bawaan.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, UTCDateTime
from app.timeutil import utc_now

ASSESSMENT_KINDS = ("BASELINE", "PERIODIC")
ASSESSMENT_STATUSES = ("DUE", "DEFERRED", "IN_PROGRESS", "SUBMITTED", "MISSED", "INCOMPLETE")
ACTIVE_ASSESSMENT_STATUSES = ("DUE", "DEFERRED", "IN_PROGRESS")
REMINDER_KINDS = ("LATE_START", "DEFER")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class QuestionnaireProtocol(Base):
    """Interval protokol per shift (15/2/5/5 menit). Selain bawaan hanya di MODE UJI."""

    __tablename__ = "questionnaire_protocols"
    __table_args__ = (
        CheckConstraint("period_ms > 0", name="ck_qprot_period"),
        CheckConstraint("reminder_interval_ms > 0", name="ck_qprot_reminder"),
        CheckConstraint("close_grace_ms >= 0", name="ck_qprot_grace"),
        CheckConstraint("defer_reminder_ms > 0", name="ck_qprot_defer"),
    )

    shift_id: Mapped[str] = mapped_column(ForeignKey("shifts.shift_id"), primary_key=True)
    period_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    reminder_interval_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    close_grace_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    defer_reminder_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    test_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)


class QuestionnaireParticipant(Base):
    """Status kuesioner satu penugasan (subjek di meja pada satu sesi shift)."""

    __tablename__ = "questionnaire_participants"

    assignment_id: Mapped[int] = mapped_column(ForeignKey("shift_assignments.id"), primary_key=True)
    # Penanda bahwa pembukaan/penutupan sesi kuesioner sudah diproses (idempoten).
    session_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    session_closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    baseline_submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # max(mulai sesi, submit baseline); slot periodik ke-k = anchor + k × periode.
    schedule_anchor_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Assessment(Base):
    __tablename__ = "assessments"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(ASSESSMENT_KINDS)}", name="ck_assessments_kind"),
        CheckConstraint(f"status IN {_in(ASSESSMENT_STATUSES)}", name="ck_assessments_status"),
        CheckConstraint("slot_index >= 0", name="ck_assessments_slot"),
        CheckConstraint("kss_score IS NULL OR kss_score BETWEEN 1 AND 9", name="ck_assessments_kss"),
        CheckConstraint("sp7_score IS NULL OR sp7_score BETWEEN 1 AND 7", name="ck_assessments_sp7"),
        UniqueConstraint("assignment_id", "kind", "slot_index", name="uq_assessments_slot"),
        # Maksimal satu assessment aktif per peserta (sama dengan branch kuesioner).
        Index(
            "uq_assessments_one_active",
            "assignment_id",
            unique=True,
            sqlite_where=text(f"status IN {_in(ACTIVE_ASSESSMENT_STATUSES)}"),
        ),
    )

    assessment_id: Mapped[str] = mapped_column(String(13), primary_key=True)  # "A-" + 10 Crockford
    assignment_id: Mapped[int] = mapped_column(ForeignKey("shift_assignments.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    available_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    deferred_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    deferred_reason: Mapped[str | None] = mapped_column(String(32))
    deferred_note: Mapped[str | None] = mapped_column(Text)
    defer_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_reminder_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kss_score: Mapped[int | None] = mapped_column(Integer)
    sp7_score: Mapped[int | None] = mapped_column(Integer)
    submit_idempotency_key: Mapped[str | None] = mapped_column(String(128))
    submitted_after_session_end: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Jam perangkat: TIDAK tepercaya, hanya metadata (string ISO UTC apa adanya).
    client_started_at: Mapped[str | None] = mapped_column(String(40))
    client_submitted_at: Mapped[str | None] = mapped_column(String(40))


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint(f"kind IN {_in(REMINDER_KINDS)}", name="ck_reminders_kind"),
        CheckConstraint("reminder_no >= 1", name="ck_reminders_no"),
        UniqueConstraint("assessment_id", "kind", "reminder_no", name="uq_reminders_no"),
    )

    reminder_id: Mapped[str] = mapped_column(String(13), primary_key=True)  # "R-" + 10 Crockford
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.assessment_id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    reminder_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # LATE_START: due + n × interval; DEFER: deferred_at + defer_reminder_ms.
    reminder_due_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    # Banner dirender di tablet (bukan bukti dibaca).
    displayed_ack_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class TabletLink(Base):
    """Tautan tablet per meja (`/p/#s=<token>`). Hanya hash SHA-256 token yang disimpan."""

    __tablename__ = "tablet_links"
    __table_args__ = (Index("ix_tablet_links_station", "station_id", "created_at"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
