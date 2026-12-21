"""Integrasi nyata: MediaPipe Face Landmarker + PyAV + database, dari file video sampai label.

Dilewati bila requirements-labeling.txt atau model belum terpasang. Tes wajah juga memerlukan
`ATC_TEST_FACE_IMAGE` = foto wajah tampak depan dengan mata terbuka (tidak disimpan di repo).
Mata "tertutup" dibuat sintetis, jadi tes ini memeriksa rangkaian, bukan akurasi.
"""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

pytest.importorskip("mediapipe")
av = pytest.importorskip("av")

import cv2  # noqa: E402  (terpasang bersama mediapipe)
import numpy as np  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.config import REPO_ROOT, get_settings  # noqa: E402
from app.labeling import core, offline, service  # noqa: E402
from app.labeling.config import LabelingConfig  # noqa: E402
from app.labeling.core import LEFT_EYE, RIGHT_EYE  # noqa: E402
from app.models import Camera, RecordingSegment, SegmentStatus  # noqa: E402
from app.models_labeling import PerclosWindow  # noqa: E402
from test_labeling_service import db_session, info_of  # noqa: E402
from test_questionnaire import SEC, T0, begin, end_session, shift  # noqa: E402,F401

MODEL = Path(os.environ.get("ATC_FACE_LANDMARKER_MODEL") or REPO_ROOT / "bin" / "models" / "face_landmarker.task")
FACE = os.environ.get("ATC_TEST_FACE_IMAGE")
pytestmark = pytest.mark.skipif(not MODEL.is_file(), reason="model Face Landmarker belum diunduh")
needs_face = pytest.mark.skipif(not FACE, reason="set ATC_TEST_FACE_IMAGE ke foto wajah")
FPS = 30
# Window pendek agar video tes cukup 12 detik
CFG = LabelingConfig(window_s=6, stride_s=2, calibration_min_samples=5)


def extractor(cfg: LabelingConfig = CFG):  # noqa: ANN201
    from app.labeling.landmarker import FaceEyeExtractor

    return FaceEyeExtractor(MODEL, cfg)


def write_video(path: Path, frames: list[np.ndarray]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), "w") as container:
        stream = container.add_stream("libx264", rate=FPS)
        stream.height, stream.width = frames[0].shape[:2]
        stream.pix_fmt = "yuv420p"
        for image in frames:
            for packet in stream.encode(av.VideoFrame.from_ndarray(image, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


def face_images() -> tuple[np.ndarray, np.ndarray]:
    """(mata terbuka, mata tertutup sintetis) berukuran genap."""
    import mediapipe as mp

    image = cv2.cvtColor(cv2.imread(FACE), cv2.COLOR_BGR2RGB)
    image = np.ascontiguousarray(image[: image.shape[0] // 2 * 2, : image.shape[1] // 2 * 2])
    height, width = image.shape[:2]
    options = mp.tasks.vision.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=str(MODEL)))
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as landmarker:
        face = landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=image)).face_landmarks[0]
    closed = image.copy()
    for indices in (RIGHT_EYE, LEFT_EYE):
        points = np.array([(face[i].x * width, face[i].y * height) for i in indices], np.int32)
        mask = np.zeros((height, width), np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(points), 255)
        closed = cv2.inpaint(closed, cv2.dilate(mask, np.ones((7, 7), np.uint8)), 5, cv2.INPAINT_TELEA)
        middle = (points[0] + points[3]) // 2 + np.array([0, 3])
        cv2.polylines(closed, [np.array([points[0], middle, points[3]])], False, (70, 45, 40), 2, cv2.LINE_AA)
    return image, closed


def record_segment(shift_id: str, seconds: float, frames: list[np.ndarray]) -> None:
    """Video + baris segmen seperti yang dibuat hook MediaMTX, untuk meja1."""
    info = info_of(shift_id, "meja1")
    rel = f"{shift_id}/meja1_x.mp4"
    write_video(get_settings().resolved_recordings_dir / rel, frames)
    with db_session() as db:
        db.add(RecordingSegment(shift_id=shift_id, station_id=info.station_id, camera=Camera.WAJAH.value,
                                file_path=rel, status=SegmentStatus.COMPLETE.value, file_start_at=T0,
                                duration_s=seconds))
        db.commit()


