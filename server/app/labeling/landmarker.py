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

    def measure(self, rgb: np.ndarray, captured: float) -> Observation:
        """`rgb` = HxWx3 uint8; `captured` = waktu capture (detik). Hasil dengan `t_us` = 0."""
        # MediaPipe mewajibkan timestamp milidetik yang selalu naik
        self._last_ms = max(self._last_ms + 1, int(captured * 1000))
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        result = self._landmarker.detect_for_video(image, self._last_ms)
        if not result.face_landmarks:
            return Observation(t_us=0, reason="no_face")
        face = result.face_landmarks[0]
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
