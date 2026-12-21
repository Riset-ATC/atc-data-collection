"""Alur pelabelan dengan database: kalibrasi, window per sesi, fusi SP-7, hitung ulang, ekspor, API.

Kamera dan MediaMTX tidak dipakai; sampel EAR dibuat langsung. MediaPipe diuji terpisah.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.labeling import core, offline, service, store
from app.labeling.config import LabelingConfig
from app.labeling.core import Observation, PhaseSummary
from app.labeling.session import SessionRecorder
from app.labeling.worker import StationWorker, refine_recent
from app.models import Shift, ShiftStatus
from app.models_labeling import EyeCalibration, PerclosWindow
from app.services import questionnaire as q
from app.services import reporting
from test_questionnaire import (  # noqa: F401  (fixture dipakai lewat nama)
    SEC,
    T0,
    assignment_id,
    begin,
    call,
    change_session,
    current,
    end_session,
    kss_off,
    shift,
    tick,
)
from test_reporting import read_xlsx

CFG = LabelingConfig()
OPEN_EAR, CLOSED_EAR = 0.30, 0.05
FPS = 15  # jarak 67 ms, masih di bawah max_observation_gap_ms


@pytest.fixture(autouse=True)
def sp7_only(kss_off):  # noqa: F811
    yield


def db_session() -> Session:
    return Session(get_engine(), expire_on_commit=False)


def sample(ear: float | None) -> Observation:
    if ear is None:
        return Observation(t_us=0, reason="no_face")
    return Observation(t_us=0, ear_left=ear, ear_right=ear, yaw=0.0, pitch=0.0, eye_width_px=40.0)


def calibrate(subject: str, station: str, at: datetime = T0 - 600 * SEC, cfg: LabelingConfig = CFG) -> str:
    with db_session() as db:
        row = service.create_calibration(db, station, subject)
        service.finish_capture(db, row.calibration_id, "open", PhaseSummary(100, OPEN_EAR, OPEN_EAR, 0, 0), cfg)
        done = service.finish_capture(
            db, row.calibration_id, "closed", PhaseSummary(60, CLOSED_EAR, CLOSED_EAR, 0, 0), cfg
        )
        assert done.status == "VALID", done.reason
        done.created_at = at
        db.commit()
        return row.calibration_id


def info_of(shift_id: str, station: str, seq: int = 1) -> service.SessionInfo:
    with db_session() as db:
        return service.session_by_assignment(db, assignment_id(shift_id, station, seq))


def feed(recorder: SessionRecorder, from_s: float, to_s: float, ear_at, emit: bool = True) -> None:
    """Sampel `ear_at(t)` pada [from_s, to_s), lalu keluarkan window yang sudah selesai."""
    start = recorder.start
    for i in range(round(from_s * FPS), round(to_s * FPS)):
        recorder.add(start + i / FPS, sample(ear_at(i / FPS)))
        if emit and i % FPS == 0:
            with db_session() as db:
                recorder.emit_due(db, start + i / FPS)
    if emit:
        with db_session() as db:
            recorder.emit_due(db, start + to_s)


def recorder_for(shift_id: str, station: str, cfg: LabelingConfig = CFG, now_s: float = 0) -> SessionRecorder:
    info = info_of(shift_id, station)
    recorder = SessionRecorder(get_settings(), info, cfg, info.starts_at.timestamp() + now_s)
    with db_session() as db:
        recorder.refresh(db)
    return recorder


def windows(shift_id: str, station: str = "meja1", source: str = "live", version: str = CFG.version) -> list:
    aid = assignment_id(shift_id, station)
    with db_session() as db:
        return list(db.scalars(select(PerclosWindow).where(
            PerclosWindow.assignment_id == aid, PerclosWindow.source == source,
            PerclosWindow.config_version == version,
        ).order_by(PerclosWindow.window_index)))


def submit_sp7(aid: int, at: datetime, score: int) -> str:
    """Isi form SP-7 yang sedang aktif lewat service tablet yang sama dengan produksi."""
    tick(at)
    a = current(aid)
    call(q.start_assessment, aid, a.assessment_id, {}, at - 5 * SEC)
    call(q.submit_assessment, aid, a.assessment_id, {"sp7_score": score}, f"k-{a.assessment_id}", at)
    return a.assessment_id


def drowsy(t: float) -> float:
    """40% mata tertutup, berupa penutupan 4 detik tiap 10 detik."""
    return CLOSED_EAR if t % 10 < 4 else OPEN_EAR


# ---- Kalibrasi ----------------------------------------------------------------


def test_calibration_needs_enough_range_and_samples(shift):
    with db_session() as db:
        cal = service.create_calibration(db, "meja1", shift["A"]).calibration_id
        row = service.finish_capture(db, cal, "open", PhaseSummary(10, 0.3, 0.3, 0, 0), CFG)
        assert row.ear_open_left is None and "hanya 10 frame" in row.reason
        service.finish_capture(db, cal, "open", PhaseSummary(100, 0.21, 0.21, 0, 0), CFG)
        row = service.finish_capture(db, cal, "closed", PhaseSummary(60, 0.18, 0.18, 0, 0), CFG)
        assert row.status == "INVALID" and "mata kiri" in row.reason
        assert "Kamera Meja 1 tidak melihat mata terpejam" in row.reason and shift["A"] in row.reason
        row = service.finish_capture(db, cal, "closed", PhaseSummary(60, 0.05, 0.05, 0, 0), CFG)
        assert row.status == "VALID" and row.threshold_left == pytest.approx(0.21 - 0.8 * 0.16)
        again = service.finish_capture(db, cal, "open", PhaseSummary(100, 0.9, 0.9, 0, 0), CFG)
        assert again.ear_open_left == 0.21, "kalibrasi VALID tidak diubah"
        with pytest.raises(service.LabelingError, match="VALID"):
            service.request_capture(db, cal, "open", T0)


def test_only_one_capture_per_station_and_stale_request_expires(shift):
    with db_session() as db:
        first = service.create_calibration(db, "meja1", shift["A"])
        second = service.create_calibration(db, "meja1", shift["B"])
        service.request_capture(db, first.calibration_id, "open", T0)
        with pytest.raises(service.LabelingError, match="masih|Masih"):
            service.request_capture(db, second.calibration_id, "open", T0 + 5 * SEC)
        assert service.pending_capture(db, first.station_id, T0 + 61 * SEC) is None
        assert "kedaluwarsa" in db.get(EyeCalibration, first.calibration_id).reason
        service.request_capture(db, second.calibration_id, "open", T0 + 62 * SEC)


def test_calibration_is_per_subject_and_station(shift):
    begin(shift["shift_id"], T0)
    info = info_of(shift["shift_id"], "meja1")
    calibrate(shift["A"], "meja2")
    with db_session() as db:
        assert service.find_calibration(db, shift["A"], info.station_id, T0, CFG) is None
        loose = replace(CFG, calibration_scope="subject")
        assert service.find_calibration(db, shift["A"], info.station_id, T0, loose) is not None
    same = calibrate(shift["A"], "meja1")
    with db_session() as db:
        assert service.find_calibration(db, shift["A"], info.station_id, T0, CFG).calibration_id == same
        assert service.find_calibration(
            db, shift["A"], info.station_id, T0 + timedelta(hours=23), CFG
        ).calibration_id == same
        assert service.find_calibration(db, shift["A"], info.station_id, T0 + timedelta(days=2), CFG) is None


# ---- Window per sesi ------------------------------------------------------------


def test_warmup_then_a_window_every_10_seconds(shift):
    begin(shift["shift_id"], T0)
    cal = calibrate(shift["A"], "meja1")
    recorder = recorder_for(shift["shift_id"], "meja1")
    feed(recorder, 0, 59, drowsy)
    assert windows(shift["shift_id"]) == []
    assert recorder.progress(recorder.start + 59)["warmup"] is True
    feed(recorder, 59, 84, drowsy)
    rows = windows(shift["shift_id"])
    assert [r.window_index for r in rows] == [0, 1, 2]
    assert [(r.window_start - T0).total_seconds() for r in rows] == [0, 10, 20]
    assert [(r.window_end - T0).total_seconds() for r in rows] == [60, 70, 80]
    first = rows[0]
    assert first.perclos == pytest.approx(0.40, abs=0.01) and first.eye_label == 1
    assert first.refined_label is None and first.refined_label_status == core.PENDING_SP7
    assert (first.participant_id, first.session_id) == (shift["A"], f"{shift['shift_id']}-S1")
    assert first.calibration_id == cal and first.config_version == CFG.version
    assert first.effective_fps == pytest.approx(FPS, abs=0.1)
    recorder.close()


def test_frame_csv_has_the_required_columns_and_raw_values(shift):
    begin(shift["shift_id"], T0)
    cal = calibrate(shift["A"], "meja1")
    recorder = recorder_for(shift["shift_id"], "meja1")
    feed(recorder, 0, 5, lambda t: None if t < 1 else drowsy(t))
    recorder.close()
    path = recorder.writer.path
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert set(store.CSV_COLUMNS) <= set(rows[0])
    assert len(rows) == 5 * FPS
    assert (rows[0]["eye_state"], rows[0]["quality_reason"], rows[0]["tracking_valid"]) == ("UNKNOWN", "no_face", "0")
    assert rows[FPS]["eye_state"] == "CLOSED" and rows[FPS]["calibration_id"] == cal
    assert rows[FPS]["participant_id"] == shift["A"] and float(rows[FPS]["elapsed_ms"]) == 1000.0
    assert rows[FPS]["capture_timestamp"].startswith("2026-11-21T01:00:01")


def test_no_window_crosses_the_end_of_a_session(shift):
    begin(shift["shift_id"], T0)
    calibrate(shift["A"], "meja1")
    recorder = recorder_for(shift["shift_id"], "meja1")
    feed(recorder, 0, 75, drowsy, emit=False)
    end_session(shift["shift_id"], 1, T0 + 73 * SEC)
    with db_session() as db:
        recorder.refresh(db)
        recorder.emit_due(db, recorder.start + 300)
    assert [r.window_index for r in windows(shift["shift_id"])] == [0, 1]
    recorder.close()
    saved = store.read_observations([recorder.writer.path])
    assert max(o.t_us for o in saved) < core.us(73), "frame setelah sesi selesai tidak tercatat"


def test_restart_mid_session_does_not_invent_old_windows(shift):
    begin(shift["shift_id"], T0)
    calibrate(shift["A"], "meja1")
    recorder = recorder_for(shift["shift_id"], "meja1", now_s=95)
    feed(recorder, 95, 125, drowsy)
    rows = windows(shift["shift_id"])
    assert [r.window_index for r in rows] == [4, 5, 6]
    assert {r.window_quality_status for r in rows} == {core.INSUFFICIENT_DATA}
    assert all(r.perclos is None and r.eye_label is None for r in rows)
    recorder.close()


def test_recompute_after_late_calibration_is_idempotent(shift):
    begin(shift["shift_id"], T0)
    recorder = recorder_for(shift["shift_id"], "meja1")
    feed(recorder, 0, 84, drowsy)
    recorder.close()
    rows = windows(shift["shift_id"])
    assert {r.eye_label_status for r in rows} == {core.CALIBRATION_REQUIRED}
    assert all(r.eye_label is None and r.refined_label is None for r in rows)

    cal = calibrate(shift["A"], "meja1", at=T0 + 3600 * SEC)  # kalibrasi susulan
    raw = recorder.writer.path.read_bytes()
    info = info_of(shift["shift_id"], "meja1")
    with db_session() as db:
        first = service.recompute_session(db, get_settings(), info, "live", CFG)
    assert (first["updated"], first["created"]) == (3, 0)
    labelled = windows(shift["shift_id"])
    assert {r.calibration_id for r in labelled} == {cal} and [r.eye_label for r in labelled] == [1, 1, 1]
    stamps = [r.updated_at for r in labelled]
    with db_session() as db:
        second = service.recompute_session(db, get_settings(), info, "live", CFG)
        assert service.refine_shift(db, shift["shift_id"]) == 0
    assert second["unchanged"] == 3 and second["updated"] == second["created"] == 0
    assert [r.updated_at for r in windows(shift["shift_id"])] == stamps
    assert recorder.writer.path.read_bytes() == raw, "data per frame tidak diubah"

    newer = calibrate(shift["A"], "meja1", at=T0 - 60 * SEC)
    with db_session() as db:
        assert service.recompute_session(db, get_settings(), info, "live", CFG)["kept"] == 3
        assert service.recompute_session(db, get_settings(), info, "live", CFG, replace_calibration=True)["updated"] == 3
    assert {r.calibration_id for r in windows(shift["shift_id"])} == {newer}


# ---- Fusi dengan SP-7 ---------------------------------------------------------


def test_sp7_from_tablet_refines_only_the_aligned_window(shift):
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1")
    calibrate(shift["B"], "meja2")
    a, b = assignment_id(sid, "meja1"), assignment_id(sid, "meja2")
    submit_sp7(a, T0 + 20 * SEC, 6)  # baseline sebelum ada window: tidak ada pasangan
    rec_a, rec_b = recorder_for(sid, "meja1"), recorder_for(sid, "meja2")
    feed(rec_a, 0, 134, drowsy)
    feed(rec_b, 0, 134, lambda t: OPEN_EAR)
    assert {w.refined_label_status for w in windows(sid)} == {core.PENDING_SP7}

    assessment = submit_sp7(b, T0 + 125 * SEC, 6)  # SP-7 meja2 tidak boleh memengaruhi meja1
    with db_session() as db:
        assert service.refine_shift(db, sid) == 1
    assert {w.refined_label_status for w in windows(sid, "meja1")} == {core.PENDING_SP7}
    rows = windows(sid, "meja2")
    hit = [w for w in rows if w.sp7_score is not None]
    assert len(hit) == 1 and (hit[0].window_end - T0).total_seconds() == 120
    assert (hit[0].refined_label, hit[0].refined_label_status) == (-1, core.UNCERTAIN)
    assert (hit[0].sp7_assessment_id, hit[0].sp7_alignment_delta_s) == (assessment, 5.0)
    assert hit[0].eye_label == 0, "label sementara tetap tersimpan"
    with db_session() as db:
        assert service.refine_shift(db, sid) == 0
    assert len(windows(sid, "meja2")) == len(rows)


def periodic_sp7(shift: dict, score: int, at_s: float) -> None:
    """Baseline lalu SP-7 berkala pada `at_s` (mode uji tidak diperlukan: jadwal 15 menit)."""
    aid = assignment_id(shift["shift_id"], "meja1")
    submit_sp7(aid, T0 + 5 * SEC, 1)
    submit_sp7(aid, T0 + at_s * SEC, score)


@pytest.mark.parametrize(("minimum", "expected"), [(5, (1, core.FATIGUE)), (6, (-1, core.UNCERTAIN))])
def test_fatigue_threshold_5_versus_6(shift, minimum, expected):
    cfg = replace(CFG, fatigue_sp7_min=minimum)
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1", cfg=cfg)
    recorder = recorder_for(sid, "meja1", cfg=cfg)
    # Hanya detik-detik sekitar SP-7 berkala (t = 905 s) yang disimulasikan
    recorder.next_index = 80
    feed(recorder, 790, 915, drowsy)
    periodic_sp7(shift, 5, 905)
    with db_session() as db:
        service.refine_shift(db, sid)
    hit = [w for w in windows(sid, version=cfg.version) if w.sp7_score == 5]
    assert [(w.refined_label, w.refined_label_status) for w in hit] == [expected]
    assert hit[0].fatigue_sp7_min == minimum
    recorder.close()


def test_other_config_version_adds_rows_without_overwriting(shift):
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1")
    recorder = recorder_for(sid, "meja1")
    feed(recorder, 0, 74, drowsy)
    recorder.close()
    strict = replace(CFG, perclos_threshold=0.5)
    with db_session() as db:
        service.recompute_session(db, get_settings(), info_of(sid, "meja1"), "live", strict)
    assert [w.eye_label for w in windows(sid)] == [1, 1]
    assert [w.eye_label for w in windows(sid, version=strict.version)] == [0, 0]


def test_config_is_pinned_for_a_running_shift(shift):
    sid = shift["shift_id"]
    with db_session() as db:
        assert service.pinned_config(db, sid, CFG) == CFG
        changed = replace(CFG, perclos_threshold=0.2)
        assert service.pinned_config(db, sid, changed).version == CFG.version


# ---- Proses langsung dengan kamera tiruan ---------------------------------------


class FakeClock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeReader:
    connected = True
    dropped = non_monotonic = depth = reconnects = 0
    error = None

    def __init__(self) -> None:
        self.frames: list = []
        self.running = False

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False

    def get(self, timeout: float):  # noqa: ANN201
        return self.frames.pop(0) if self.frames else None


class FakeExtractor:
    last_points = None

    def measure(self, frame, captured):  # noqa: ANN001, ANN201
        if frame == "boom":
            raise RuntimeError("MediaPipe gagal")
        self.last_points = None if frame is None else {"face_oval": [[0.4, 0.3], [0.6, 0.3], [0.5, 0.7]],
                                                       "left_eye": [[0.55, 0.42]], "right_eye": [[0.45, 0.42]],
                                                       "nose": [0.5, 0.5]}
        return sample(frame)

    def close(self) -> None:
        pass


def make_worker(clock: FakeClock, station: str = "meja1", cfg: LabelingConfig = CFG) -> tuple[StationWorker, list]:
    readers: list[FakeReader] = []

    def reader() -> FakeReader:
        readers.append(FakeReader())
        return readers[-1]

    return StationWorker(get_settings(), station, cfg, reader, lambda c: FakeExtractor(), clock=clock), readers


def drive(worker: StationWorker, clock: FakeClock, seconds: float, frame_at) -> None:
    """Jalankan worker dengan jam tiruan: satu frame per langkah, kendali tiap detik."""
    start = clock.now
    for i in range(round(seconds * FPS)):
        clock.now = start + i / FPS
        if clock.now - worker._polled >= 1:
            worker._polled = clock.now
            worker.poll(clock.now)
        if worker.reader is not None:
            worker.process(clock.now, frame_at(clock.now))
    clock.now = start + seconds


def test_worker_idles_until_recording_and_separates_sessions(shift):
    sid = shift["shift_id"]
    clock = FakeClock(T0.timestamp() - 10)
    worker, readers = make_worker(clock)
    drive(worker, clock, 5, lambda t: OPEN_EAR)
    assert readers == [] and worker.status(clock.now)["state"] == "idle", "tidak membaca stream tanpa sesi"

    calibrate(shift["A"], "meja1")
    calibrate(shift["B"], "meja1")
    clock.now = T0.timestamp()
    begin(sid, T0)
    drive(worker, clock, 80, lambda t: CLOSED_EAR if t % 10 < 4 else OPEN_EAR)
    change_session(sid, T0 + 80 * SEC)  # operator B pindah ke meja1
    drive(worker, clock, 70, lambda t: OPEN_EAR)
    worker.close()

    first = windows(sid)
    assert [w.participant_id for w in first] == [shift["A"]] * 3
    assert max(w.window_end for w in first) <= T0 + 80 * SEC
    with db_session() as db:
        second = list(db.scalars(select(PerclosWindow).where(
            PerclosWindow.participant_id == shift["B"]).order_by(PerclosWindow.window_index)))
    assert second and min(w.window_start for w in second) == T0 + 80 * SEC
    assert second[0].session_id == f"{sid}-S2" and second[0].perclos == 0 and second[0].eye_label == 0


def test_inference_errors_become_gaps_and_worker_keeps_running(shift):
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1")
    clock = FakeClock(T0.timestamp())
    worker, _ = make_worker(clock)
    frames = iter(range(10_000))
    drive(worker, clock, 66, lambda t: "boom" if next(frames) % 50 == 0 else OPEN_EAR)
    status = worker.status(clock.now)
    assert status["metrics"]["errors"] > 0 and "MediaPipe gagal" in status["last_error"]
    row = windows(sid)[0]
    assert row.window_quality_status == core.WINDOW_OK and row.closed_duration_s == 0
    assert row.unknown_detail["gap"] > 1, "frame yang gagal tercatat sebagai celah"
    worker.close()


def test_calibration_during_a_session_does_not_count_as_eye_closure(shift):
    cfg = replace(CFG, calibration_min_samples=20)
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1", cfg=cfg)
    clock = FakeClock(T0.timestamp())
    worker, _ = make_worker(clock, cfg=cfg)
    drive(worker, clock, 20, lambda t: OPEN_EAR)
    with db_session() as db:
        cal = service.create_calibration(db, "meja1", shift["A"]).calibration_id
        service.request_capture(db, cal, "closed", datetime.fromtimestamp(clock.now, T0.tzinfo))
    drive(worker, clock, 10, lambda t: CLOSED_EAR)  # memejam sukarela selama kalibrasi
    drive(worker, clock, 36, lambda t: OPEN_EAR)
    worker.close()
    row = windows(sid, version=cfg.version)[0]
    assert row.closed_duration_s < 2, "hanya sisa pejaman di luar rentang kalibrasi"
    assert row.unknown_detail["calibration"] > 7
    with db_session() as db:
        spans = service.capture_exclusions(db, info_of(sid, "meja1").station_id, T0)
    assert len(spans) == 1


def test_last_window_waits_for_frames_still_in_flight(shift):
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1")
    clock = FakeClock(T0.timestamp())
    worker, _ = make_worker(clock)
    drive(worker, clock, 70, lambda t: OPEN_EAR)
    end_session(sid, 1, T0 + 70 * SEC)
    worker.poll(clock.now)
    assert len(worker.closing) == 1 and len(windows(sid)) == 1
    worker.poll(clock.now + 4)
    assert worker.closing == [] and len(windows(sid)) == 2
    worker.close()


def test_worker_records_calibration_on_request(shift):
    cfg = replace(CFG, calibration_min_samples=20)
    clock = FakeClock(T0.timestamp())
    worker, readers = make_worker(clock, cfg=cfg)
    with db_session() as db:
        cal = service.create_calibration(db, "meja1", shift["A"]).calibration_id
    for phase, ear, seconds in (("open", OPEN_EAR, 15), ("closed", CLOSED_EAR, 10)):
        with db_session() as db:
            service.request_capture(db, cal, phase, datetime.fromtimestamp(clock.now, T0.tzinfo))
        drive(worker, clock, seconds, lambda t, e=ear: e)
    with db_session() as db:
        row = db.get(EyeCalibration, cal)
        assert row.status == "VALID", row.reason
        assert (row.ear_open_left, row.ear_closed_right) == (OPEN_EAR, CLOSED_EAR)
        assert row.requested_phase is None
    assert worker.reader is None and not readers[-1].running, "stream dilepas setelah kalibrasi"
    assert (get_settings().labeling_dir / "calibrations" / f"{cal}_open.csv").is_file()


def test_refine_recent_picks_up_late_sp7(shift):
    sid = shift["shift_id"]
    begin(sid, T0)
    calibrate(shift["A"], "meja1")
    recorder = recorder_for(sid, "meja1")
    feed(recorder, 0, 74, drowsy)
    recorder.close()
    submit_sp7(assignment_id(sid, "meja1"), T0 + 70 * SEC, 6)
    with db_session() as db:
        refine_recent(db)
    assert [w.refined_label_status for w in windows(sid)] == [core.PENDING_SP7, core.FATIGUE]


# ---- Ekspor dan API -------------------------------------------------------------


def test_export_adds_sheets_and_files_only_when_labels_exist(shift, tmp_path):
    sid = shift["shift_id"]
    begin(sid, T0)
    with db_session() as db:
        content, _ = reporting.export_xlsx(db, get_settings(), sid)
    assert "Label_Mata" not in read_xlsx(content)
    cal = calibrate(shift["A"], "meja1")
    recorder = recorder_for(sid, "meja1")
    feed(recorder, 0, 74, drowsy)
    recorder.close()
    with db_session() as db:
        content, _ = reporting.export_xlsx(db, get_settings(), sid)
        with pytest.raises(service.LabelingError, match="--out"):
            offline.export_shift(db, get_settings(), sid)
        out = offline.export_shift(db, get_settings(), sid, tmp_path / "Label")
    book = read_xlsx(content)
    assert list(book)[-2:] == ["Label_Mata", "Kalibrasi_Mata"]
    assert len(book["Label_Mata"]) == 3 and book["Kalibrasi_Mata"][1][0] == cal
    with (out / "windows.csv").open(encoding="utf-8") as f:
        assert [r["calibration_id"] for r in csv.DictReader(f)] == [cal, cal]
    assert json.loads((out / f"config-{CFG.version}.json").read_text())["perclos_threshold"] == 0.30
    assert [p.name for p in (out / "frames").iterdir()] == [recorder.writer.path.name]


def test_overview_and_calibration_api(admin_client, shift):
    over = admin_client.get("/api/admin/labeling/overview").json()
    assert [s["station"] for s in over["stations"]] == ["meja1", "meja2"]
    assert all(s["worker"] is None and s["session"] is None for s in over["stations"])
    assert [c["shift_id"] for c in over["calibration_shifts"]] == [shift["shift_id"]]
    assert len(over["calibration_shifts"][0]["targets"]) == 4, "2 meja x 2 subjek karena operator bertukar meja"
    assert over["config"]["config_version"] == CFG.version

    created = admin_client.post("/api/admin/labeling/calibrations", json={"station": "meja1", "subject_id": shift["A"]})
    assert created.status_code == 201
    cal = created.json()["calibration_id"]
    r = admin_client.post(f"/api/admin/labeling/calibrations/{cal}/capture", json={"phase": "open"})
    assert r.status_code == 200 and r.json()["requested_phase"] == "open"
    assert admin_client.post(f"/api/admin/labeling/calibrations/{cal}/capture", json={"phase": "x"}).status_code == 422
    assert admin_client.post("/api/admin/labeling/calibrations", json={"station": "meja9", "subject_id": shift["A"]}
                             ).status_code == 404
    assert admin_client.post(f"/api/admin/shifts/{shift['shift_id']}/labeling/refine").json() == {"changed": 0}

    store.write_status(get_settings(), "meja1", {"station": "meja1", "updated_at": T0.isoformat()})
    assert admin_client.get("/api/admin/labeling/overview").json()["stations"][0]["worker"] is None, "status basi"


def test_labeling_api_requires_admin(client):
    assert client.get("/api/admin/labeling/overview").status_code == 401
    assert client.post("/api/admin/labeling/calibrations", json={}).status_code == 401


def test_api_never_imports_mediapipe():
    """Rekaman, kuesioner, dan dashboard tidak boleh bergantung pada pustaka inferensi."""
    code = "import sys, app.main; print([m for m in ('mediapipe', 'av', 'numpy', 'cv2', 'dlib') if m in sys.modules])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         cwd=Path(__file__).resolve().parents[1])
    assert out.stdout.strip() == "[]"


def test_stopped_shift_without_session_has_nothing_to_label(shift):
    with db_session() as db:
        db.get(Shift, shift["shift_id"]).status = ShiftStatus.CANCELLED.value
        db.commit()
        assert service.sessions_of_shift(db, shift["shift_id"]) == []
        assert service.active_session(db, "meja1") is None


def test_calibration_targets_mark_who_is_seated_now(shift):
    """21/12: baris posisi sesi berikutnya direkam sebelum operator bertukar meja → kamera merekam
    orang lain dan kalibrasi pasti ditolak. Target kini ditandai `seated_now` dan diurutkan."""
    sid = shift["shift_id"]

    def targets():
        with db_session() as db:
            rows = service.calibration_targets(db, db.get(Shift, sid), CFG, T0)
        return [(t["station"], t["subject_id"], t["seated_now"]) for t in rows]

    a, b = shift["A"], shift["B"]
    # Belum mulai: posisi sesi 1 (A@meja1, B@meja2) = sekarang, ditampilkan lebih dulu
    assert targets() == [
        ("meja1", a, True), ("meja2", b, True), ("meja1", b, False), ("meja2", a, False),
    ]
    begin(sid, T0)
    change_session(sid, T0 + 80 * SEC)  # bertukar meja: sesi 2 = B@meja1, A@meja2
    assert targets() == [
        ("meja1", b, True), ("meja2", a, True), ("meja1", a, False), ("meja2", b, False),
    ]


# ---- Overlay wajah di dashboard (21/12) -------------------------------------------------


def test_live_overlay_streams_only_while_watched_and_uses_seated_calibration(shift):
    """Overlay ditonton sebelum shift: stream dibuka, cuplikan memakai kalibrasi orang yang duduk."""
    settings = get_settings()
    calibrate(shift["A"], "meja1")  # A duduk di meja1 pada sesi 1 (shift belum mulai)
    clock = FakeClock(T0.timestamp() - 100)
    worker, readers = make_worker(clock)
    drive(worker, clock, 2, lambda t: OPEN_EAR)
    assert readers == [] and store.read_live(settings, "meja1") is None, "tanpa penonton: tidak membaca stream"

    store.request_live(settings, "meja1", clock.now)
    drive(worker, clock, 2, lambda t: OPEN_EAR)
    assert readers and readers[-1].running, "overlay ditonton: stream dibuka walau shift belum mulai"
    snap = store.read_live(settings, "meja1")
    assert snap["subject_id"] == shift["A"] and snap["state"] == core.OPEN and snap["reason"] == ""
    assert snap["calibration"]["threshold_left"] == pytest.approx(OPEN_EAR - 0.8 * (OPEN_EAR - CLOSED_EAR), abs=1e-4)
    assert snap["points"]["nose"] == [0.5, 0.5] and snap["window"] is None
    assert snap["limits"] == {"max_yaw_deg": CFG.max_yaw_deg, "max_pitch_deg": CFG.max_pitch_deg}

    drive(worker, clock, 1, lambda t: CLOSED_EAR)
    assert store.read_live(settings, "meja1")["state"] == core.CLOSED
    drive(worker, clock, 1, lambda t: None)  # wajah hilang
    snap = store.read_live(settings, "meja1")
    assert snap["state"] == core.UNKNOWN and snap["reason"] == "no_face" and snap["points"] is None

    clock.now += store.LIVE_WANT_S + 1  # penonton pergi
    worker.poll(clock.now)
    assert worker.reader is None, "tidak ditonton lagi dan tidak ada shift: stream ditutup"
    worker.close()


def test_live_overlay_without_calibration_still_shows_landmarks(shift):
    settings = get_settings()
    clock = FakeClock(T0.timestamp() - 100)
    worker, _ = make_worker(clock, station="meja2")
    store.request_live(settings, "meja2", clock.now)
    drive(worker, clock, 2, lambda t: OPEN_EAR)
    snap = store.read_live(settings, "meja2")
    assert snap["subject_id"] == shift["B"] and snap["calibration"] is None
    assert snap["state"] == core.UNKNOWN and snap["reason"] == "no_calibration"
    assert snap["ear_left"] == OPEN_EAR and snap["points"] is not None
    worker.close()


def test_live_overlay_api(admin_client):
    settings = get_settings()
    r = admin_client.get("/api/admin/labeling/live/meja1")
    assert r.status_code == 200 and r.json()["snapshot"] is None and r.json()["worker_running"] is False
    assert store.live_wanted(settings, "meja1", __import__("time").time()), "permintaan menandai overlay ditonton"
    fresh = {"station": "meja1", "updated_at": datetime.now().astimezone().isoformat(), "state": "OPEN"}
    store.write_live(settings, "meja1", fresh)
    body = admin_client.get("/api/admin/labeling/live/meja1").json()
    assert body["snapshot"]["state"] == "OPEN" and body["age_s"] < 3
    store.write_live(settings, "meja1", {**fresh, "updated_at": T0.isoformat()})
    assert admin_client.get("/api/admin/labeling/live/meja1").json()["snapshot"] is None, "cuplikan basi"
    assert admin_client.get("/api/admin/labeling/live/meja9").status_code == 404
    from fastapi.testclient import TestClient

    assert TestClient(admin_client.app).get("/api/admin/labeling/live/meja1").status_code == 401, "tanpa login"
