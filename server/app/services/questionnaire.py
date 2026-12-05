"""Kuesioner KSS/SP-7 (K1) — port dari branch `test-questionnaire` (Node) ke FastAPI.

Sumber perilaku (dipindah apa adanya; lihat docs/arsitektur_kuesioner.md):
- `src/services/assessments.js`  → participant_status, start/submit/defer/resume, ack reminder;
- `src/services/scheduler.js`    → tick: slot periodik, reminder, pengingat penundaan, grace;
- `src/services/sessions.js`     → baseline saat sesi mulai, penutupan sesi (DUE/DEFERRED → MISSED);
- `src/services/tablets.js`      → token tablet, penghuni tablet, layar "menunggu sesi".

Yang disesuaikan (sisi admin, §18.2):
- peserta sesi = `shift_assignments`; sesi kuesioner = sesi shift (seq). Sesi MULAI saat
  penugasan mulai (`starts_at`: segmen pertama / Ganti sesi) dan BERAKHIR saat penugasan
  berakhir (`ends_at`: Ganti sesi berikutnya / stop). Tiap sesi mendapat baseline baru, lalu
  jadwal 15 menit dari baseline itu (sesi fleksibel 24/11). Batas waktu sesi = auto-stop shift.
- tautan tablet terikat ke meja; tidak ada tautan per orang (`#t=`) karena tablet tetap di meja.
- audit → `session_events`.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    CROCKFORD,
    EventSource,
    Shift,
    ShiftAssignment,
    ShiftStatus,
    Station,
    clean_short_text,
)
from app.models_questionnaire import (
    ACTIVE_ASSESSMENT_STATUSES,
    Assessment,
    QuestionnaireParticipant,
    QuestionnaireProtocol,
    Reminder,
    TabletLink,
)
from app.services.events import record_event

MIN_MS = 60_000
# Aturan protokol (config.js PROTOCOL_DEFAULTS di branch kuesioner).
PROTOCOL_DEFAULTS = {
    "period_ms": 15 * MIN_MS,
    "reminder_interval_ms": 2 * MIN_MS,
    "close_grace_ms": 5 * MIN_MS,
    "defer_reminder_ms": 5 * MIN_MS,  # DEC-22
}
DEFER_REASONS = {"tugas_operasional", "lainnya"}
IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
ONLINE_WINDOW = timedelta(seconds=30)


class QError(Exception):
    """Error API sisi tablet. Bentuk respons `{error: {code, message, detail}}` sama dengan branch kuesioner."""

    def __init__(self, status: int, code: str, message: str, detail: dict | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.detail = detail


# ---------------------------------------------------------------------------
# Utilitas
# ---------------------------------------------------------------------------


def iso(value: datetime | None) -> str | None:
    """Format waktu seperti `Date#toISOString` (UTC, milidetik, akhiran Z)."""
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id(prefix: str, length: int) -> str:
    return f"{prefix}-" + "".join(secrets.choice(CROCKFORD) for _ in range(length))


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def client_iso(value: object) -> str | None:
    """Jam perangkat hanya disimpan bila ISO 8601 UTC; tidak pernah dipakai sebagai acuan."""
    return value if isinstance(value, str) and ISO_UTC.fullmatch(value) else None


def ms(delta_ms: int) -> timedelta:
    return timedelta(milliseconds=delta_ms)


# ---------------------------------------------------------------------------
# Protokol per shift
# ---------------------------------------------------------------------------


def resolve_intervals(settings: Settings, intervals: dict | None) -> dict:
    """Interval protokol 15/2/5/5 menit. Override hanya di MODE UJI (resolveIntervals di sessions.js)."""
    if not intervals:
        return {**PROTOCOL_DEFAULTS, "test_mode": False}
    if not settings.test_mode:
        raise QError(403, "test_mode_disabled", "Interval khusus hanya boleh dipakai saat server berjalan dalam MODE UJI")

    def seconds(field: str, minimum: int) -> int:
        value = intervals.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum or value > 24 * 3600:
            raise QError(400, "invalid_input", f"{field} harus bilangan bulat {minimum}..86400")
        return value * 1000

    period = seconds("period_seconds", 5)
    reminder = seconds("reminder_interval_seconds", 1)
    grace = seconds("close_grace_seconds", 1)
    if reminder >= period:
        raise QError(400, "invalid_input", "reminder_interval_seconds harus lebih kecil dari period_seconds")
    if intervals.get("defer_reminder_seconds") is None:
        defer = min(PROTOCOL_DEFAULTS["defer_reminder_ms"], period // 2)
    else:
        defer = seconds("defer_reminder_seconds", 1)
    if defer >= period:
        raise QError(400, "invalid_input", "defer_reminder_seconds harus lebih kecil dari period_seconds")
    return {
        "period_ms": period,
        "reminder_interval_ms": reminder,
        "close_grace_ms": grace,
        "defer_reminder_ms": defer,
        "test_mode": True,
    }


def create_protocol(db: Session, shift_id: str, resolved: dict) -> QuestionnaireProtocol:
    protocol = QuestionnaireProtocol(shift_id=shift_id, **resolved)
    db.add(protocol)
    return protocol


def protocol_of(db: Session, shift_id: str) -> QuestionnaireProtocol:
    protocol = db.get(QuestionnaireProtocol, shift_id)
    if protocol is None:  # shift lama (sebelum K1): pakai bawaan
        protocol = create_protocol(db, shift_id, {**PROTOCOL_DEFAULTS, "test_mode": False})
        db.flush()
    return protocol


# ---------------------------------------------------------------------------
# Sesi kuesioner = sesi shift
# ---------------------------------------------------------------------------


@dataclass
class Ctx:
    """Konteks satu peserta sesi: penugasan, shift, meja, protokol, dan status kuesionernya."""

    assignment: ShiftAssignment
    shift: Shift
    station: Station
    protocol: QuestionnaireProtocol
    state: QuestionnaireParticipant

    @property
    def status(self) -> str:
        """ACTIVE (penugasan berjalan) / CLOSED (sudah berakhir) / DRAFT (belum mulai)."""
        if self.assignment.ends_at is not None:
            return "CLOSED"
        if self.assignment.starts_at is not None:
            return "ACTIVE"
        return "DRAFT"

    @property
    def planned_end_at(self) -> datetime | None:
        """Batas akhir terjadwal sesi = auto-stop shift. Akhir sebenarnya ditentukan Ganti sesi (tidak terjadwal)."""
        return self.shift.auto_stop_at if self.assignment.starts_at is not None else None

    @property
    def session_id(self) -> str:
        return f"{self.shift.shift_id}-S{self.assignment.seq}"

    @property
    def label(self) -> str:
        return f"{self.shift.label} - Sesi {self.assignment.seq}"


def load_ctx(db: Session, assignment: ShiftAssignment) -> Ctx:
    state = db.get(QuestionnaireParticipant, assignment.id)
    if state is None:
        state = QuestionnaireParticipant(assignment_id=assignment.id)
        db.add(state)
        db.flush()
    return Ctx(
        assignment=assignment,
        shift=assignment.shift,
        station=assignment.station,
        protocol=protocol_of(db, assignment.shift_id),
        state=state,
    )


def _event(db: Session, ctx: Ctx, type_: str, source: EventSource, payload: dict | None = None) -> None:
    record_event(
        db,
        type=type_,
        source=source,
        shift_id=ctx.shift.shift_id,
        station_id=ctx.station.id,
        payload={"seq": ctx.assignment.seq, "subject_id": ctx.assignment.subject_id} | (payload or {}),
    )


def _active_assessment(db: Session, assignment_id: int) -> Assessment | None:
    return db.scalars(
        select(Assessment).where(
            Assessment.assignment_id == assignment_id, Assessment.status.in_(ACTIVE_ASSESSMENT_STATUSES)
        )
    ).first()


def _open_session(db: Session, ctx: Ctx, now: datetime) -> None:
    """Sesi dimulai → baseline DUE (createBaseline di sessions.js)."""
    ctx.state.session_started_at = now
    assessment = Assessment(
        assessment_id=new_id("A", 10),
        assignment_id=ctx.assignment.id,
        kind="BASELINE",
        slot_index=0,
        scheduled_at=ctx.assignment.starts_at,
        available_at=now,
        status="DUE",
    )
    db.add(assessment)
    _event(db, ctx, "assessment_available", EventSource.SYSTEM,
           {"assessment_id": assessment.assessment_id, "kind": "BASELINE", "slot_index": 0})


def _close_session(db: Session, ctx: Ctx, now: datetime) -> None:
    """Sesi berakhir (closeSession di sessions.js): DUE/DEFERRED → MISSED; IN_PROGRESS dibiarkan untuk grace."""
    ctx.state.session_closed_at = now
    pending = db.scalars(
        select(Assessment).where(
            Assessment.assignment_id == ctx.assignment.id, Assessment.status.in_(("DUE", "DEFERRED"))
        )
    ).all()
    for a in pending:
        previous = a.status
        a.status, a.status_reason, a.closed_at = "MISSED", "session_closed", now
        _event(db, ctx, "assessment_missed", EventSource.SYSTEM,
               {"assessment_id": a.assessment_id, "reason": "session_closed", "previous_status": previous, "kind": a.kind})
    in_progress = db.scalars(
        select(Assessment).where(Assessment.assignment_id == ctx.assignment.id, Assessment.status == "IN_PROGRESS")
    ).all()
    ended = ctx.assignment.ends_at
    _event(db, ctx, "questionnaire_session_closed", EventSource.SYSTEM, {
        "planned_end_at": iso(ctx.planned_end_at),
        "ended_at": iso(ended),
        "missed_on_close": len(pending),
        "in_progress_grace": len(in_progress),
        "grace_until": iso(ended + ms(ctx.protocol.close_grace_ms)),
    })


# ---------------------------------------------------------------------------
# Scheduler (scheduler.js)
# ---------------------------------------------------------------------------


def _insert_slot(db: Session, ctx: Ctx, slot: int, scheduled: datetime, status: str, reason: str | None,
                 now: datetime) -> Assessment:
    a = Assessment(
        assessment_id=new_id("A", 10),
        assignment_id=ctx.assignment.id,
        kind="PERIODIC",
        slot_index=slot,
        scheduled_at=scheduled,
        available_at=now if status == "DUE" else None,
        status=status,
        status_reason=reason,
        closed_at=now if status == "MISSED" else None,
    )
    db.add(a)
    return a


def _advance_slots(db: Session, ctx: Ctx, now: datetime) -> None:
    anchor = ctx.state.schedule_anchor_at
    period = ms(ctx.protocol.period_ms)
    k = int((now - anchor) / period)
    if k < 1:
        return
    planned_end = ctx.planned_end_at
    # Slot yang jatuh pada/setelah akhir sesi tidak pernah ditawarkan (DEC-23).
    while k >= 1 and planned_end is not None and anchor + k * period >= planned_end:
        k -= 1
    if k < 1:
        return
    last = max(
        (a.slot_index for a in db.scalars(
            select(Assessment).where(Assessment.assignment_id == ctx.assignment.id, Assessment.kind == "PERIODIC")
        )),
        default=0,
    )
    if k <= last:
        return
    active = _active_assessment(db, ctx.assignment.id)

    if active is not None and active.status == "IN_PROGRESS":
        # Pertahankan form yang sedang dikerjakan; slot baru dicatat MISSED, tidak ditampilkan.
        for j in range(last + 1, k + 1):
            _insert_slot(db, ctx, j, anchor + j * period, "MISSED", "overlap_with_in_progress", now)
            _event(db, ctx, "assessment_missed", EventSource.SYSTEM, {
                "kind": "PERIODIC", "slot_index": j, "reason": "overlap_with_in_progress",
                "in_progress_assessment_id": active.assessment_id,
            })
        return

    if active is not None:
        previous = active.status
        active.status, active.status_reason, active.closed_at = "MISSED", "superseded_by_next_slot", now
        db.flush()  # bebaskan indeks "satu assessment aktif" sebelum slot baru
        _event(db, ctx, "assessment_missed", EventSource.SYSTEM, {
            "assessment_id": active.assessment_id, "kind": active.kind, "slot_index": active.slot_index,
            "reason": "superseded_by_next_slot", "previous_status": previous,
        })
    for j in range(last + 1, k):
        _insert_slot(db, ctx, j, anchor + j * period, "MISSED", "not_offered_backend_offline", now)
        _event(db, ctx, "assessment_missed", EventSource.SYSTEM,
               {"kind": "PERIODIC", "slot_index": j, "reason": "not_offered_backend_offline"})
    scheduled = anchor + k * period
    created = _insert_slot(db, ctx, k, scheduled, "DUE", None, now)
    _event(db, ctx, "assessment_available", EventSource.SYSTEM, {
        "assessment_id": created.assessment_id, "kind": "PERIODIC", "slot_index": k,
        "scheduled_at": iso(scheduled), "available_lag_ms": round((now - scheduled) / timedelta(milliseconds=1)),
    })


def _issue_reminders(db: Session, ctx: Ctx, now: datetime) -> None:
    due = db.scalars(
        select(Assessment).where(
            Assessment.assignment_id == ctx.assignment.id, Assessment.kind == "PERIODIC", Assessment.status == "DUE"
        )
    ).first()
    if due is None:
        return
    interval = ms(ctx.protocol.reminder_interval_ms)
    n = int((now - due.scheduled_at) / interval)
    if n < 1 or n <= due.last_reminder_no:
        return
    # Hanya reminder terbaru yang dibuat; yang terlewat (backend mati) tidak ditembakkan beruntun.
    due_at = due.scheduled_at + n * interval
    reminder = Reminder(reminder_id=new_id("R", 10), assessment_id=due.assessment_id, kind="LATE_START",
                        reminder_no=n, reminder_due_at=due_at, created_at=now)
    db.add(reminder)
    skipped = n - due.last_reminder_no - 1
    due.reminder_count += 1
    due.last_reminder_no = n
    _event(db, ctx, "reminder_issued", EventSource.SYSTEM, {
        "assessment_id": due.assessment_id, "reminder_id": reminder.reminder_id, "reminder_no": n,
        "reminder_due_at": iso(due_at), "skipped_before": skipped,
    })


def _issue_defer_reminders(db: Session, ctx: Ctx, now: datetime) -> None:
    """DEC-22: satu pengingat per penundaan pada deferred_at + defer_reminder_ms; status tetap DEFERRED."""
    row = db.scalars(
        select(Assessment).where(Assessment.assignment_id == ctx.assignment.id, Assessment.status == "DEFERRED")
    ).first()
    if row is None or row.deferred_at is None:
        return
    remind_at = row.deferred_at + ms(ctx.protocol.defer_reminder_ms)
    if now < remind_at:
        return
    exists = db.scalars(
        select(Reminder).where(
            Reminder.assessment_id == row.assessment_id, Reminder.kind == "DEFER", Reminder.reminder_no == row.defer_count
        )
    ).first()
    if exists is not None:
        return
    reminder = Reminder(reminder_id=new_id("R", 10), assessment_id=row.assessment_id, kind="DEFER",
                        reminder_no=row.defer_count, reminder_due_at=remind_at, created_at=now)
    db.add(reminder)
    _event(db, ctx, "defer_reminder_issued", EventSource.SYSTEM, {
        "assessment_id": row.assessment_id, "reminder_id": reminder.reminder_id, "defer_no": row.defer_count,
        "deferred_at": iso(row.deferred_at), "reminder_due_at": iso(remind_at),
        "defer_reminder_ms": ctx.protocol.defer_reminder_ms,
    })


def _mark_incomplete(db: Session, ctx: Ctx, a: Assessment, now: datetime) -> None:
    if a.status != "IN_PROGRESS":
        return
    a.status, a.status_reason, a.closed_at = "INCOMPLETE", "not_submitted_within_grace", now
    _event(db, ctx, "assessment_incomplete", EventSource.SYSTEM, {
        "assessment_id": a.assessment_id, "kind": a.kind, "slot_index": a.slot_index,
        "reason": "not_submitted_within_grace",
    })


def tick(db: Session, now: datetime) -> None:
    """Satu langkah scheduler kuesioner. Idempoten; dihitung dari waktu absolut di DB sehingga pulih setelah restart.

    Dipanggil loop server setiap detik, SETELAH lifecycle shift (yang menetapkan mulai/akhir sesi).
    """
    # Hanya sesi yang masih perlu diproses: sudah mulai, belum selesai diproses, dan (bila belum
    # dibuka) shift-nya sedang merekam — shift lama yang selesai sebelum kuesioner aktif tidak
    # dibuatkan baseline susulan. Query ini tetap kecil walau riwayat shift bertambah.
    pending = db.scalars(
        select(ShiftAssignment)
        .join(Shift, Shift.shift_id == ShiftAssignment.shift_id)
        .outerjoin(QuestionnaireParticipant, QuestionnaireParticipant.assignment_id == ShiftAssignment.id)
        .where(
            ShiftAssignment.starts_at.is_not(None),
            QuestionnaireParticipant.session_closed_at.is_(None),
            or_(
                QuestionnaireParticipant.session_started_at.is_not(None),
                Shift.status.in_((ShiftStatus.RECORDING.value, ShiftStatus.STOPPING.value)),
            ),
        )
    ).all()
    for assignment in pending:
        ctx = load_ctx(db, assignment)
        if ctx.state.session_started_at is None:
            _open_session(db, ctx, now)
        if ctx.status == "CLOSED":
            _close_session(db, ctx, now)
            continue
        if ctx.state.schedule_anchor_at is not None:
            _advance_slots(db, ctx, now)
            _issue_reminders(db, ctx, now)
        _issue_defer_reminders(db, ctx, now)  # baseline (belum ada anchor) juga bisa ditunda

    # Sesi yang sudah berakhir: form IN_PROGRESS yang melewati grace → INCOMPLETE.
    grace_rows = db.execute(
        select(Assessment, ShiftAssignment)
        .join(ShiftAssignment, ShiftAssignment.id == Assessment.assignment_id)
        .where(Assessment.status == "IN_PROGRESS", ShiftAssignment.ends_at.is_not(None))
    ).all()
    for a, assignment in grace_rows:
        ctx = load_ctx(db, assignment)
        if now > assignment.ends_at + ms(ctx.protocol.close_grace_ms):
            _mark_incomplete(db, ctx, a, now)
    db.commit()


def next_due_at(ctx: Ctx, now: datetime) -> datetime | None:
    """Jadwal berikutnya (untuk countdown tampilan saja)."""
    anchor = ctx.state.schedule_anchor_at
    if ctx.status != "ACTIVE" or anchor is None:
        return None
    period = ms(ctx.protocol.period_ms)
    k = max(1, int((now - anchor) / period) + 1)
    due = anchor + k * period
    planned_end = ctx.planned_end_at
    if planned_end is not None and due >= planned_end:
        return None
    return due


# ---------------------------------------------------------------------------
# Tablet (tablets.js): tautan per meja, penghuni, layar menunggu
# ---------------------------------------------------------------------------


def issue_tablet_link(db: Session, settings: Settings, station: Station, now: datetime) -> str:
    """Tautan baru untuk tablet meja ini; tautan lama dicabut. Token hanya ditampilkan sekali."""
    for link in db.scalars(select(TabletLink).where(TabletLink.station_id == station.id, TabletLink.revoked_at.is_(None))):
        link.revoked_at = now
    token = secrets.token_urlsafe(24)
    expires = now + timedelta(hours=settings.tablet_link_ttl_hours)
    db.add(TabletLink(token_hash=sha256(token), station_id=station.id, created_at=now, expires_at=expires))
    record_event(db, type="tablet_link_issued", source=EventSource.ADMIN, station_id=station.id,
                 payload={"station": station.name, "expires_at": iso(expires)})
    db.commit()
    return token


def resolve_tablet_token(db: Session, token: str | None, now: datetime) -> Station | None:
    """Token → meja; None bila tidak dikenal/dicabut/kedaluwarsa. Sekaligus heartbeat tablet."""
    if not isinstance(token, str) or not 20 <= len(token) <= 100:
        return None
    link = db.get(TabletLink, sha256(token))
    if link is None or link.revoked_at is not None or link.expires_at <= now:
        return None
    link.last_seen_at = now
    db.commit()
    return db.get(Station, link.station_id)


def occupant(db: Session, station: Station, now: datetime) -> ShiftAssignment | None:
    """Penghuni tablet meja ini sekarang (occupantOf):
    1. penugasan yang sedang berjalan di meja ini;
    2. bila tidak ada: penugasan yang sudah berakhir tetapi masih dalam grace dan punya form IN_PROGRESS.
    """
    active = db.scalars(
        select(ShiftAssignment)
        .join(Shift, Shift.shift_id == ShiftAssignment.shift_id)
        .where(
            ShiftAssignment.station_id == station.id,
            ShiftAssignment.starts_at.is_not(None),
            ShiftAssignment.ends_at.is_(None),
            Shift.status.in_((ShiftStatus.RECORDING.value, ShiftStatus.STOPPING.value)),
        )
        .order_by(ShiftAssignment.starts_at.desc())
    ).first()
    if active is not None:
        return active
    in_grace = db.scalars(
        select(ShiftAssignment)
        .join(Assessment, Assessment.assignment_id == ShiftAssignment.id)
        .where(
            ShiftAssignment.station_id == station.id,
            ShiftAssignment.ends_at.is_not(None),
            Assessment.status == "IN_PROGRESS",
        )
        .order_by(ShiftAssignment.ends_at.desc())
    ).first()
    if in_grace is not None:
        grace = ms(protocol_of(db, in_grace.shift_id).close_grace_ms)
        if now <= in_grace.ends_at + grace:
            return in_grace
    return None


def _upcoming(db: Session, station: Station) -> tuple[str | None, dict | None]:
    """Peserta berikutnya di meja ini + sesi yang sudah disiapkan (untuk layar menunggu)."""
    recording = db.scalars(
        select(Shift).where(Shift.status.in_((ShiftStatus.RECORDING.value, ShiftStatus.STOPPING.value)))
    ).first()
    if recording is not None:
        # Penugasan yang sudah dibuat tetapi belum mulai (tidak terjadi pada model sesi fleksibel,
        # dipertahankan untuk shift model lama).
        nxt = next((a for a in recording.assignments
                    if a.station_id == station.id and a.starts_at is None and recording.status == "recording"), None)
        if nxt is not None:
            return nxt.subject_id, {"label": f"{recording.label} - Sesi {nxt.seq}", "shift_code": recording.shift_id,
                                    "shift_seq": nxt.seq}
    prepared = db.scalars(
        select(Shift).where(Shift.status == ShiftStatus.PREPARED.value).order_by(Shift.created_at)
    ).first()
    if prepared is not None:
        first = next((a for a in prepared.assignments if a.station_id == station.id and a.seq == 1), None)
        return (first.subject_id if first else None), {
            "label": f"{prepared.label} - Sesi 1", "shift_code": prepared.shift_id, "shift_seq": 1,
        }
    return None, None


def idle_status(db: Session, station: Station, now: datetime) -> dict:
    """Tampilan tablet tanpa sesi aktif ("Menunggu sesi berikutnya")."""
    subject_id, upcoming = _upcoming(db, station)
    return {
        "server_time_utc": iso(now),
        "idle": True,
        "station": {"slot_code": station.name, "label": station.label, "assigned_subject_id": subject_id},
        "session": None,
        "participant": None,
        "current": None,
        "reminder": None,
        "next_due_at_utc": None,
        "last_submitted_at_utc": None,
        "upcoming_session": upcoming,
    }


# ---------------------------------------------------------------------------
# API peserta (assessments.js)
# ---------------------------------------------------------------------------


def public_assessment(a: Assessment | None) -> dict | None:
    if a is None:
        return None
    return {
        "assessment_id": a.assessment_id,
        "kind": a.kind,
        "slot_index": a.slot_index,
        "status": a.status,
        "status_reason": a.status_reason,
        "scheduled_at_utc": iso(a.scheduled_at),
        "available_at_utc": iso(a.available_at),
        "started_at_utc": iso(a.started_at),
        "submitted_at_utc": iso(a.submitted_at),
        "deferred_at_utc": iso(a.deferred_at),
        "deferred_reason": a.deferred_reason,
        "reminder_count": a.reminder_count,
        "kss_score": a.kss_score,
        "sp7_score": a.sp7_score,
        "submitted_after_session_end": bool(a.submitted_after_session_end),
    }


def participant_status(db: Session, ctx: Ctx, now: datetime) -> dict:
    """Status dari sisi server untuk website peserta; sekaligus heartbeat."""
    ctx.state.last_seen_at = now
    db.commit()
    current = _active_assessment(db, ctx.assignment.id)
    kind = "LATE_START" if current and current.status == "DUE" else "DEFER" if current and current.status == "DEFERRED" else None
    reminder = None
    if kind is not None:
        reminder = db.scalars(
            select(Reminder)
            .where(Reminder.assessment_id == current.assessment_id, Reminder.kind == kind)
            .order_by(Reminder.reminder_no.desc())
        ).first()
    last_submitted = db.scalars(
        select(Assessment)
        .where(Assessment.assignment_id == ctx.assignment.id, Assessment.status == "SUBMITTED")
        .order_by(Assessment.submitted_at.desc())
    ).first()
    baseline = db.scalars(
        select(Assessment).where(Assessment.assignment_id == ctx.assignment.id, Assessment.kind == "BASELINE")
    ).first()
    p = ctx.protocol
    ended = ctx.assignment.ends_at
    nxt = None if current else next_due_at(ctx, now)
    return {
        "server_time_utc": iso(now),
        "session": {
            "session_id": ctx.session_id,
            "label": ctx.label,
            "status": ctx.status,
            "started_at_utc": iso(ctx.assignment.starts_at),
            "ended_at_utc": iso(ended),
            "test_mode": bool(p.test_mode or ctx.shift.test_mode),
            # Instrumen yang ditampilkan tablet (30/11): KSS hanya bila ATC_QUESTIONNAIRE_KSS=true.
            "kss_enabled": kss_enabled(),
            "period_ms": p.period_ms,
            "reminder_interval_ms": p.reminder_interval_ms,
            "close_grace_ms": p.close_grace_ms,
            "defer_reminder_ms": p.defer_reminder_ms,
            "planned_end_at_utc": iso(ctx.planned_end_at),
            "grace_until_utc": iso(ended + ms(p.close_grace_ms)) if ended else None,
        },
        "participant": {
            "session_participant_id": f"SP-{ctx.assignment.id}",
            "slot_code": ctx.station.label,
            "subject_id": ctx.assignment.subject_id,
            "baseline_status": baseline.status if baseline else "NOT_AVAILABLE",
            "schedule_anchor_at_utc": iso(ctx.state.schedule_anchor_at),
        },
        "current": public_assessment(current),
        "reminder": None if reminder is None else {
            "reminder_id": reminder.reminder_id,
            "reminder_no": reminder.reminder_no,
            "kind": reminder.kind,
            "reminder_due_at_utc": iso(reminder.reminder_due_at),
        },
        "next_due_at_utc": iso(nxt),
        # Nomor kuesioner berkala berikutnya, untuk judul layar menunggu (6/12).
        "next_slot_index": None if nxt is None else round((nxt - ctx.state.schedule_anchor_at) / ms(p.period_ms)),
        "last_submitted_at_utc": iso(last_submitted.submitted_at) if last_submitted else None,
    }


def _own_assessment(db: Session, ctx: Ctx, assessment_id: str) -> Assessment:
    """Milik peserta lain → 404 (tidak membocorkan keberadaannya)."""
    a = db.get(Assessment, assessment_id) if isinstance(assessment_id, str) else None
    if a is None or a.assignment_id != ctx.assignment.id:
        raise QError(404, "assessment_not_found", "Kuesioner tidak ditemukan")
    return a


def start_assessment(db: Session, ctx: Ctx, assessment_id: str, body: dict, now: datetime) -> dict:
    """DUE/DEFERRED → IN_PROGRESS. started_at dicatat tepat sekali; panggilan ulang idempoten."""
    a = _own_assessment(db, ctx, assessment_id)
    if a.status == "IN_PROGRESS":
        return {"assessment": public_assessment(a), "already_started": True}
    if ctx.status != "ACTIVE":
        raise QError(409, "session_not_active", "Sesi tidak aktif; kuesioner tidak dapat dimulai")
    if a.status not in ("DUE", "DEFERRED"):
        raise QError(409, "invalid_transition", f"Kuesioner berstatus {a.status}")
    previous = a.status
    a.status = "IN_PROGRESS"
    if a.started_at is None:
        a.started_at = now
        a.client_started_at = client_iso(body.get("client_time"))
    _event(db, ctx, "assessment_started", EventSource.TABLET, {
        "assessment_id": a.assessment_id, "kind": a.kind, "slot_index": a.slot_index, "from_status": previous,
        "start_delay_ms": round((now - a.scheduled_at) / timedelta(milliseconds=1)), "reminder_count": a.reminder_count,
    })
    db.commit()
    return {"assessment": public_assessment(a), "already_started": False}


def _validate_score(value: object, maximum: int, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
        raise QError(400, "invalid_score", f"{field} harus bilangan bulat 1..{maximum}")
    return value


def kss_enabled() -> bool:
    """KSS dipakai lagi? (ATC_QUESTIONNAIRE_KSS; bawaan false sejak 30/11)."""
    from app.config import get_settings  # impor lambat: modul ini dipakai juga oleh test tanpa settings

    return get_settings().questionnaire_kss


def submit_assessment(db: Session, ctx: Ctx, assessment_id: str, body: dict, idempotency_key: str | None,
                      now: datetime) -> dict:
    """IN_PROGRESS → SUBMITTED. Wajib Idempotency-Key; retry identik mengembalikan hasil yang sama."""
    if not isinstance(idempotency_key, str) or not IDEMPOTENCY_KEY.fullmatch(idempotency_key):
        raise QError(400, "idempotency_key_required", "Header Idempotency-Key wajib (8–128 karakter A-Z a-z 0-9 _ -)")
    kss, sp7 = body.get("kss_score"), body.get("sp7_score")
    a = _own_assessment(db, ctx, assessment_id)
    if a.status == "SUBMITTED":
        if a.submit_idempotency_key == idempotency_key and a.kss_score == kss and a.sp7_score == sp7:
            return {"assessment": public_assessment(a), "replayed": True}
        raise QError(409, "already_submitted", "Kuesioner ini sudah tersimpan sebelumnya")
    # KSS diarsipkan (30/11): bila ATC_QUESTIONNAIRE_KSS=false hanya SP-7 yang diterima.
    if kss_enabled():
        _validate_score(kss, 9, "kss_score")
    elif kss is not None:
        raise QError(400, "invalid_input", "KSS tidak dipakai (ATC_QUESTIONNAIRE_KSS=false); kirim sp7_score saja")
    _validate_score(sp7, 7, "sp7_score")
    if a.status != "IN_PROGRESS":
        raise QError(409, "not_started", f'Tekan "Mulai Mengisi" terlebih dahulu (status {a.status})')
    after_end = False
    if ctx.status == "CLOSED":
        grace_until = ctx.assignment.ends_at + ms(ctx.protocol.close_grace_ms)
        if now > grace_until:
            _mark_incomplete(db, ctx, a, now)
            db.commit()  # status INCOMPLETE tetap tersimpan walau submit ditolak
            raise QError(409, "grace_expired", "Batas waktu pengisian setelah sesi berakhir sudah lewat")
        after_end = True
    a.status = "SUBMITTED"
    a.submitted_at = a.closed_at = now
    a.kss_score, a.sp7_score = kss, sp7
    a.submit_idempotency_key = idempotency_key
    a.submitted_after_session_end = after_end
    a.client_submitted_at = client_iso(body.get("client_time"))
    _event(db, ctx, "assessment_submitted", EventSource.TABLET, {
        "assessment_id": a.assessment_id, "kind": a.kind, "slot_index": a.slot_index,
        "kss_score": kss, "sp7_score": sp7,
        "fill_duration_ms": round((now - a.started_at) / timedelta(milliseconds=1)),
        "submit_delay_from_schedule_ms": round((now - a.scheduled_at) / timedelta(milliseconds=1)),
        "submitted_after_session_end": after_end,
    })
    if a.kind == "BASELINE" and ctx.state.baseline_submitted_at is None:
        anchor = max(ctx.assignment.starts_at, now) if ctx.status == "ACTIVE" else None
        ctx.state.baseline_submitted_at = now
        ctx.state.schedule_anchor_at = anchor
        _event(db, ctx, "schedule_anchored", EventSource.SYSTEM, {
            "schedule_anchor_at": iso(anchor),
            "first_periodic_due_at": iso(anchor + ms(ctx.protocol.period_ms)) if anchor else None,
        })
    db.commit()
    return {"assessment": public_assessment(a), "replayed": False}


def defer_assessment(db: Session, ctx: Ctx, assessment_id: str, body: dict, now: datetime) -> dict:
    """DUE → DEFERRED. Reminder terlambat-mulai berhenti; satu pengingat penundaan setelah defer_reminder_ms."""
    reason = body.get("reason")
    if reason not in DEFER_REASONS:
        raise QError(400, "invalid_input", 'reason harus "tugas_operasional" atau "lainnya"')
    try:
        note = clean_short_text(body.get("note"), field="note", max_len=200)
    except ValueError as exc:
        raise QError(400, "invalid_input", str(exc)) from exc
    a = _own_assessment(db, ctx, assessment_id)
    if ctx.status != "ACTIVE":
        raise QError(409, "session_not_active", "Sesi tidak aktif")
    if a.status == "DEFERRED":
        return {"assessment": public_assessment(a), "already_deferred": True}
    if a.status != "DUE":
        raise QError(409, "invalid_transition", f"Kuesioner berstatus {a.status}, tidak dapat ditunda")
    a.status, a.deferred_at, a.deferred_reason, a.deferred_note = "DEFERRED", now, reason, note
    a.defer_count += 1
    _event(db, ctx, "assessment_deferred", EventSource.TABLET, {
        "assessment_id": a.assessment_id, "kind": a.kind, "slot_index": a.slot_index, "reason": reason, "note": note,
    })
    db.commit()
    return {"assessment": public_assessment(a), "already_deferred": False}


def resume_assessment(db: Session, ctx: Ctx, assessment_id: str, now: datetime) -> dict:
    """DEFERRED → DUE. Reminder berlanjut pada kelipatan interval BERIKUTNYA; yang jatuh selama ditunda tidak ditembakkan."""
    a = _own_assessment(db, ctx, assessment_id)
    if ctx.status != "ACTIVE":
        raise QError(409, "session_not_active", "Sesi tidak aktif")
    if a.status != "DEFERRED":
        raise QError(409, "invalid_transition", f"Kuesioner berstatus {a.status}")
    elapsed = int((now - a.scheduled_at) / ms(ctx.protocol.reminder_interval_ms))
    a.status, a.resumed_at = "DUE", now
    a.last_reminder_no = max(a.last_reminder_no, max(0, elapsed))
    _event(db, ctx, "assessment_resumed", EventSource.TABLET,
           {"assessment_id": a.assessment_id, "kind": a.kind, "slot_index": a.slot_index})
    db.commit()
    return {"assessment": public_assessment(a)}


def ack_reminder(db: Session, ctx: Ctx, reminder_id: str, now: datetime) -> dict:
    """Banner reminder benar-benar dirender di tablet. Bukan bukti peserta membacanya."""
    r = db.get(Reminder, reminder_id) if isinstance(reminder_id, str) else None
    owner = db.get(Assessment, r.assessment_id) if r is not None else None
    if r is None or owner is None or owner.assignment_id != ctx.assignment.id:
        raise QError(404, "reminder_not_found", "Reminder tidak ditemukan")
    if r.displayed_ack_at is None:
        r.displayed_ack_at = now
        _event(db, ctx, "reminder_displayed", EventSource.TABLET, {
            "assessment_id": r.assessment_id, "reminder_id": reminder_id, "reminder_no": r.reminder_no,
            "display_lag_ms": round((now - r.reminder_due_at) / timedelta(milliseconds=1)),
        })
        db.commit()
    return {"ok": True}
