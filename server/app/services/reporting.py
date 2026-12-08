"""Status kuesioner/PVT per shift dan ekspor .xlsx untuk dashboard admin. Hanya membaca data."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.labeling import service as labeling
from app.models import RecordingSegment, Shift, ShiftAssignment
from app.models_labeling import EyeCalibration
from app.models_pvt import PvtResult, PvtTrial
from app.models_questionnaire import (
    ACTIVE_ASSESSMENT_STATUSES,
    Assessment,
    QuestionnaireParticipant,
    QuestionnaireProtocol,
)
from app.services import questionnaire as q
from app.services.questionnaire import ONLINE_WINDOW, iso
from app.services.organize import session_of
from app.services.shifts import get_shift
from app.services.xlsx import Link, Sheet, write_xlsx

PHASES = ("PRE", "POST")


# ---------------------------------------------------------------------------
# Status untuk dashboard
# ---------------------------------------------------------------------------


def _protocol(db: Session, shift_id: str) -> QuestionnaireProtocol:
    """Protokol shift, atau bawaan tanpa menulis ke DB."""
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
    """Status kuesioner satu peserta sesi."""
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
    """Status PVT PRE/POST satu subjek pada shift."""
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
    """Kuesioner dan PVT satu shift untuk halaman detail shift."""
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
    }




# ---------------------------------------------------------------------------
# Ekspor .xlsx per shift (waktu lokal ATC_DISPLAY_TZ)
# ---------------------------------------------------------------------------

STATUS_LABEL = {
    "DUE": "Menunggu diisi", "DEFERRED": "Ditunda", "IN_PROGRESS": "Sedang diisi", "SUBMITTED": "Tersimpan",
    "MISSED": "Terlewat", "INCOMPLETE": "Tidak selesai",
}
PVT_PHASE_LABEL = {"PRE": "Awal", "POST": "Akhir"}
PVT_STATUS_LABEL = {"COMPLETED": "Diterima", "ABORTED": "Dibatalkan", "INTERRUPTED": "Terputus", "FAILED": "Gagal"}
PVT_OUTCOME_LABEL = {"VALID": "Valid", "LAPSE": "Lapse", "FALSE_START": "False start", "TIMEOUT": "Timeout"}


def _shift_has_kss(db: Session, shift: Shift) -> bool:
    ids = [a.id for a in shift.assignments]
    return bool(ids) and db.scalars(
        select(Assessment.assessment_id).where(Assessment.assignment_id.in_(ids), Assessment.kss_score.is_not(None)).limit(1)
    ).first() is not None


def show_kss(db: Session, settings: Settings, shift: Shift) -> bool:
    """Kolom KSS tampil bila KSS aktif atau shift ini punya nilai KSS."""
    return settings.questionnaire_kss or _shift_has_kss(db, shift)


def _seconds(later: datetime | None, earlier: datetime | None) -> float | None:
    if later is None or earlier is None:
        return None
    return round((later - earlier).total_seconds(), 3)


class _Export:
    def __init__(self, db: Session, settings: Settings, shift: Shift) -> None:
        self.db, self.settings, self.shift = db, settings, shift
        self.tz = ZoneInfo(settings.display_tz)
        self.names = dict(_subjects(shift))

    def local(self, value: datetime | str | None) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, str):  # jam perangkat PVT, ISO 8601 UTC
            value = datetime.fromisoformat(value)
        return value.astimezone(self.tz).replace(tzinfo=None)

    def name(self, subject_id: str) -> str:
        return self.names.get(subject_id) or ""

    def _link(self, file_path: str) -> Link:
        # Relatif terhadap folder shift: tautan jalan bila .xlsx disimpan di folder itu
        prefix = f"{self.shift.recording_dir}/" if self.shift.recording_dir else ""
        target = file_path[len(prefix):] if prefix and file_path.startswith(prefix) else file_path
        return Link(target, PurePosixPath(file_path).name)

    def video(self) -> Sheet:
        seat = {(a.seq, a.station_id): a for a in self.shift.assignments}
        rows = []
        for seg in self.db.scalars(select(RecordingSegment).where(RecordingSegment.shift_id == self.shift.shift_id)):
            start = seg.file_start_at or seg.created_at
            seq = session_of(self.shift, start)
            a = seat.get((seq, seg.station_id))
            end = start + timedelta(seconds=seg.duration_s) if seg.duration_s is not None else None
            rows.append([
                seq, seg.station.label, seg.camera.capitalize(), a.subject_id if a else "",
                self.name(a.subject_id) if a else "", self.local(start), self.local(end),
                round(seg.duration_s, 3) if seg.duration_s is not None else None, self._link(seg.file_path),
            ])
        rows.sort(key=lambda r: (r[0], r[1], r[2] != "Wajah", r[5]))
        return Sheet("Video", ["Sesi", "Meja", "Kamera", "ID Subjek", "Nama", "Mulai", "Selesai", "Durasi (s)", "File"], rows)

    def sessions(self) -> Sheet:
        rows = [[
            a.seq, a.station.label, a.subject_id, self.name(a.subject_id),
            self.local(a.starts_at), self.local(a.ends_at), _seconds(a.ends_at, a.starts_at),
        ] for a in _assignments(self.shift)]
        return Sheet("Sesi", ["Sesi", "Meja", "ID Subjek", "Nama", "Mulai", "Selesai", "Durasi (s)"], rows)

    def questionnaire(self) -> Sheet:
        with_kss = show_kss(self.db, self.settings, self.shift)
        rows = []
        for a in _assignments(self.shift):
            for x in self.db.scalars(
                select(Assessment).where(Assessment.assignment_id == a.id).order_by(Assessment.kind, Assessment.slot_index)
            ):
                rows.append([
                    a.seq, a.station.label, a.subject_id, self.name(a.subject_id),
                    "Baseline" if x.kind == "BASELINE" else f"Berkala {x.slot_index}",
                    self.local(x.scheduled_at), self.local(x.submitted_at), x.sp7_score,
                    *([x.kss_score] if with_kss else []), STATUS_LABEL.get(x.status, x.status),
                ])
        headers = ["Sesi", "Meja", "ID Subjek", "Nama", "Jenis", "Jadwal", "Tersimpan", "SP-7",
                   *(["KSS"] if with_kss else []), "Status"]
        return Sheet("Kuesioner", headers, rows)

    def _pvt_results(self) -> list[PvtResult]:
        order = {sid: i for i, sid in enumerate(self.names)}
        results = self.db.scalars(select(PvtResult).where(PvtResult.shift_id == self.shift.shift_id))
        return sorted(results, key=lambda r: (order.get(r.subject_id, len(order)), r.subject_id,
                                              PHASES.index(r.phase), r.received_at))

    def pvt(self) -> Sheet:
        rows = [[
            r.subject_id, self.name(r.subject_id), PVT_PHASE_LABEL.get(r.phase, r.phase),
            self.local(r.test_started_at), self.local(r.test_ended_at), r.median_rt_ms, r.lapses,
            r.false_starts, r.performance_score, PVT_STATUS_LABEL.get(r.status, r.status),
        ] for r in self._pvt_results()]
        return Sheet("PVT", ["ID Subjek", "Nama", "Fase", "Mulai", "Selesai", "Median RT (ms)", "Lapse",
                             "False Start", "Skor (%)", "Status"], rows)

    def pvt_stimuli(self) -> Sheet:
        """Stimulus tes yang diterima saja (satu per subjek per fase), agar ID Subjek + Fase cukup untuk join."""
        rows = []
        for r in self._pvt_results():
            if r.status != "COMPLETED":
                continue
            for t in self.db.scalars(
                select(PvtTrial).where(PvtTrial.pvt_result_id == r.pvt_result_id).order_by(PvtTrial.trial_index)
            ):
                rows.append([r.subject_id, PVT_PHASE_LABEL.get(r.phase, r.phase), t.trial_index,
                             t.stimulus_onset_ms, t.rt_ms, PVT_OUTCOME_LABEL.get(t.outcome, t.outcome)])
        return Sheet("PVT_Stimulus", ["ID Subjek", "Fase", "No", "Onset (ms)", "RT (ms)", "Hasil"], rows)

    def eye_labels(self) -> list[Sheet]:
        """Sheet tambahan hanya bila shift ini punya window PERCLOS."""
        windows = labeling.windows_of_shift(self.db, self.shift.shift_id)
        if not windows:
            return []
        seat = {a.id: a for a in self.shift.assignments}
        rows = [[
            seat[w.assignment_id].seq, seat[w.assignment_id].station.label, w.participant_id,
            self.name(w.participant_id), w.source, w.window_index + 1, self.local(w.window_start),
            self.local(w.window_end), w.perclos, w.valid_coverage, w.effective_fps, w.window_quality_status,
            w.eye_label, w.eye_label_status, w.sp7_score, self.local(w.sp7_timestamp), w.sp7_alignment_delta_s,
            w.refined_label, w.refined_label_status, w.perclos_threshold, w.fatigue_sp7_min,
            w.nonfatigue_sp7_max, w.calibration_id, w.config_version,
        ] for w in windows]
        label_sheet = Sheet("Label_Mata", [
            "Sesi", "Meja", "ID Subjek", "Nama", "Sumber", "Window", "Mulai", "Selesai", "PERCLOS (0-1)",
            "Coverage", "FPS", "Kualitas", "Label Mata", "Status Mata", "SP-7", "Waktu SP-7", "Selisih (s)",
            "Label Fusi", "Status Fusi", "Ambang PERCLOS", "SP-7 Fatigue Min", "SP-7 Non-Fatigue Max",
            "ID Kalibrasi", "Versi Konfigurasi",
        ], rows)
        used = {w.calibration_id for w in windows if w.calibration_id}
        calibrations = self.db.scalars(
            select(EyeCalibration).where(EyeCalibration.calibration_id.in_(used)).order_by(EyeCalibration.created_at)
        )
        calibration_rows = [[
            c.calibration_id, c.subject_id, self.name(c.subject_id), self.local(c.created_at), c.status, c.method,
            c.ear_open_left, c.ear_open_right, c.ear_closed_left, c.ear_closed_right, c.threshold_left,
            c.threshold_right, c.closure_ratio, c.yaw_ref, c.pitch_ref, c.open_samples, c.closed_samples,
        ] for c in calibrations]
        return [label_sheet, Sheet("Kalibrasi_Mata", [
            "ID Kalibrasi", "ID Subjek", "Nama", "Dibuat", "Status", "Metode", "EAR Terbuka Kiri",
            "EAR Terbuka Kanan", "EAR Tertutup Kiri", "EAR Tertutup Kanan", "Ambang Kiri", "Ambang Kanan",
            "Rasio Penutupan", "Yaw Acuan", "Pitch Acuan", "Sampel Terbuka", "Sampel Tertutup",
        ], calibration_rows)]


def export_xlsx(db: Session, settings: Settings, shift_id: str) -> tuple[bytes, str]:
    """Isi file .xlsx dan nama filenya (nama folder rekaman shift)."""
    shift = get_shift(db, shift_id)
    export = _Export(db, settings, shift)
    sheets = [export.video(), export.sessions(), export.questionnaire(), export.pvt(), export.pvt_stimuli(),
              *export.eye_labels()]
    return write_xlsx(sheets), f"{shift.recording_dir or shift.shift_id}.xlsx"
