"""Logika pelabelan tanpa I/O: EAR, status mata, window PERCLOS, aturan SP-7, dan kalibrasi.

Waktu dalam mikrodetik (bilangan bulat) relatif terhadap awal sesi, memakai waktu capture.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from app.labeling.config import LabelingConfig

# Indeks MediaPipe Face Mesh, urut P1..P6 rumus EAR. "right"/"left" = sisi tubuh subjek.
RIGHT_EYE = (33, 160, 158, 133, 153, 144)
LEFT_EYE = (362, 385, 387, 263, 373, 380)

OPEN, CLOSED, UNKNOWN = "OPEN", "CLOSED", "UNKNOWN"

# Status window
WINDOW_OK = "OK"
INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
CALIBRATION_REQUIRED = "CALIBRATION_REQUIRED"
# Label mata sementara
FATIGUE_CANDIDATE = "FATIGUE_CANDIDATE"
NON_FATIGUE_CANDIDATE = "NON_FATIGUE_CANDIDATE"
# Label hasil fusi
FATIGUE = "FATIGUE"
NON_FATIGUE = "NON_FATIGUE"
UNCERTAIN = "UNCERTAIN"
PENDING_SP7 = "PENDING_SP7"
INVALID_SP7 = "INVALID_SP7"


def us(seconds: float) -> int:
    return round(seconds * 1_000_000)


def eye_aspect_ratio(points: Sequence[tuple[float, float]]) -> float | None:
    """EAR dari 6 titik pixel P1..P6. None bila titik tidak sah atau mata terlalu sempit."""
    p1, p2, p3, p4, p5, p6 = points
    if not all(math.isfinite(v) for p in points for v in p):
        return None
    horizontal = math.dist(p1, p4)
    if horizontal < 1e-6:
        return None
    return (math.dist(p2, p6) + math.dist(p3, p5)) / (2 * horizontal)


@dataclass(frozen=True, slots=True)
class Observation:
    """Hasil ukur satu frame. `reason` terisi bila pelacakan gagal."""

    t_us: int
    ear_left: float | None = None
    ear_right: float | None = None
    yaw: float | None = None
    pitch: float | None = None
    eye_width_px: float | None = None  # mata yang lebih sempit
    reason: str = ""

    @property
    def ear_mean(self) -> float | None:
        if self.ear_left is None or self.ear_right is None:
            return None
        return (self.ear_left + self.ear_right) / 2


@dataclass(frozen=True)
class Calibration:
    """Baseline EAR per mata dan pose kepala satu subjek."""

    calibration_id: str
    ear_open_left: float
    ear_open_right: float
    ear_closed_left: float
    ear_closed_right: float
    yaw_ref: float = 0.0
    pitch_ref: float = 0.0

    def threshold(self, side: str, ratio: float) -> float:
        """EAR <= nilai ini berarti kelopak tertutup >= `ratio` dari rentang terbuka-tertutup."""
        opened, closed = getattr(self, f"ear_open_{side}"), getattr(self, f"ear_closed_{side}")
        return opened - ratio * (opened - closed)


def tracking_reason(obs: Observation, calibration: Calibration | None, cfg: LabelingConfig) -> str:
    """Alasan frame tidak boleh dipakai, atau string kosong."""
    if obs.reason:
        return obs.reason
    if obs.ear_left is None or obs.ear_right is None:
        return "invalid_landmark"
    if obs.eye_width_px is not None and obs.eye_width_px < cfg.min_eye_width_px:
        return "face_too_small"
    yaw_ref = calibration.yaw_ref if calibration else 0.0
    pitch_ref = calibration.pitch_ref if calibration else 0.0
    if obs.yaw is not None and abs(obs.yaw - yaw_ref) > cfg.max_yaw_deg:
        return "head_pose"
    if obs.pitch is not None and abs(obs.pitch - pitch_ref) > cfg.max_pitch_deg:
        return "head_pose"
    return ""


def classify(obs: Observation, calibration: Calibration | None, cfg: LabelingConfig) -> tuple[str, str]:
    """(status mata, alasan). Wajah hilang atau pose ekstrem tidak pernah dianggap CLOSED."""
    reason = tracking_reason(obs, calibration, cfg)
    if reason:
        return UNKNOWN, reason
    if calibration is None:
        return UNKNOWN, "no_calibration"
    # 1e-9: EAR tepat di ambang (closure_ratio = batas) dihitung CLOSED walau ada galat pembulatan
    left = obs.ear_left <= calibration.threshold("left", cfg.closure_ratio) + 1e-9
    right = obs.ear_right <= calibration.threshold("right", cfg.closure_ratio) + 1e-9
    if left and right:
        return CLOSED, ""
    if not left and not right:
        return OPEN, ""
    return UNKNOWN, "eyes_disagree"


@dataclass(frozen=True)
class WindowStats:
    closed_us: int
    open_us: int
    unknown_us: int
    frames_processed: int
    frames_valid: int
    unknown_detail_us: dict[str, int]

    @property
    def observed_us(self) -> int:
        return self.closed_us + self.open_us


def window_stats(
    times: Sequence[int], states: Sequence[tuple[str, str]], start_us: int, end_us: int, max_gap_us: int
) -> WindowStats:
    """Durasi OPEN/CLOSED/UNKNOWN pada [start_us, end_us).

    Selang antar dua sampel mengikuti sampel pertama hanya bila keduanya OPEN/CLOSED dan jaraknya
    <= max_gap_us. Selain itu selang tersebut UNKNOWN. `times` harus urut naik.
    """
    totals = {OPEN: 0, CLOSED: 0}
    detail: dict[str, int] = {}
    first = max(0, bisect_left(times, start_us) - 1)
    last = bisect_left(times, end_us)
    for i in range(first, min(last, len(times) - 1)):
        begin, finish = max(times[i], start_us), min(times[i + 1], end_us)
        if finish <= begin:
            continue
        state, reason = states[i]
        next_state, next_reason = states[i + 1]
        if times[i + 1] - times[i] > max_gap_us:
            continue  # dihitung sebagai "gap" di bawah
        if state != UNKNOWN and next_state != UNKNOWN:
            totals[state] += finish - begin
        else:
            key = reason or next_reason or "unknown"
            detail[key] = detail.get(key, 0) + finish - begin
    unknown = (end_us - start_us) - totals[OPEN] - totals[CLOSED]
    gap = unknown - sum(detail.values())
    if gap > 0:
        detail["gap"] = gap
    inside = range(bisect_left(times, start_us), last)
    return WindowStats(
        closed_us=totals[CLOSED],
        open_us=totals[OPEN],
        unknown_us=unknown,
        frames_processed=len(inside),
        frames_valid=sum(1 for i in inside if states[i][0] != UNKNOWN),
        unknown_detail_us=detail,
    )


@dataclass(frozen=True)
class EyeResult:
    quality_status: str
    perclos: float | None
    coverage: float
    eye_label: int | None
    eye_label_status: str


def eye_result(stats: WindowStats, window_us: int, calibrated: bool, cfg: LabelingConfig) -> EyeResult:
    """PERCLOS dan label sementara. Data yang tidak cukup tidak pernah menjadi label 0."""
    coverage = stats.observed_us / window_us
    if not calibrated:
        return EyeResult(CALIBRATION_REQUIRED, None, coverage, None, CALIBRATION_REQUIRED)
    # Toleransi 1 µs agar coverage tepat di ambang tidak gagal karena pembulatan
    if stats.observed_us == 0 or stats.observed_us + 1 < cfg.min_valid_coverage * window_us:
        return EyeResult(INSUFFICIENT_DATA, None, coverage, None, INSUFFICIENT_DATA)
    perclos = stats.closed_us / stats.observed_us
    fatigue = perclos > cfg.perclos_threshold
    return EyeResult(WINDOW_OK, perclos, coverage, int(fatigue), FATIGUE_CANDIDATE if fatigue else NON_FATIGUE_CANDIDATE)


def refine_label(
    perclos: float | None, quality_status: str, sp7: object, cfg: LabelingConfig
) -> tuple[int | None, str]:
    """Aturan AND PERCLOS + SP-7. Ketidaksepakatan = UNCERTAIN (-1), data belum ada = None."""
    if quality_status != WINDOW_OK or perclos is None:
        return None, quality_status if quality_status != WINDOW_OK else INSUFFICIENT_DATA
    if sp7 is None:
        return None, PENDING_SP7
    if not isinstance(sp7, int) or isinstance(sp7, bool) or not 1 <= sp7 <= 7:
        return None, INVALID_SP7
    if perclos > cfg.perclos_threshold and sp7 >= cfg.fatigue_sp7_min:
        return 1, FATIGUE
    if perclos <= cfg.perclos_threshold and sp7 <= cfg.nonfatigue_sp7_max:
        return 0, NON_FATIGUE
    return -1, UNCERTAIN


def align_sp7(
    windows: Sequence[tuple[object, datetime]],
    assessments: Sequence[tuple[str, datetime, int]],
    max_delta_s: float,
) -> dict[object, list[tuple[str, datetime, int, float]]]:
    """Pasangkan tiap SP-7 dengan satu window valid terdekat yang berakhir pada/sebelum SP-7.

    `windows` = (kunci, akhir window) yang valid dari satu sesi. Hasil: kunci -> daftar
    (assessment_id, waktu, skor, selisih detik) urut dari selisih terkecil.
    """
    out: dict[object, list[tuple[str, datetime, int, float]]] = {}
    for assessment_id, at, score in assessments:
        candidates = [
            (delta, key) for key, end in windows if 0 <= (delta := (at - end).total_seconds()) <= max_delta_s
        ]
        if not candidates:
            continue
        delta, key = min(candidates, key=lambda c: c[0])
        out.setdefault(key, []).append((assessment_id, at, score, delta))
    for matches in out.values():
        matches.sort(key=lambda m: (m[3], m[0]))
    return out


@dataclass(frozen=True)
class PhaseSummary:
    samples: int
    ear_left: float | None
    ear_right: float | None
    yaw: float | None
    pitch: float | None


def summarize_phase(observations: Sequence[Observation], cfg: LabelingConfig) -> PhaseSummary:
    """Median satu fase kalibrasi. Median tahan terhadap kedipan saat fase mata terbuka."""
    # Pose tidak disaring di sini: pose saat kalibrasi justru menjadi acuan
    usable = [
        o for o in observations
        if not o.reason and o.ear_left is not None and o.ear_right is not None
        and (o.eye_width_px is None or o.eye_width_px >= cfg.min_eye_width_px)
    ]
    if not usable:
        return PhaseSummary(0, None, None, None, None)

    def mid(values: list[float | None]) -> float | None:
        kept = [v for v in values if v is not None]
        return median(kept) if kept else None

    return PhaseSummary(
        samples=len(usable),
        ear_left=mid([o.ear_left for o in usable]),
        ear_right=mid([o.ear_right for o in usable]),
        yaw=mid([o.yaw for o in usable]),
        pitch=mid([o.pitch for o in usable]),
    )


# Petunjuk saat kalibrasi ditolak (21/12). Di nuc-riset satu kalibrasi diulang 9 kali dengan pesan
# yang sama: kamera meja itu merekam orang lain (posisi duduk tertukar dari rencana shift), sehingga
# 0 dari 150 frame fase "terpejam" benar-benar terpejam. Pesan kini menyebut fase yang perlu diulang.
# EAR "terpejam" >= 70% EAR terbuka = kamera praktis tidak melihat mata terpejam sama sekali
# (kalibrasi yang sah di lapangan: terpejam 0,01–0,06 vs terbuka ±0,30).
NOT_CLOSED_RATIO = 0.7
# EAR terbuka di bawah ini = mata tampak menyipit/terlalu kecil saat fase "terbuka".
LOW_OPEN_EAR = 0.15


def calibration_problem(
    opened: tuple[float, float],
    closed: tuple[float, float],
    cfg: LabelingConfig,
    camera: str = "",
    subject: str = "",
) -> str | None:
    """Alasan baseline (kiri, kanan) tidak layak dipakai beserta fase yang perlu diulang, atau None.

    `camera` (mis. "Meja 1") dan `subject` hanya untuk memperjelas pesan.
    """
    where = f"Kamera {camera}" if camera else "Kamera"
    who = subject or "subjek yang dikalibrasi"
    for side, high, low in zip(("kiri", "kanan"), opened, closed, strict=True):
        gap = high - low
        if gap >= cfg.calibration_min_ear_range:
            continue
        head = (
            f"Selisih EAR terbuka-terpejam mata {side} hanya {gap:.3f} "
            f"(minimal {cfg.calibration_min_ear_range:.3f}; terbuka {high:.3f}, terpejam {low:.3f})."
        )
        if low >= NOT_CLOSED_RATIO * high:
            return (
                f"{head} {where} tidak melihat mata terpejam sama sekali. Pastikan yang duduk di depan "
                f"kamera ini memang {who} (cek live view) dan matanya terpejam sampai perekaman selesai, "
                "lalu ulangi fase mata terpejam."
            )
        if high < LOW_OPEN_EAR:
            return (
                f"{head} Mata tampak menyipit atau terlalu kecil saat fase terbuka: minta subjek membuka "
                "mata seperti biasa dan menghadap kamera, lalu ulangi fase mata terbuka."
            )
        return f"{head} Mata belum terpejam penuh: ulangi fase mata terpejam dengan mata terpejam rapat."
    return None
