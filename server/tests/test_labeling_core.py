"""Logika pelabelan tanpa database: EAR, status mata, window PERCLOS, aturan SP-7, konfigurasi."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.labeling import core
from app.labeling.config import LabelingConfig, config_from_dict, load_config
from app.labeling.core import CLOSED, OPEN, UNKNOWN, Calibration, Observation
from app.labeling.session import ClockMapper

CFG = LabelingConfig()
CAL = Calibration("CAL-TEST", ear_open_left=0.30, ear_open_right=0.30, ear_closed_left=0.05, ear_closed_right=0.05)
T0 = datetime(2026, 11, 21, 1, 0, tzinfo=timezone.utc)
FPS = 30


def timeline(*parts: tuple[float, str]) -> tuple[list[int], list[tuple[str, str]]]:
    """Sampel 30 fps dari potongan (detik, status), ditambah satu sampel di akhir."""
    times, states, i = [], [], 0
    for seconds, state in parts:
        for _ in range(round(seconds * FPS)):
            times.append(round(i * 1_000_000 / FPS))
            states.append((state, "no_face" if state == UNKNOWN else ""))
            i += 1
    times.append(round(i * 1_000_000 / FPS))
    states.append((OPEN, ""))
    return times, states


def window(*parts: tuple[float, str]) -> tuple[core.WindowStats, core.EyeResult]:
    times, states = timeline(*parts)
    stats = core.window_stats(times, states, 0, core.us(60), 100_000)
    return stats, core.eye_result(stats, core.us(60), True, CFG)


# ---- EAR dan status mata ------------------------------------------------------


def test_ear_formula_and_degenerate_eye():
    points = [(0, 0), (1, -1), (3, -1), (4, 0), (3, 1), (1, 1)]
    assert core.eye_aspect_ratio(points) == pytest.approx(0.5)
    assert core.eye_aspect_ratio([(0, 0)] * 6) is None
    assert core.eye_aspect_ratio([(float("nan"), 0), *points[1:]]) is None


def obs(left: float | None = 0.30, right: float | None = 0.30, **kwargs) -> Observation:
    return Observation(t_us=0, ear_left=left, ear_right=right, **{"yaw": 0.0, "pitch": 0.0, "eye_width_px": 40, **kwargs})


def test_closed_threshold_is_80_percent_of_open_closed_range():
    assert CAL.threshold("left", 0.80) == pytest.approx(0.10)
    assert core.classify(obs(0.10, 0.10), CAL, CFG) == (CLOSED, "")
    assert core.classify(obs(0.11, 0.11), CAL, CFG) == (OPEN, "")


@pytest.mark.parametrize(
    ("observation", "reason"),
    [
        (Observation(t_us=0, reason="no_face"), "no_face"),
        (obs(None, 0.05), "invalid_landmark"),
        (obs(0.05, 0.05, eye_width_px=5), "face_too_small"),
        (obs(0.05, 0.05, yaw=45.0), "head_pose"),
        (obs(0.05, 0.05, pitch=-30.0), "head_pose"),
        (obs(0.05, 0.30), "eyes_disagree"),
    ],
)
def test_tracking_failures_are_unknown_never_closed(observation, reason):
    assert core.classify(observation, CAL, CFG) == (UNKNOWN, reason)


def test_pose_is_relative_to_calibration_and_no_label_without_calibration():
    tilted = Calibration("C", 0.30, 0.30, 0.05, 0.05, yaw_ref=0.0, pitch_ref=-20.0)
    assert core.classify(obs(pitch=-30.0), tilted, CFG)[0] == OPEN
    assert core.classify(obs(), None, CFG) == (UNKNOWN, "no_calibration")


# ---- Window PERCLOS -----------------------------------------------------------


def test_18_of_60_seconds_closed_is_exactly_threshold_and_label_0():
    stats, result = window((18, CLOSED), (42, OPEN))
    assert (stats.closed_us, stats.open_us) == (core.us(18), core.us(42))
    assert result.perclos == 0.30 and result.eye_label == 0
    assert result.eye_label_status == core.NON_FATIGUE_CANDIDATE


def test_21_of_60_seconds_closed_is_label_1():
    _, result = window((21, CLOSED), (39, OPEN))
    assert result.perclos == pytest.approx(0.35) and result.eye_label == 1
    assert result.eye_label_status == core.FATIGUE_CANDIDATE


def test_unknown_time_is_excluded_from_denominator():
    stats, result = window((20, CLOSED), (35, OPEN), (5, UNKNOWN))
    frame = 1 / FPS
    assert stats.observed_us / 1e6 == pytest.approx(55, abs=2 * frame)
    assert result.perclos == pytest.approx(20 / 55, abs=0.002)
    assert result.coverage == pytest.approx(55 / 60, abs=0.002) and result.quality_status == core.WINDOW_OK
    assert stats.unknown_detail_us["no_face"] == pytest.approx(core.us(5), abs=core.us(2 * frame))


def test_80_percent_coverage_is_insufficient_not_label_0():
    _, result = window((48, OPEN), (12, UNKNOWN))
    assert result.quality_status == core.INSUFFICIENT_DATA
    assert result.perclos is None and result.eye_label is None


def test_without_calibration_status_is_calibration_required():
    times, states = timeline((60, UNKNOWN))
    stats = core.window_stats(times, states, 0, core.us(60), 100_000)
    result = core.eye_result(stats, core.us(60), False, CFG)
    assert result.quality_status == core.CALIBRATION_REQUIRED and result.eye_label is None


def test_large_gap_is_unknown_not_closed():
    times = [0, 33_333, 10_000_000, 10_033_333]
    states = [(CLOSED, "")] * 4
    stats = core.window_stats(times, states, 0, core.us(60), 100_000)
    assert stats.closed_us == 66_666
    assert stats.unknown_us == core.us(60) - 66_666
    assert stats.unknown_detail_us == {"gap": stats.unknown_us}


def test_sliding_windows_clip_at_boundaries_without_double_counting():
    times, states = timeline((15, CLOSED), (65, OPEN))  # 80 s
    stride, size = core.us(10), core.us(60)
    windows = [core.window_stats(times, states, k * stride, k * stride + size, 100_000) for k in range(3)]
    assert [w.closed_us for w in windows] == [core.us(15), core.us(5), 0]
    for w in windows:
        assert w.closed_us + w.open_us + w.unknown_us == size
        assert w.unknown_us == 0
    halves = [core.window_stats(times, states, a, b, 100_000) for a, b in ((0, core.us(40)), (core.us(40), core.us(80)))]
    assert sum(h.closed_us + h.open_us for h in halves) == core.us(80)


# ---- Aturan SP-7 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("perclos", "sp7", "minimum", "expected"),
    [
        (0.35, 5, 5, (1, core.FATIGUE)),
        (0.35, 5, 6, (-1, core.UNCERTAIN)),
        (0.35, 6, 6, (1, core.FATIGUE)),
        (0.20, 3, 5, (0, core.NON_FATIGUE)),
        (0.35, 2, 5, (-1, core.UNCERTAIN)),
        (0.20, 6, 5, (-1, core.UNCERTAIN)),
        (0.30, 3, 5, (0, core.NON_FATIGUE)),
        (0.35, 4, 5, (-1, core.UNCERTAIN)),
        (0.20, 4, 5, (-1, core.UNCERTAIN)),
        (0.20, 5, 6, (-1, core.UNCERTAIN)),
        (0.35, None, 5, (None, core.PENDING_SP7)),
        (0.35, 0, 5, (None, core.INVALID_SP7)),
        (0.35, 8, 5, (None, core.INVALID_SP7)),
        (0.35, True, 5, (None, core.INVALID_SP7)),
        (0.35, 5.0, 5, (None, core.INVALID_SP7)),
    ],
)
def test_decision_table(perclos, sp7, minimum, expected):
    cfg = LabelingConfig(fatigue_sp7_min=minimum)
    assert core.refine_label(perclos, core.WINDOW_OK, sp7, cfg) == expected


@pytest.mark.parametrize("status", [core.INSUFFICIENT_DATA, core.CALIBRATION_REQUIRED])
def test_invalid_window_never_gets_a_label(status):
    assert core.refine_label(None, status, 6, CFG) == (None, status)


def test_sp7_aligns_only_to_one_window_ending_at_most_one_stride_before():
    windows = [(k, T0 + timedelta(seconds=60 + 10 * k)) for k in range(7)]  # akhir t=60..120
    at = lambda s: T0 + timedelta(seconds=s)  # noqa: E731
    assert core.align_sp7(windows, [("A", at(120), 6)], 10) == {6: [("A", at(120), 6, 0.0)]}
    assert list(core.align_sp7(windows, [("A", at(127), 6)], 10)) == [6]
    assert core.align_sp7(windows, [("A", at(131), 6)], 10) == {}, "SP-7 basi tidak dipaksakan"
    assert core.align_sp7(windows, [("A", at(30), 6)], 10) == {}, "tidak ada window sebelum SP-7"
    both = core.align_sp7(windows, [("B", at(125), 2), ("A", at(122), 6)], 10)
    assert [m[0] for m in both[6]] == ["A", "B"], "dua SP-7 pada satu window disimpan keduanya"


# ---- Konfigurasi dan jam ------------------------------------------------------


def test_config_defaults_match_brief_and_versioned(tmp_path):
    assert (CFG.window_s, CFG.stride_s, CFG.perclos_threshold, CFG.fatigue_sp7_min, CFG.nonfatigue_sp7_max) == (
        60, 10, 0.30, 5, 3)
    assert (CFG.min_valid_coverage, CFG.max_observation_gap_ms) == (0.90, 100)
    assert load_config(tmp_path / "tidak-ada.json").version == CFG.version
    path = tmp_path / "c.json"
    path.write_text('{"fatigue_sp7_min": 6}', encoding="utf-8")
    assert load_config(path).fatigue_sp7_min == 6 and load_config(path).version != CFG.version


@pytest.mark.parametrize("values", [{"perclos_treshold": 0.2}, {"fatigue_sp7_min": 3}, {"stride_s": 90},
                                    {"fatigue_sp7_min": 5.5}, {"window_s": "60"}])
def test_bad_config_is_rejected(values):
    with pytest.raises(ValueError):
        config_from_dict(values)


def test_clock_mapper_uses_capture_order_not_arrival_jitter():
    clock = ClockMapper()
    assert clock.capture_time(0.0, 1000.0) == 1000.0
    late = clock.capture_time(1 / 30, 1000.5)  # tiba terlambat 0,47 s
    assert late == pytest.approx(1000.0 + 1 / 30)
    assert clock.capture_time(2 / 30, 1000.51) == pytest.approx(1000.0 + 2 / 30)
    assert clock.capture_time(0.0, 1000.52) is None, "PTS mundur tidak diterima"


# ---- Pesan kalibrasi ditolak (21/12) ---------------------------------------------------


def test_calibration_problem_ok_with_field_values():
    # Kalibrasi sah di nuc-riset: terbuka ±0,30, terpejam 0,01–0,06
    assert core.calibration_problem((0.299, 0.313), (0.013, 0.018), LabelingConfig()) is None


def test_calibration_problem_camera_never_sees_closed_eyes():
    """CAL-8D4Q992X: kamera meja merekam orang lain, 0 dari 150 frame 'terpejam' benar-benar terpejam."""
    msg = core.calibration_problem((0.322, 0.414), (0.276, 0.275), LabelingConfig(), "Meja 1", "Andi (SUB-J62NXP)")
    assert "mata kiri" in msg and "minimal 0.080" in msg
    assert "Kamera Meja 1 tidak melihat mata terpejam sama sekali" in msg
    assert "Andi (SUB-J62NXP)" in msg and "ulangi fase mata terpejam" in msg


def test_calibration_problem_partial_closure_says_repeat_closed():
    msg = core.calibration_problem((0.22, 0.30), (0.15, 0.10), LabelingConfig())
    assert "mata kiri" in msg and "belum terpejam penuh" in msg and "ulangi fase mata terpejam" in msg


def test_calibration_problem_squinting_open_says_repeat_open():
    msg = core.calibration_problem((0.12, 0.30), (0.06, 0.02), LabelingConfig())
    assert "mata kiri" in msg and "ulangi fase mata terbuka" in msg
