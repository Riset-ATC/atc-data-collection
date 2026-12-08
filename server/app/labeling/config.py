"""Parameter pelabelan. Semua nilai bisa diganti lewat file JSON dan diberi versi.

Versi = hash dari seluruh parameter + versi algoritme. Setiap window menyimpan versinya,
sehingga hasil dengan parameter berbeda tidak saling menimpa.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

ALGORITHM_VERSION = "perclos-p80-ear-1"
SP7_TIME_SOURCES = ("submitted_at", "started_at")
CALIBRATION_SCOPES = ("subject_station", "subject")


@dataclass(frozen=True)
class LabelingConfig:
    # Window PERCLOS
    window_s: float = 60.0
    stride_s: float = 10.0
    # Quality gate (usulan engineering, perlu pilot study)
    min_valid_coverage: float = 0.90
    max_observation_gap_ms: float = 100.0
    # PERCLOS > ambang = kandidat fatigue (fraksi 0-1)
    perclos_threshold: float = 0.30
    # SP-7: >= fatigue_sp7_min mendukung fatigue, <= nonfatigue_sp7_max mendukung non-fatigue
    fatigue_sp7_min: int = 5
    nonfatigue_sp7_max: int = 3
    # Window dipasangkan dengan SP-7 bila berakhir paling lama sekian detik sebelum SP-7
    sp7_max_delta_s: float = 10.0
    sp7_time_source: str = "submitted_at"
    # Kalibrasi: CLOSED bila closure_ratio >= nilai ini (proxy P80)
    closure_ratio: float = 0.80
    calibration_lead_s: float = 3.0
    calibration_open_s: float = 10.0
    calibration_closed_s: float = 5.0
    calibration_min_samples: int = 60
    calibration_min_ear_range: float = 0.08
    calibration_max_age_h: float = 24.0
    # subject_station: kalibrasi harus dari meja (sudut kamera) yang sama
    calibration_scope: str = "subject_station"
    # Pose kepala relatif terhadap pose saat kalibrasi; di luar batas = UNKNOWN
    max_yaw_deg: float = 30.0
    max_pitch_deg: float = 25.0
    min_eye_width_px: float = 12.0
    # MediaPipe Face Landmarker
    min_face_detection_confidence: float = 0.5
    min_face_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    # 0 = resolusi asli; selain itu frame inferensi diperkecil (rekaman tidak berubah)
    inference_max_width: int = 0

    def __post_init__(self) -> None:
        problems = []
        if not 0 < self.stride_s <= self.window_s:
            problems.append("stride_s harus > 0 dan <= window_s")
        if not 0 < self.min_valid_coverage <= 1:
            problems.append("min_valid_coverage harus di (0, 1]")
        if self.max_observation_gap_ms <= 0:
            problems.append("max_observation_gap_ms harus > 0")
        if not 0 < self.perclos_threshold < 1:
            problems.append("perclos_threshold harus di (0, 1)")
        if not 1 <= self.nonfatigue_sp7_max < self.fatigue_sp7_min <= 7:
            problems.append("harus 1 <= nonfatigue_sp7_max < fatigue_sp7_min <= 7")
        if self.sp7_max_delta_s < 0:
            problems.append("sp7_max_delta_s tidak boleh negatif")
        if self.sp7_time_source not in SP7_TIME_SOURCES:
            problems.append(f"sp7_time_source harus salah satu dari {SP7_TIME_SOURCES}")
        if self.calibration_scope not in CALIBRATION_SCOPES:
            problems.append(f"calibration_scope harus salah satu dari {CALIBRATION_SCOPES}")
        if not 0 < self.closure_ratio <= 1:
            problems.append("closure_ratio harus di (0, 1]")
        if self.calibration_min_samples < 1 or self.calibration_min_ear_range <= 0:
            problems.append("calibration_min_samples dan calibration_min_ear_range harus positif")
        if problems:
            raise ValueError("Konfigurasi pelabelan tidak sah: " + "; ".join(problems))

    @property
    def version(self) -> str:
        body = json.dumps({"algorithm": ALGORITHM_VERSION, **asdict(self)}, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()[:12]

    def to_dict(self) -> dict:
        return asdict(self)


def config_from_dict(values: dict) -> LabelingConfig:
    """Kunci yang tidak dikenal ditolak agar salah ketik tidak diam-diam diabaikan."""
    known = {f.name: f.type for f in fields(LabelingConfig)}
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise ValueError(f"Parameter pelabelan tidak dikenal: {', '.join(unknown)}")
    cast = {"float": float, "int": int, "str": str}
    out = {}
    for key, value in values.items():
        kind = cast[known[key]]
        if kind is str and not isinstance(value, str):
            raise ValueError(f"{key} harus berupa teks")
        if kind is not str and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError(f"{key} harus berupa angka")
        if kind is int and value != int(value):
            raise ValueError(f"{key} harus bilangan bulat")
        out[key] = kind(value)
    return LabelingConfig(**out)


def load_config(path: Path | None) -> LabelingConfig:
    """Baca file JSON; tanpa file dipakai nilai bawaan."""
    if path is None or not path.is_file():
        return LabelingConfig()
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict):
        raise ValueError(f"{path}: isi harus objek JSON")
    return config_from_dict(values)