def test_missing_video_is_reported_not_silent(shift):  # noqa: F811
    sid = shift["shift_id"]
    begin(sid, T0)
    end_session(sid, 1, T0 + 8 * SEC)
    with db_session() as db:
        summary = offline.process_session(db, get_settings(), info_of(sid, "meja1"), CFG, extractor)
    assert summary["samples"] == 0 and "tidak ada segmen" in summary["problems"][0]


def test_blank_frame_is_no_face():
    landmarker = extractor()
    result = landmarker.measure(np.zeros((720, 1280, 3), np.uint8), 1.0)
    assert result.reason == "no_face" and result.ear_left is None
    assert landmarker.last_points is None, "overlay tidak menggambar wajah yang tidak ada"
    landmarker.close()


def test_video_without_face_is_insufficient_never_closed(shift):  # noqa: F811
    sid = shift["shift_id"]
    begin(sid, T0)
    record_segment(sid, 8, [np.zeros((240, 320, 3), np.uint8)] * (8 * FPS))
    end_session(sid, 1, T0 + 8 * SEC)
    with db_session() as db:
        summary = offline.process_session(db, get_settings(), info_of(sid, "meja1"), CFG, extractor)
        assert summary["problems"] == [] and summary["samples"] == 8 * FPS, summary
        rows = list(db.scalars(select(PerclosWindow).order_by(PerclosWindow.window_index)))
    assert len(rows) == 2 and {r.source for r in rows} == {"offline"}
    assert all(r.closed_duration_s == 0 and r.perclos is None and r.eye_label is None for r in rows)


@needs_face
def test_recorded_face_video_to_perclos_label(shift):  # noqa: F811
    sid = shift["shift_id"]
    opened, closed = face_images()
    landmarker = extractor()
    open_obs = [landmarker.measure(opened, i / FPS) for i in range(10)]
    points = landmarker.last_points  # overlay dashboard (21/12)
    assert points is not None and len(points["face_oval"]) == 36 and len(points["left_eye"]) == 16
    assert all(0 <= v <= 1 for xy in (*points["face_oval"], points["nose"]) for v in xy)
    closed_obs = [landmarker.measure(closed, (30 + i) / FPS) for i in range(30)]
    landmarker.close()
    assert not open_obs[-1].reason and not closed_obs[-1].reason
    assert closed_obs[-1].ear_mean < open_obs[-1].ear_mean - CFG.calibration_min_ear_range

    begin(sid, T0)
    with db_session() as db:
        cal = service.create_calibration(db, "meja1", shift["A"]).calibration_id
        service.finish_capture(db, cal, "open", core.summarize_phase(open_obs, CFG), CFG)
        row = service.finish_capture(db, cal, "closed", core.summarize_phase(closed_obs[-10:], CFG), CFG)
        assert row.status == "VALID", row.reason
        row.created_at = T0 - timedelta(minutes=5)
        db.commit()
    # 0-3 s tertutup (50% dari window pertama), sisanya terbuka
    record_segment(sid, 12, [closed] * (3 * FPS) + [opened] * (9 * FPS))
    end_session(sid, 1, T0 + 12 * SEC)
    # Toleransi coverage diperlonggar: pelacakan butuh beberapa frame saat gambar berubah mendadak
    cfg = replace(CFG, min_valid_coverage=0.8)
    with db_session() as db:
        offline.process_session(db, get_settings(), info_of(sid, "meja1"), cfg, extractor)
        rows = list(db.scalars(select(PerclosWindow).order_by(PerclosWindow.window_index)))
    assert [r.window_quality_status for r in rows] == ["OK"] * 4
    assert rows[0].perclos == pytest.approx(0.5, abs=0.05) and rows[0].eye_label == 1
    assert rows[-1].perclos == pytest.approx(0.0, abs=0.02) and rows[-1].eye_label == 0
