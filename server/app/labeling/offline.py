"""Pelabelan susulan dari file rekaman, ekspor data pelabelan, dan benchmark.

Waktu frame = `file_start_at` segmen + PTS, sama dengan definisi di docs/arsitektur_data_collection.md.
File video hanya dibaca.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.labeling import core, service, store
from app.labeling.config import LabelingConfig
from app.labeling.service import SessionInfo
from app.models import Camera, RecordingSegment, Shift, ShiftStatus
from app.models_labeling import EyeCalibration, PerclosWindow

SOURCE = "offline"


def face_segments(db: Session, info: SessionInfo) -> list[RecordingSegment]:
    """Segmen kamera wajah meja ini yang beririsan dengan sesi, urut waktu."""
    rows = db.scalars(select(RecordingSegment).where(
        RecordingSegment.shift_id == info.shift_id,
        RecordingSegment.station_id == info.station_id,
        RecordingSegment.camera == Camera.WAJAH.value,
        RecordingSegment.file_start_at.is_not(None),
    ).order_by(RecordingSegment.file_start_at))
    out = []
    for seg in rows:
        if info.ends_at is not None and seg.file_start_at >= info.ends_at:
            continue
        if seg.duration_s is not None and seg.file_start_at.timestamp() + seg.duration_s <= info.starts_at.timestamp():
            continue
        out.append(seg)
    return out


def process_session(
    db: Session, settings: Settings, info: SessionInfo, cfg: LabelingConfig,
    extractor_factory: Callable[[LabelingConfig], object], *, replace_calibration: bool = False,
) -> dict:
    """Jalankan MediaPipe pada video satu sesi, tulis CSV `offline`, lalu hitung window.

    `problems` di hasil berisi file yang tidak terbaca; bagian itu menjadi celah (UNKNOWN).
    """
    from app.labeling.sources import iter_file, to_rgb

    if info.ends_at is None:
        raise service.LabelingError(f"Sesi {info.session_id} {info.station} belum selesai")
    segments = face_segments(db, info)
    row = service.find_calibration(db, info.subject_id, info.station_id, info.starts_at, cfg)
    calibration = service.to_calibration(row) if row else None
    start, end = info.starts_at.timestamp(), info.ends_at.timestamp()
    target = store.shift_dir(settings, info.shift_id) / f"{info.prefix(SOURCE)}.csv"
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    writer = store.ObservationWriter(tmp)
    extractor = extractor_factory(cfg)
    previous = float("-inf")
    problems: list[str] = [] if segments else ["tidak ada segmen video wajah untuk sesi ini"]
    excluded = [(a.timestamp(), b.timestamp())
                for a, b in service.capture_exclusions(db, info.station_id, info.starts_at)]
    try:
        for seg in segments:
            path = settings.resolved_recordings_dir / seg.file_path
            if not path.is_file():
                problems.append(f"{seg.file_path} tidak ada di disk")
                continue
            base = seg.file_start_at.timestamp()
            try:
                for offset, frame in iter_file(path):
                    wall = base + offset
                    if wall >= end:
                        break
                    if wall < start or wall <= previous:
                        continue
                    previous = wall
                    obs = extractor.measure(to_rgb(frame, cfg.inference_max_width), wall)
                    obs = core.Observation(
                        t_us=core.us(wall - start), ear_left=obs.ear_left, ear_right=obs.ear_right, yaw=obs.yaw,
                        pitch=obs.pitch, eye_width_px=obs.eye_width_px,
                        reason="calibration" if any(a <= wall < b for a, b in excluded) else obs.reason,
                    )
                    state, reason = core.classify(obs, calibration, cfg)
                    writer.write(
                        obs, session_id=info.session_id, participant_id=info.subject_id,
                        captured_at=store.captured_at(info.starts_at, obs.t_us), eye_state=state,
                        tracking_valid=not core.tracking_reason(obs, calibration, cfg), quality_reason=reason,
                        calibration_id=row.calibration_id if row else None,
                    )
            except Exception as exc:  # noqa: BLE001 - file rusak sebagian: sisanya menjadi celah
                problems.append(f"{seg.file_path}: berhenti dibaca ({type(exc).__name__}: {exc})")
    finally:
        writer.close()
        extractor.close()
    if writer.rows == 0:
        tmp.unlink(missing_ok=True)
        return {"session_id": info.session_id, "station": info.station, "subject_id": info.subject_id,
                "source": SOURCE, "samples": 0, "created": 0, "updated": 0, "unchanged": 0, "kept": 0,
                "problems": problems}
    os.replace(tmp, target)
    summary = service.recompute_session(
        db, settings, info, SOURCE, cfg, replace_calibration=replace_calibration
    )
    return {**summary, "problems": problems}


# ---- Ekspor data pelabelan --------------------------------------------------------

WINDOW_EXPORT_FIELDS = [c.key for c in PerclosWindow.__table__.columns if c.key != "id"]


def _cell(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _write_table(path: Path, headers: list[str], rows: list) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows([[_cell(getattr(row, h)) for h in headers] for row in rows])


def export_shift(db: Session, settings: Settings, shift_id: str, out: Path | None = None) -> Path:
    """windows.csv, calibrations.csv, config-*.json, dan CSV per frame ke satu folder."""
    shift = db.get(Shift, shift_id)
    if shift is None:
        raise service.LabelingError(f"Shift {shift_id} tidak ditemukan", 404)
    if out is None:
        if shift.status != ShiftStatus.FINALIZED.value:
            raise service.LabelingError("Shift belum finalized; tentukan folder tujuan dengan --out")
        out = settings.resolved_recordings_dir / (shift.recording_dir or shift_id) / "Label"
    out.mkdir(parents=True, exist_ok=True)
    windows = service.windows_of_shift(db, shift_id)
    _write_table(out / "windows.csv", WINDOW_EXPORT_FIELDS, windows)
    ids = {w.calibration_id for w in windows if w.calibration_id}
    calibrations = list(db.scalars(select(EyeCalibration).where(EyeCalibration.calibration_id.in_(ids))))
    _write_table(out / "calibrations.csv", [c.key for c in EyeCalibration.__table__.columns], calibrations)
    for version in sorted({w.config_version for w in windows}):
        (out / f"config-{version}.json").write_text(
            json.dumps(service.config_of(db, version).to_dict(), indent=2), encoding="utf-8"
        )
    folder = store.shift_dir(settings, shift_id)
    if folder.is_dir():
        (out / "frames").mkdir(exist_ok=True)
        for path in sorted(folder.glob("*.csv")):
            shutil.copy2(path, out / "frames" / path.name)
    return out


# ---- Benchmark ----------------------------------------------------------------


def benchmark(video: Path, settings: Settings, cfg: LabelingConfig, seconds: float) -> dict:
    """Decode + inferensi secepat mungkin pada satu file; hasil berlaku untuk mesin ini saja."""
    from app.labeling.landmarker import FaceEyeExtractor
    from app.labeling.sources import iter_file, to_rgb

    extractor = FaceEyeExtractor(settings.face_model_path, cfg)
    latencies: list[float] = []
    faces = 0
    video_s = 0.0
    size = None
    began, cpu_began = time.perf_counter(), time.process_time()
    try:
        for offset, frame in iter_file(video):
            if offset >= seconds:
                break
            t0 = time.perf_counter()
            obs = extractor.measure(to_rgb(frame, cfg.inference_max_width), offset)
            latencies.append(time.perf_counter() - t0)
            faces += obs.reason != "no_face"
            video_s, size = offset, f"{frame.width}x{frame.height}"
    finally:
        extractor.close()
    wall, cpu = time.perf_counter() - began, time.process_time() - cpu_began
    if not latencies:
        raise service.LabelingError(f"{video}: tidak ada frame")
    latencies.sort()
    return {
        "video": str(video),
        "frame_size": size,
        "frames": len(latencies),
        "video_seconds": round(video_s, 1),
        "frames_with_face": faces,
        "processing_fps": round(len(latencies) / wall, 1),
        "inference_ms_mean": round(1000 * sum(latencies) / len(latencies), 2),
        "inference_ms_p95": round(1000 * latencies[int(0.95 * (len(latencies) - 1))], 2),
        # CPU yang terpakai bila frame datang pada laju asli video, dalam persen satu core
        "cpu_percent_at_realtime": round(100 * cpu / video_s, 1) if video_s else None,
    }
