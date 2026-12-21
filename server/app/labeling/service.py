"""Operasi database pelabelan: sesi, konfigurasi, kalibrasi, window, fusi SP-7, dan hitung ulang."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.labeling import core, store
from app.labeling.config import LabelingConfig, config_from_dict
from app.models import (
    RECORDING_STATUSES,
    EventSource,
    SessionEvent,
    Shift,
    ShiftAssignment,
    Station,
    Subject,
    new_random_id,
)
from app.models_labeling import (
    CALIBRATION_PHASES,
    EyeCalibration,
    LabelingConfigRecord,
    LabelingShiftConfig,
    PerclosWindow,
)
from app.models_questionnaire import Assessment
from app.services.events import record_event
from app.timeutil import utc_now

LABEL_VERSION = "perclos-and-sp7-1"
# Permintaan rekam kalibrasi yang tidak diambil proses pelabelan dalam waktu ini dibatalkan
CAPTURE_REQUEST_TTL_S = 60
# Mata terpejam sukarela saat kalibrasi bukan kantuk: rentang ini tidak dihitung dalam PERCLOS.
# Dimulai sedikit sebelum perekaman (subjek diminta memejam dulu) sampai sesudahnya.
CAPTURE_EVENT = "eye_calibration_capture"
EXCLUDE_AFTER_CAPTURE_S = 3.0
# Commit berkala agar hitung ulang shift panjang tidak menahan kunci tulis SQLite
COMMIT_EVERY = 100


class LabelingError(Exception):
    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.message, self.status = message, status


# ---- Sesi -------------------------------------------------------------------------


@dataclass(frozen=True)
class SessionInfo:
    """Satu subjek di satu meja selama satu sesi shift (= satu baris `shift_assignments`)."""

    assignment_id: int
    shift_id: str
    seq: int
    station_id: int
    station: str
    subject_id: str
    starts_at: datetime
    ends_at: datetime | None

    @property
    def session_id(self) -> str:
        return f"{self.shift_id}-S{self.seq}"

    def prefix(self, source: str) -> str:
        return store.session_prefix(self.station, self.seq, self.subject_id, source)


def session_info(a: ShiftAssignment) -> SessionInfo:
    return SessionInfo(a.id, a.shift_id, a.seq, a.station_id, a.station.name, a.subject_id, a.starts_at, a.ends_at)


def active_session(db: Session, station: str) -> SessionInfo | None:
    row = db.scalars(
        select(ShiftAssignment)
        .join(Shift, Shift.shift_id == ShiftAssignment.shift_id)
        .join(Station, Station.id == ShiftAssignment.station_id)
        .where(
            Station.name == station,
            Shift.status.in_([s.value for s in RECORDING_STATUSES]),
            ShiftAssignment.starts_at.is_not(None),
            ShiftAssignment.ends_at.is_(None),
        )
        .order_by(ShiftAssignment.seq.desc())
    ).first()
    return session_info(row) if row else None


def seated_subject(db: Session, station: str) -> dict | None:
    """Subjek yang duduk di meja ini sekarang (overlay dashboard, 21/12).

    Sesi yang sedang berjalan; bila belum ada, sesi 1 shift yang merekam atau yang paling awal
    disiapkan. `at` = waktu acuan pencarian kalibrasi (awal sesi, atau None = sekarang).
    """
    info = active_session(db, station)
    if info is not None:
        subject = db.get(Subject, info.subject_id)
        return {"subject_id": info.subject_id, "subject_note": subject.note if subject else None,
                "station_id": info.station_id, "at": info.starts_at}
    recording = [s.value for s in RECORDING_STATUSES]
    row = db.scalars(
        select(ShiftAssignment)
        .join(Shift, Shift.shift_id == ShiftAssignment.shift_id)
        .join(Station, Station.id == ShiftAssignment.station_id)
        .where(Station.name == station, Shift.status.in_([*recording, "prepared"]))
        .order_by(Shift.status.not_in(recording), Shift.created_at, ShiftAssignment.seq)
    ).first()
    if row is None:
        return None
    return {"subject_id": row.subject_id, "subject_note": row.subject.note, "station_id": row.station_id, "at": None}


def session_by_assignment(db: Session, assignment_id: int) -> SessionInfo | None:
    row = db.get(ShiftAssignment, assignment_id)
    return session_info(row) if row and row.starts_at else None


def sessions_of_shift(db: Session, shift_id: str) -> list[SessionInfo]:
    rows = db.scalars(
        select(ShiftAssignment)
        .where(ShiftAssignment.shift_id == shift_id, ShiftAssignment.starts_at.is_not(None))
        .order_by(ShiftAssignment.seq, ShiftAssignment.station_id)
    )
    return [session_info(a) for a in rows]


# ---- Konfigurasi ------------------------------------------------------------------


def register_config(db: Session, cfg: LabelingConfig) -> str:
    if db.get(LabelingConfigRecord, cfg.version) is None:
        db.add(LabelingConfigRecord(config_version=cfg.version, config=cfg.to_dict()))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # proses meja lain mendaftarkan versi yang sama
    return cfg.version


def config_of(db: Session, version: str) -> LabelingConfig:
    record = db.get(LabelingConfigRecord, version)
    if record is None:
        raise LabelingError(f"Konfigurasi {version} tidak ditemukan", 404)
    return config_from_dict(record.config)


def pinned_config(db: Session, shift_id: str, current: LabelingConfig) -> LabelingConfig:
    """Versi pertama yang dipakai suatu shift dipertahankan walau file konfigurasi diubah."""
    pin = db.get(LabelingShiftConfig, shift_id)
    if pin is None:
        register_config(db, current)
        db.add(LabelingShiftConfig(shift_id=shift_id, config_version=current.version))
        try:
            db.commit()
            return current
        except IntegrityError:
            db.rollback()
            pin = db.get(LabelingShiftConfig, shift_id)
    return current if pin.config_version == current.version else config_of(db, pin.config_version)


# ---- Kalibrasi --------------------------------------------------------------------


def to_calibration(row: EyeCalibration) -> core.Calibration:
    return core.Calibration(
        calibration_id=row.calibration_id,
        ear_open_left=row.ear_open_left,
        ear_open_right=row.ear_open_right,
        ear_closed_left=row.ear_closed_left,
        ear_closed_right=row.ear_closed_right,
        yaw_ref=row.yaw_ref or 0.0,
        pitch_ref=row.pitch_ref or 0.0,
    )


def find_calibration(
    db: Session, subject_id: str, station_id: int, at: datetime, cfg: LabelingConfig
) -> EyeCalibration | None:
    """Kalibrasi VALID untuk sesi yang mulai pada `at`.

    Dipilih yang terbaru sebelum sesi; bila tidak ada, yang pertama sesudahnya (kalibrasi susulan).
    """
    max_age = timedelta(hours=cfg.calibration_max_age_h)
    query = select(EyeCalibration).where(
        EyeCalibration.subject_id == subject_id,
        EyeCalibration.status == "VALID",
        EyeCalibration.created_at >= at - max_age,
        EyeCalibration.created_at <= at + max_age,
    )
    if cfg.calibration_scope == "subject_station":
        query = query.where(EyeCalibration.station_id == station_id)
    rows = list(db.scalars(query.order_by(EyeCalibration.created_at, EyeCalibration.calibration_id)))
    # Meja yang sama diutamakan bila scope = subject
    rows = [r for r in rows if r.station_id == station_id] or rows
    before = [r for r in rows if r.created_at <= at]
    return before[-1] if before else (rows[0] if rows else None)


def create_calibration(db: Session, station: str, subject_id: str) -> EyeCalibration:
    station_row = db.scalars(select(Station).where(Station.name == station)).first()
    if station_row is None:
        raise LabelingError(f"Meja {station!r} tidak dikenal", 404)
    if db.get(Subject, subject_id) is None:
        raise LabelingError(f"Subjek {subject_id} tidak ditemukan", 404)
    row = EyeCalibration(calibration_id=new_random_id("CAL", 8), subject_id=subject_id, station_id=station_row.id)
    db.add(row)
    record_event(db, type="eye_calibration_created", source=EventSource.ADMIN, station_id=station_row.id,
                 payload={"calibration_id": row.calibration_id, "subject_id": subject_id})
    db.commit()
    return row


def _calibration(db: Session, calibration_id: str) -> EyeCalibration:
    row = db.get(EyeCalibration, calibration_id)
    if row is None:
        raise LabelingError(f"Kalibrasi {calibration_id} tidak ditemukan", 404)
    return row


def _request_active(row: EyeCalibration, now: datetime) -> bool:
    if row.requested_phase is None:
        return False
    if row.capture_ends_at is not None:
        return now < row.capture_ends_at + timedelta(seconds=CAPTURE_REQUEST_TTL_S)
    return now < row.requested_at + timedelta(seconds=CAPTURE_REQUEST_TTL_S)


def request_capture(db: Session, calibration_id: str, phase: str, now: datetime) -> EyeCalibration:
    if phase not in CALIBRATION_PHASES:
        raise LabelingError(f"Fase harus salah satu dari {CALIBRATION_PHASES}", 422)
    row = _calibration(db, calibration_id)
    if row.status == "VALID":
        raise LabelingError("Kalibrasi sudah VALID dan tidak diubah lagi. Buat kalibrasi baru.")
    others = db.scalars(select(EyeCalibration).where(
        EyeCalibration.station_id == row.station_id, EyeCalibration.requested_phase.is_not(None)
    ))
    if any(_request_active(other, now) for other in others):
        raise LabelingError("Masih ada perekaman kalibrasi yang berjalan di meja ini")
    row.requested_phase, row.requested_at = phase, now
    row.capture_starts_at = row.capture_ends_at = None
    row.reason = None
    db.commit()
    return row


def pending_capture(db: Session, station_id: int, now: datetime) -> EyeCalibration | None:
    """Permintaan rekam yang menunggu; permintaan basi dibatalkan agar tidak terekam tiba-tiba."""
    rows = db.scalars(
        select(EyeCalibration)
        .where(EyeCalibration.station_id == station_id, EyeCalibration.requested_phase.is_not(None))
        .order_by(EyeCalibration.requested_at)
    ).all()
    for row in rows:
        if _request_active(row, now):
            return row
        row.requested_phase = None
        row.reason = "Permintaan rekam kedaluwarsa: proses pelabelan tidak mengambilnya"
        db.commit()
    return None


def record_capture(db: Session, row: EyeCalibration, exclude_from: datetime, exclude_to: datetime) -> None:
    record_event(db, type=CAPTURE_EVENT, source=EventSource.SYSTEM, station_id=row.station_id,
                 payload={"calibration_id": row.calibration_id, "phase": row.requested_phase,
                          "exclude_from": exclude_from.isoformat(), "exclude_to": exclude_to.isoformat()})


def capture_exclusions(db: Session, station_id: int, since: datetime) -> list[tuple[datetime, datetime]]:
    """Rentang kalibrasi di meja ini, untuk dikecualikan saat memproses video."""
    events = db.scalars(select(SessionEvent).where(
        SessionEvent.station_id == station_id, SessionEvent.type == CAPTURE_EVENT,
        SessionEvent.server_ts >= since - timedelta(hours=1),
    ))
    return [
        (datetime.fromisoformat(e.payload["exclude_from"]), datetime.fromisoformat(e.payload["exclude_to"]))
        for e in events
    ]


def finish_capture(
    db: Session, calibration_id: str, phase: str, summary: core.PhaseSummary, cfg: LabelingConfig
) -> EyeCalibration:
    """Simpan hasil satu fase; bila kedua fase ada, tetapkan VALID/INVALID."""
    version = register_config(db, cfg)  # sebelum mengubah baris, karena bisa rollback
    row = _calibration(db, calibration_id)
    row.requested_phase = None
    if row.status == "VALID":
        db.commit()
        return row
    if summary.samples < cfg.calibration_min_samples:
        row.reason = (
            f"Fase {phase}: hanya {summary.samples} frame wajah yang sah "
            f"(minimal {cfg.calibration_min_samples}). Ulangi."
        )
        db.commit()
        return row
    prefix = "open" if phase == "open" else "closed"
    setattr(row, f"ear_{prefix}_left", summary.ear_left)
    setattr(row, f"ear_{prefix}_right", summary.ear_right)
    setattr(row, f"{prefix}_samples", summary.samples)
    if phase == "open":
        row.yaw_ref, row.pitch_ref = summary.yaw, summary.pitch
    row.reason, row.status = None, "PENDING"
    if row.ear_open_left is not None and row.ear_closed_left is not None:
        station = db.get(Station, row.station_id)
        subject = db.get(Subject, row.subject_id)
        problem = core.calibration_problem(
            (row.ear_open_left, row.ear_open_right), (row.ear_closed_left, row.ear_closed_right), cfg,
            camera=station.label if station else "",
            subject=f"{subject.note} ({row.subject_id})" if subject and subject.note else row.subject_id,
        )
        row.config_version = version
        if problem:
            row.status, row.reason = "INVALID", problem
        else:
            calibration = to_calibration(row)
            row.status = "VALID"
            row.closure_ratio = cfg.closure_ratio
            row.threshold_left = calibration.threshold("left", cfg.closure_ratio)
            row.threshold_right = calibration.threshold("right", cfg.closure_ratio)
        record_event(db, type="eye_calibration_finished", source=EventSource.SYSTEM, station_id=row.station_id,
                     payload={"calibration_id": calibration_id, "status": row.status, "reason": row.reason})
    db.commit()
    return row


def calibration_public(row: EyeCalibration | None) -> dict | None:
    if row is None:
        return None
    return {
        "calibration_id": row.calibration_id,
        "subject_id": row.subject_id,
        "status": row.status,
        "reason": row.reason,
        "requested_phase": row.requested_phase,
        "capture_starts_at": row.capture_starts_at.isoformat() if row.capture_starts_at else None,
        "capture_ends_at": row.capture_ends_at.isoformat() if row.capture_ends_at else None,
        "has_open": row.ear_open_left is not None,
        "has_closed": row.ear_closed_left is not None,
        "ear_open": [row.ear_open_left, row.ear_open_right],
        "ear_closed": [row.ear_closed_left, row.ear_closed_right],
        "threshold": [row.threshold_left, row.threshold_right],
        "created_at": row.created_at.isoformat(),
    }


# ---- Window PERCLOS ---------------------------------------------------------------


def window_bounds_us(index: int, cfg: LabelingConfig) -> tuple[int, int]:
    start = index * core.us(cfg.stride_s)
    return start, start + core.us(cfg.window_s)


def window_values(
    info: SessionInfo, source: str, index: int, cfg: LabelingConfig,
    times: Sequence[int], states: Sequence[tuple[str, str]], calibration_id: str | None,
) -> dict:
    """Isi satu baris window dari sampel sesi (`times` relatif terhadap awal sesi, urut naik)."""
    start_us, end_us = window_bounds_us(index, cfg)
    stats = core.window_stats(times, states, start_us, end_us, round(cfg.max_observation_gap_ms * 1000))
    result = core.eye_result(stats, end_us - start_us, calibration_id is not None, cfg)
    return {
        "window_id": f"{info.session_id}-{info.station}-{source}-W{index + 1:05d}",
        "shift_id": info.shift_id,
        "assignment_id": info.assignment_id,
        "station_id": info.station_id,
        "session_id": info.session_id,
        "participant_id": info.subject_id,
        "source": source,
        "window_index": index,
        "window_start": store.captured_at(info.starts_at, start_us),
        "window_end": store.captured_at(info.starts_at, end_us),
        "window_size_s": cfg.window_s,
        "stride_s": cfg.stride_s,
        "frames_processed": stats.frames_processed,
        "frames_valid": stats.frames_valid,
        "effective_fps": round(stats.frames_processed / cfg.window_s, 2),
        "closed_duration_s": stats.closed_us / 1e6,
        "open_duration_s": stats.open_us / 1e6,
        "unknown_duration_s": stats.unknown_us / 1e6,
        "unknown_detail": {k: round(v / 1e6, 3) for k, v in sorted(stats.unknown_detail_us.items())},
        "valid_coverage": result.coverage,
        "perclos": result.perclos,
        "perclos_threshold": cfg.perclos_threshold,
        "window_quality_status": result.quality_status,
        "eye_label": result.eye_label,
        "eye_label_status": result.eye_label_status,
        "calibration_id": calibration_id,
        "config_version": cfg.version,
        "label_version": LABEL_VERSION,
    }


def _existing_window(db: Session, values: dict) -> PerclosWindow | None:
    return db.scalars(select(PerclosWindow).where(
        PerclosWindow.assignment_id == values["assignment_id"],
        PerclosWindow.source == values["source"],
        PerclosWindow.config_version == values["config_version"],
        PerclosWindow.window_index == values["window_index"],
    )).first()


def save_window(
    db: Session, values: dict, cfg: LabelingConfig, *, overwrite: bool, replace_calibration: bool = False
) -> str:
    """created | updated | unchanged | kept. Tidak commit.

    Tanpa `overwrite` window yang sudah ada dibiarkan. Window yang dilabeli dengan kalibrasi lain
    hanya diganti bila `replace_calibration`.
    """
    row = _existing_window(db, values)
    if row is None:
        db.add(PerclosWindow(
            **values,
            fatigue_sp7_min=cfg.fatigue_sp7_min,
            nonfatigue_sp7_max=cfg.nonfatigue_sp7_max,
            refined_label=None,
            refined_label_status=(
                core.PENDING_SP7 if values["window_quality_status"] == core.WINDOW_OK
                else values["window_quality_status"]
            ),
        ))
        return "created"
    if not overwrite:
        return "kept"
    if row.calibration_id and row.calibration_id != values["calibration_id"] and not replace_calibration:
        return "kept"
    changed = {k: v for k, v in values.items() if getattr(row, k) != v}
    for key, value in changed.items():
        setattr(row, key, value)
    return "updated" if changed else "unchanged"


# ---- Fusi dengan SP-7 -------------------------------------------------------------


def _sp7_assessments(db: Session, assignment_id: int, cfg: LabelingConfig) -> list[tuple[str, datetime, int]]:
    column = getattr(Assessment, cfg.sp7_time_source)
    return [
        tuple(row) for row in db.execute(
            select(Assessment.assessment_id, column, Assessment.sp7_score).where(
                Assessment.assignment_id == assignment_id,
                Assessment.status == "SUBMITTED",
                Assessment.sp7_score.is_not(None),
                column.is_not(None),
            ).order_by(column)
        )
    ]


def refine_assignment(db: Session, assignment_id: int) -> int:
    """Hitung ulang kolom SP-7 dan label fusi. Idempoten; label mata tidak disentuh. Tidak commit."""
    rows = list(db.scalars(
        select(PerclosWindow).where(PerclosWindow.assignment_id == assignment_id)
        .order_by(PerclosWindow.window_index)
    ))
    groups: dict[tuple[str, str], list[PerclosWindow]] = {}
    for row in rows:
        groups.setdefault((row.source, row.config_version), []).append(row)
    changed = 0
    for (_, version), group in groups.items():
        cfg = config_of(db, version)
        valid = [(r.id, r.window_end) for r in group if r.window_quality_status == core.WINDOW_OK]
        matches = core.align_sp7(valid, _sp7_assessments(db, assignment_id, cfg), cfg.sp7_max_delta_s)
        for row in group:
            found = matches.get(row.id, [])
            primary = found[0] if found else None
            label, status = core.refine_label(
                row.perclos, row.window_quality_status, primary[2] if primary else None, cfg
            )
            # Dua SP-7 berbeda pada satu window: jangan pilih salah satu diam-diam
            if len({m[2] for m in found}) > 1 and status in (core.FATIGUE, core.NON_FATIGUE):
                label, status = -1, core.UNCERTAIN
            values = {
                "sp7_assessment_id": primary[0] if primary else None,
                "sp7_timestamp": primary[1] if primary else None,
                "sp7_score": primary[2] if primary else None,
                "sp7_alignment_delta_s": round(primary[3], 3) if primary else None,
                "sp7_matches": [
                    {"assessment_id": m[0], "at": m[1].isoformat(), "score": m[2], "delta_s": round(m[3], 3)}
                    for m in found
                ] if len(found) > 1 else None,
                "refined_label": label,
                "refined_label_status": status,
            }
            diff = {k: v for k, v in values.items() if getattr(row, k) != v}
            for key, value in diff.items():
                setattr(row, key, value)
            changed += bool(diff)
    return changed


def refine_shift(db: Session, shift_id: str) -> int:
    ids = db.scalars(select(PerclosWindow.assignment_id).where(PerclosWindow.shift_id == shift_id).distinct()).all()
    changed = sum(refine_assignment(db, assignment_id) for assignment_id in ids)
    db.commit()
    return changed


# ---- Hitung ulang dari data per frame ---------------------------------------------


def recompute_session(
    db: Session, settings: Settings, info: SessionInfo, source: str, cfg: LabelingConfig,
    *, replace_calibration: bool = False,
) -> dict:
    """Bangun ulang window satu sesi dari CSV per frame, tanpa menjalankan MediaPipe lagi."""
    observations = store.read_observations(store.observation_files(settings, info.shift_id, info.prefix(source)))
    summary = {"session_id": info.session_id, "station": info.station, "subject_id": info.subject_id,
               "source": source, "samples": len(observations), "created": 0, "updated": 0, "unchanged": 0, "kept": 0}
    if not observations:
        return summary
    register_config(db, cfg)
    row = find_calibration(db, info.subject_id, info.station_id, info.starts_at, cfg)
    calibration = to_calibration(row) if row else None
    times = [o.t_us for o in observations]
    states = [core.classify(o, calibration, cfg) for o in observations]
    end_us = core.us((info.ends_at - info.starts_at).total_seconds()) if info.ends_at else times[-1]
    index = 0
    while window_bounds_us(index, cfg)[1] <= end_us:
        values = window_values(info, source, index, cfg, times, states,
                               calibration.calibration_id if calibration else None)
        summary[save_window(db, values, cfg, overwrite=True, replace_calibration=replace_calibration)] += 1
        index += 1
        if index % COMMIT_EVERY == 0:
            db.commit()
    db.flush()
    refine_assignment(db, info.assignment_id)
    if summary["created"] or summary["updated"]:
        record_event(db, type="perclos_recomputed", source=EventSource.SYSTEM, shift_id=info.shift_id,
                     station_id=info.station_id, payload={**summary, "config_version": cfg.version,
                                                          "calibration_id": row.calibration_id if row else None})
    db.commit()
    return summary


# ---- Bacaan untuk dashboard dan ekspor ---------------------------------------------


def windows_of_shift(db: Session, shift_id: str) -> list[PerclosWindow]:
    return list(db.scalars(
        select(PerclosWindow).where(PerclosWindow.shift_id == shift_id).order_by(
            PerclosWindow.assignment_id, PerclosWindow.source, PerclosWindow.config_version,
            PerclosWindow.window_index,
        )
    ))


def window_public(row: PerclosWindow | None) -> dict | None:
    if row is None:
        return None
    iso = lambda v: v.isoformat() if v else None  # noqa: E731
    return {
        "window_id": row.window_id,
        "source": row.source,
        "window_start": iso(row.window_start),
        "window_end": iso(row.window_end),
        "perclos": row.perclos,
        "perclos_threshold": row.perclos_threshold,
        "valid_coverage": row.valid_coverage,
        "effective_fps": row.effective_fps,
        "window_quality_status": row.window_quality_status,
        "unknown_detail": row.unknown_detail,
        "eye_label": row.eye_label,
        "eye_label_status": row.eye_label_status,
        "sp7_score": row.sp7_score,
        "sp7_timestamp": iso(row.sp7_timestamp),
        "sp7_alignment_delta_s": row.sp7_alignment_delta_s,
        "refined_label": row.refined_label,
        "refined_label_status": row.refined_label_status,
        "calibration_id": row.calibration_id,
        "config_version": row.config_version,
    }


def calibration_targets(db: Session, shift: Shift, cfg: LabelingConfig, now: datetime | None = None) -> list[dict]:
    """Pasangan meja × subjek shift ini (operator bertukar meja) beserta kalibrasi terakhirnya.

    `seated_now` (21/12): subjek sedang duduk di meja itu menurut penugasan sesi yang berjalan
    (sesi 1 bila shift belum mulai). Pasangan lain baru bisa direkam setelah kedua operator bertukar
    tempat duduk; tanpa itu kamera meja merekam orang lain dan kalibrasi pasti ditolak.
    Urutan: posisi sekarang dulu, lalu posisi setelah tukar meja.
    """
    now = now or utc_now()
    stations = {a.station_id: a.station for a in shift.assignments}
    subjects = {a.subject_id: a.subject for a in shift.assignments}
    running = [a.seq for a in shift.assignments if a.starts_at is not None and a.ends_at is None]
    if running:
        seq_now = max(running)
    elif any(a.starts_at is not None for a in shift.assignments):
        seq_now = max(a.seq for a in shift.assignments if a.starts_at is not None)
    else:
        seq_now = min((a.seq for a in shift.assignments), default=1)
    seated = {(a.station_id, a.subject_id) for a in shift.assignments if a.seq == seq_now}
    out = []
    for station_id, station in sorted(stations.items(), key=lambda kv: kv[1].name):
        for subject_id, subject in sorted(subjects.items()):
            latest = db.scalars(
                select(EyeCalibration)
                .where(EyeCalibration.subject_id == subject_id, EyeCalibration.station_id == station_id)
                .order_by(EyeCalibration.created_at.desc(), EyeCalibration.calibration_id)
            ).first()
            usable = find_calibration(db, subject_id, station_id, now, cfg)
            out.append({
                "station": station.name,
                "station_label": station.label,
                "subject_id": subject_id,
                "subject_note": subject.note,
                "latest": calibration_public(latest),
                "usable_calibration_id": usable.calibration_id if usable else None,
                "seated_now": (station_id, subject_id) in seated,
            })
    out.sort(key=lambda t: not t["seated_now"])  # stabil: urutan meja/subjek dipertahankan
    return out
