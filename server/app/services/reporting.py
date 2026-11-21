"""Status & ekspor kuesioner/PVT untuk dashboard admin (K3) — port `src/services/reporting.js`
dan `pvtStatusFor` (`src/services/pvt.js`) branch `test-questionnaire`.

Hanya MEMBACA data (tidak membuat baris protokol/peserta seperti `questionnaire.load_ctx`).

Penyesuaian sisi admin (docs/arsitektur_kuesioner.md §7):
- unit monitoring & ekspor = **shift** (dua sesi, dua meja), bukan sesi kuesioner tunggal;
- `session_id` = `<shift_id>-S<seq>` dan `session_participant_id` = `SP-<id penugasan>` (sama dengan yang
  dilihat tablet); `slot_code` = nama meja;
- tabel `recordings` dan `pvt_rejections` tidak ada: video terhubung lewat manifest shift, dan impor
  file PVT tidak dipindah;
- `events` = `session_events` shift itu (video, kuesioner, PVT dalam satu log).
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SessionEvent, Shift, ShiftAssignment
from app.models_pvt import PvtResult, PvtTrial
from app.models_questionnaire import (
    ACTIVE_ASSESSMENT_STATUSES,
    Assessment,
    QuestionnaireParticipant,
    QuestionnaireProtocol,
    Reminder,
)
from app.services import questionnaire as q
from app.services.questionnaire import ONLINE_WINDOW, iso
from app.services.shifts import get_shift

EXPORT_FORMAT = "atc-shift-questionnaire-export.v1"
PHASES = ("PRE", "POST")


# ---------------------------------------------------------------------------
# Status untuk dashboard
# ---------------------------------------------------------------------------


def _protocol(db: Session, shift_id: str) -> QuestionnaireProtocol:
    """Protokol shift; shift lama (sebelum K1) memakai bawaan tanpa menulis ke DB."""
    return db.get(QuestionnaireProtocol, shift_id) or QuestionnaireProtocol(
        shift_id=shift_id, **q.PROTOCOL_DEFAULTS, test_mode=False
    )


def _ctx(db: Session, assignment: ShiftAssignment, protocol: QuestionnaireProtocol) -> q.Ctx:
    state = db.get(QuestionnaireParticipant, assignment.id) or QuestionnaireParticipant(assignment_id=assignment.id)
    return q.Ctx(assignment=assignment, shift=assignment.shift, station=assignment.station, protocol=protocol, state=state)


def _schedule_state(ctx: q.Ctx) -> str:
    if ctx.status == "CLOSED":
        return "CLOSED"
    if ctx.status == "ACTIVE":
        return "SCHEDULED" if ctx.state.schedule_anchor_at else "WAITING_BASELINE"
    return "WAITING_SESSION"


def participant_panel(db: Session, assignment: ShiftAssignment, now: datetime,
                      protocol: QuestionnaireProtocol | None = None) -> dict:
    """Satu panel peserta (sessionStatus → participants[] branch kuesioner)."""
    ctx = _ctx(db, assignment, protocol or _protocol(db, assignment.shift_id))
    assessments = list(db.scalars(
        select(Assessment).where(Assessment.assignment_id == assignment.id)
        .order_by(Assessment.kind, Assessment.slot_index)
    ))
    current = next((a for a in assessments if a.status in ACTIVE_ASSESSMENT_STATUSES), None)
    counts: dict[str, int] = {}
    for a in assessments:
        counts[a.status] = counts.get(a.status, 0) + 1
    baseline = next((a for a in assessments if a.kind == "BASELINE"), None)
    seen = ctx.state.last_seen_at
    return {
        "session_participant_id": f"SP-{assignment.id}",
        "session_id": ctx.session_id,
        "seq": assignment.seq,
        "station": ctx.station.name,
        "station_label": ctx.station.label,
        "subject_id": assignment.subject_id,
        "subject_note": assignment.subject.note,
        "session_status": ctx.status,
        "session_started_at_utc": iso(assignment.starts_at),
        "session_ended_at_utc": iso(assignment.ends_at),
        "online": seen is not None and now - seen <= ONLINE_WINDOW,
        "last_seen_at_utc": iso(seen),
        "baseline_status": baseline.status if baseline else "NOT_AVAILABLE",
        "baseline_submitted_at_utc": iso(ctx.state.baseline_submitted_at),
        "schedule_state": _schedule_state(ctx),
        "schedule_anchor_at_utc": iso(ctx.state.schedule_anchor_at),
        "next_due_at_utc": None if current else iso(q.next_due_at(ctx, now)),
        "current": q.public_assessment(current),
        "counts": counts,
        "recent": [q.public_assessment(a) for a in assessments if a.status != "DUE"][-6:],
    }


def pvt_status_for(db: Session, shift_id: str, subject_id: str) -> dict:
    """Status PVT PRE/POST satu subjek pada shift (pvtStatusFor branch kuesioner)."""
    rows = list(db.scalars(
        select(PvtResult).where(PvtResult.shift_id == shift_id, PvtResult.subject_id == subject_id)
        .order_by(PvtResult.received_at)
    ))
    out = {}
    for phase in PHASES:
        for_phase = [r for r in rows if r.phase == phase]
        completed = next((r for r in for_phase if r.status == "COMPLETED"), None)
        latest = completed or (for_phase[-1] if for_phase else None)
        out[phase] = {"state": "BELUM ADA DATA", "attempts": 0} if latest is None else {
            "state": "DITERIMA" if completed else latest.status,
            "attempts": len(for_phase),
            "pvt_run_id": latest.pvt_run_id,
            "validation_status": latest.validation_status,
            "flags": list(latest.flags),
            "median_rt_ms": latest.median_rt_ms,
            "lapses": latest.lapses,
            "performance_score": latest.performance_score,
        }
    return out


def _assignments(shift: Shift) -> list[ShiftAssignment]:
    return sorted(shift.assignments, key=lambda a: (a.seq, a.station.name))


def _subjects(shift: Shift) -> list[tuple[str, str | None]]:
    seen: dict[str, str | None] = {}
    for a in _assignments(shift):
        seen.setdefault(a.subject_id, a.subject.note)
    return list(seen.items())


def shift_questionnaire(db: Session, shift_id: str, now: datetime) -> dict:
    """Kuesioner & PVT satu shift untuk halaman detail shift."""
    shift = get_shift(db, shift_id)
    protocol = _protocol(db, shift_id)
    return {
        "server_time_utc": iso(now),
        "shift_id": shift.shift_id,
        "test_mode": bool(protocol.test_mode or shift.test_mode),
        "protocol": {
            "period_ms": protocol.period_ms,
            "reminder_interval_ms": protocol.reminder_interval_ms,
            "close_grace_ms": protocol.close_grace_ms,
            "defer_reminder_ms": protocol.defer_reminder_ms,
        },
        "participants": [participant_panel(db, a, now, protocol) for a in _assignments(shift)],
        "pvt": [
            {"subject_id": sid, "subject_note": note, **pvt_status_for(db, shift.shift_id, sid)}
            for sid, note in _subjects(shift)
        ],
        "csv_tables": list(TABLES),
    }


# ---------------------------------------------------------------------------
# Ekspor per shift
# ---------------------------------------------------------------------------


def _ms_between(later: datetime | None, earlier: datetime | None) -> int | None:
    if later is None or earlier is None:
        return None
    return round((later - earlier).total_seconds() * 1000)


def _participants(db: Session, shift: Shift) -> list[dict]:
    rows = []
    for a in _assignments(shift):
        state = db.get(QuestionnaireParticipant, a.id)
        ctx = _ctx(db, a, _protocol(db, shift.shift_id))
        rows.append({
            "session_participant_id": f"SP-{a.id}",
            "session_id": ctx.session_id,
            "shift_id": shift.shift_id,
            "shift_seq": a.seq,
            "subject_id": a.subject_id,
            "slot_code": a.station.name,
            "baseline_submitted_at_utc": iso(state.baseline_submitted_at) if state else None,
            "schedule_anchor_at_utc": iso(state.schedule_anchor_at) if state else None,
            "last_seen_at_utc": iso(state.last_seen_at) if state else None,
            "session_started_at_utc": iso(a.starts_at),
            "session_planned_end_at_utc": iso(ctx.planned_end_at),
            "session_ended_at_utc": iso(a.ends_at),
        })
    return rows


def _assessments(db: Session, shift: Shift) -> list[dict]:
    protocol = _protocol(db, shift.shift_id)
    test_mode = bool(protocol.test_mode or shift.test_mode)
    rows = []
    for a in _assignments(shift):
        state = db.get(QuestionnaireParticipant, a.id)
        for x in db.scalars(
            select(Assessment).where(Assessment.assignment_id == a.id).order_by(Assessment.kind, Assessment.slot_index)
        ):
            rows.append({
                "session_id": f"{shift.shift_id}-S{a.seq}",
                "shift_id": shift.shift_id,
                "shift_seq": a.seq,
                "subject_id": a.subject_id,
                "session_participant_id": f"SP-{a.id}",
                "slot_code": a.station.name,
                "assessment_id": x.assessment_id,
                "kind": x.kind,
                "slot_index": x.slot_index,
                "schedule_anchor_at_utc": iso(state.schedule_anchor_at) if state else None,
                "scheduled_at_utc": iso(x.scheduled_at),
                "available_at_utc": iso(x.available_at),
                "status": x.status,
                "status_reason": x.status_reason,
                "started_at_utc": iso(x.started_at),
                "submitted_at_utc": iso(x.submitted_at),
                "closed_at_utc": iso(x.closed_at),
                "kss_score": x.kss_score,
                "sp7_score": x.sp7_score,
                "reminder_count": x.reminder_count,
                "deferred_at_utc": iso(x.deferred_at),
                "deferred_reason": x.deferred_reason,
                "deferred_note": x.deferred_note,
                "defer_count": x.defer_count,
                "resumed_at_utc": iso(x.resumed_at),
                "submitted_after_session_end": int(bool(x.submitted_after_session_end)),
                "fill_duration_ms": _ms_between(x.submitted_at, x.started_at),
                "start_delay_ms": _ms_between(x.started_at, x.scheduled_at),
                "client_started_at": x.client_started_at,
                "client_submitted_at": x.client_submitted_at,
                "test_mode": int(test_mode),
            })
    return rows


def _reminders(db: Session, shift: Shift) -> list[dict]:
    rows = []
    for a in _assignments(shift):
        for r in db.scalars(
            select(Reminder).join(Assessment, Assessment.assessment_id == Reminder.assessment_id)
            .where(Assessment.assignment_id == a.id).order_by(Reminder.reminder_due_at)
        ):
            rows.append({
                "session_id": f"{shift.shift_id}-S{a.seq}",
                "subject_id": a.subject_id,
                "slot_code": a.station.name,
                "assessment_id": r.assessment_id,
                "reminder_id": r.reminder_id,
                "kind": r.kind,
                "reminder_no": r.reminder_no,
                "reminder_due_at_utc": iso(r.reminder_due_at),
                "created_at_utc": iso(r.created_at),
                "displayed_ack_at_utc": iso(r.displayed_ack_at),
            })
    return rows


def _pvt_results(db: Session, shift: Shift) -> list[dict]:
    return [{
        "pvt_result_id": r.pvt_result_id, "pvt_run_id": r.pvt_run_id, "source_system": r.source_system,
        "shift_id": r.shift_id, "subject_id": r.subject_id, "phase": r.phase, "status": r.status,
        "test_started_at_utc": r.test_started_at, "test_ended_at_utc": r.test_ended_at, "duration_s": r.duration_s,
        "protocol_name": r.protocol_name, "protocol_version": r.protocol_version,
        "validation_status": r.validation_status, "n_trials": r.n_trials, "median_rt_ms": r.median_rt_ms,
        "mean_rt_ms": r.mean_rt_ms, "lapses": r.lapses, "false_starts": r.false_starts, "timeouts": r.timeouts,
        "mean_inv_rt": r.mean_inv_rt, "slowest10_inv_rt": r.slowest10_inv_rt, "fastest10_rt_ms": r.fastest10_rt_ms,
        "performance_score": r.performance_score, "flags_json": json.dumps(list(r.flags)),
        "received_at_utc": iso(r.received_at), "received_via": r.received_via, "source_file": r.source_file,
    } for r in db.scalars(
        select(PvtResult).where(PvtResult.shift_id == shift.shift_id)
        .order_by(PvtResult.subject_id, PvtResult.phase, PvtResult.received_at)
    )]


def _pvt_trials(db: Session, shift: Shift) -> list[dict]:
    return [{
        "shift_id": r.shift_id, "subject_id": r.subject_id, "phase": r.phase, "pvt_run_id": r.pvt_run_id,
        "trial_index": t.trial_index, "stimulus_onset_ms": t.stimulus_onset_ms, "response_ms": t.response_ms,
        "rt_ms": t.rt_ms, "outcome": t.outcome,
    } for r, t in db.execute(
        select(PvtResult, PvtTrial).join(PvtTrial, PvtTrial.pvt_result_id == PvtResult.pvt_result_id)
        .where(PvtResult.shift_id == shift.shift_id)
        .order_by(PvtResult.subject_id, PvtResult.phase, PvtResult.received_at, PvtTrial.trial_index)
    ).all()]


def _events(db: Session, shift: Shift) -> list[dict]:
    return [{
        "event_id": e.id, "server_ts_utc": iso(e.server_ts), "client_ts_utc": iso(e.client_ts), "source": e.source,
        "station": e.station.name if e.station else None, "type": e.type,
        "payload_json": json.dumps(e.payload, ensure_ascii=False) if e.payload is not None else None,
    } for e in db.scalars(select(SessionEvent).where(SessionEvent.shift_id == shift.shift_id).order_by(SessionEvent.id))]


TABLES = {
    "participants": _participants,
    "assessments": _assessments,
    "reminders": _reminders,
    "pvt_results": _pvt_results,
    "pvt_trials": _pvt_trials,
    "events": _events,
}


def export_shift_json(db: Session, shift_id: str, now: datetime) -> dict:
    shift = get_shift(db, shift_id)
    protocol = _protocol(db, shift_id)
    test_mode = bool(protocol.test_mode or shift.test_mode)
    out: dict = {
        "export_format": EXPORT_FORMAT,
        "exported_at_utc": iso(now),
        "notes": [
            "Semua timestamp *_utc adalah waktu server (UTC). client_* adalah jam perangkat dan tidak tepercaya.",
            "submitted_at_utc = saat server menyimpan jawaban, bukan saat layar disentuh.",
            "Sesi kuesioner = sesi shift: session_id = <shift_id>-S<seq>; slot_code = meja. "
            "Video shift ini: manifest di /api/admin/shifts/<shift_id>/manifest.",
            "PVT dari halaman /pvt/ (PVT-B): klasifikasi & ringkasan dihitung ulang server; validation_status UNVALIDATED.",
            "MODE UJI: interval shift ini dipercepat dan TIDAK sesuai protokol 15/2/5 menit."
            if test_mode else "Interval protokol: 15 menit / reminder 2 menit / grace 5 menit.",
        ],
        "shift": {
            "shift_id": shift.shift_id, "label": shift.label, "note": shift.note, "status": shift.status,
            "test_mode": test_mode, "session_duration_min": shift.session_duration_min,
            "start_requested_at_utc": iso(shift.start_requested_at), "first_segment_at_utc": iso(shift.first_segment_at),
            "swap_at_utc": iso(shift.swap_at), "auto_stop_at_utc": iso(shift.auto_stop_at),
            "stop_requested_at_utc": iso(shift.stop_requested_at), "finalized_at_utc": iso(shift.finalized_at),
            "stop_reason": shift.stop_reason,
            "protocol": {
                "period_ms": protocol.period_ms, "reminder_interval_ms": protocol.reminder_interval_ms,
                "close_grace_ms": protocol.close_grace_ms, "defer_reminder_ms": protocol.defer_reminder_ms,
            },
        },
    }
    for name, query in TABLES.items():
        out[name] = query(db, shift)
    out["events"] = [{**{k: v for k, v in e.items() if k != "payload_json"},
                      "payload": json.loads(e["payload_json"]) if e["payload_json"] else None} for e in out["events"]]
    out["pvt_results"] = [{**{k: v for k, v in r.items() if k != "flags_json"}, "flags": json.loads(r["flags_json"])}
                          for r in out["pvt_results"]]
    return out


class UnknownTable(ValueError):
    pass


def export_shift_csv(db: Session, shift_id: str, table: str) -> str:
    shift = get_shift(db, shift_id)
    query = TABLES.get(table)
    if query is None:
        raise UnknownTable(f"table harus salah satu: {', '.join(TABLES)}")
    return to_csv(query(db, shift))


def to_csv(rows: list[dict]) -> str:
    if not rows:
        return ""
    headers = list(rows[0])
    lines = [",".join(headers)]
    lines += [",".join(_csv_cell(row[h]) for h in headers) for row in rows]
    return "\r\n".join(lines) + "\r\n"


def _csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, float) and value.is_integer():
        text = str(int(value))  # 450.0 → "450", sama dengan String(450) di JavaScript
    else:
        text = str(value)
    # Cegah formula injection di spreadsheet (sama dengan reporting.js).
    if isinstance(value, str) and text[:1] in ("=", "+", "@", "\t", "\r", "-") and not _starts_with_number(text):
        text = "'" + text
    if any(c in text for c in '",\r\n'):
        text = '"' + text.replace('"', '""') + '"'
    return text


def _starts_with_number(text: str) -> bool:
    body = text[1:] if text.startswith("-") else text
    return body[:1].isdigit()
