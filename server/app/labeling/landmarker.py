"""MediaPipe Face Landmarker (Tasks API, CPU) -> EAR per mata, pose kepala, dan kualitas pelacakan.

Frame tidak disimpan dan tidak dikirim ke mana pun. Pustaka MediaPipe sendiri mengirim metrik
pemakaian ke Google; di server produksi akses jaringan proses ini diblokir
(deploy/systemd/atc-labeler.service).
"""

from __future__ import annotations

import math
from pathlib import Path

import mediapipe as mp
import numpy as np

from app.labeling.config import LabelingConfig
from app.labeling.core import LEFT_EYE, RIGHT_EYE, Observation, eye_aspect_ratio

# Kontur MediaPipe Face Mesh untuk overlay dashboard (21/12); tidak dipakai perhitungan.
# "left"/"right" = sisi tubuh subjek, sama dengan LEFT_EYE/RIGHT_EYE.
OVERLAY_CONTOURS = {
    "face_oval": (10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
                  152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109),
    "left_eye": (263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466),
    "right_eye": (33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246),
}
NOSE_TIP = 1


class FaceEyeExtractor:
    """Mode VIDEO: sinkron, satu wajah. Pemanggil yang membuang frame bila tertinggal."""

    def __init__(self, model_path: Path, cfg: LabelingConfig) -> None:
        if not model_path.is_file():
            raise FileNotFoundError(
                f"Model {model_path} tidak ada. Jalankan: python tools/fetch_face_landmarker.py"
            )
        self.cfg = cfg
        options = mp.tasks.vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(
                model_asset_path=str(model_path), delegate=mp.tasks.BaseOptions.Delegate.CPU
            ),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=cfg.min_face_detection_confidence,
            min_face_presence_confidence=cfg.min_face_presence_confidence,
            min_tracking_confidence=cfg.min_tracking_confidence,
            output_facial_transformation_matrixes=True,
        )
        self._landmarker = mp.tasks.vision.FaceLandmarker.create_from_options(options)
        self._last_ms = -1
        # Titik kontur frame terakhir (koordinat 0..1) untuk overlay; None bila wajah tidak ditemukan
        self.last_points: dict | None = None

    def measure(self, rgb: np.ndarray, captured: float) -> Observation:
        """`rgb` = HxWx3 uint8; `captured` = waktu capture (detik). Hasil dengan `t_us` = 0."""
        # MediaPipe mewajibkan timestamp milidetik yang selalu naik
        self._last_ms = max(self._last_ms + 1, int(captured * 1000))
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        result = self._landmarker.detect_for_video(image, self._last_ms)
        self.last_points = None
        if not result.face_landmarks:
            return Observation(t_us=0, reason="no_face")
        face = result.face_landmarks[0]
        self.last_points = overlay_points(face)
        height, width = rgb.shape[:2]
        eyes = {}
        for side, indices in (("right", RIGHT_EYE), ("left", LEFT_EYE)):
            if any(not (0 <= face[i].x <= 1 and 0 <= face[i].y <= 1) for i in indices):
                return Observation(t_us=0, reason="eye_out_of_frame")
            # Koordinat pixel agar rasio aspek tidak mengubah EAR
            eyes[side] = [(face[i].x * width, face[i].y * height) for i in indices]
        left, right = eye_aspect_ratio(eyes["left"]), eye_aspect_ratio(eyes["right"])
        if left is None or right is None:
            return Observation(t_us=0, reason="invalid_landmark")
        yaw = pitch = None
        if result.facial_transformation_matrixes:
            m = result.facial_transformation_matrixes[0]
            yaw = math.degrees(math.atan2(float(m[0][2]), float(m[2][2])))
            pitch = math.degrees(math.asin(max(-1.0, min(1.0, -float(m[1][2])))))
        eye_width = min(math.dist(points[0], points[3]) for points in eyes.values())
        # Dibulatkan sama dengan CSV, agar hitung ulang dari file memberi hasil identik
        return Observation(
            t_us=0,
            ear_left=round(left, 6),
            ear_right=round(right, 6),
            yaw=None if yaw is None else round(yaw, 2),
            pitch=None if pitch is None else round(pitch, 2),
            eye_width_px=round(eye_width, 1),
        )

    def close(self) -> None:
        self._landmarker.close()


def overlay_points(face) -> dict:  # noqa: ANN001 - daftar landmark MediaPipe (objek dengan .x, .y)
    """Kontur wajah, kedua mata, dan ujung hidung dalam koordinat 0..1 (dibulatkan 4 desimal)."""
    out = {
        name: [[round(face[i].x, 4), round(face[i].y, 4)] for i in indices]
        for name, indices in OVERLAY_CONTOURS.items()
    }
    out["nose"] = [round(face[NOSE_TIP].x, 4), round(face[NOSE_TIP].y, 4)]
    return out
