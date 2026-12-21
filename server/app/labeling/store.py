"""File data pelabelan di `<ATC_DATA_DIR>/labeling/`.

- `<shift_id>/<meja>_S<sesi>_<subjek>_<sumber>[_<waktu>].csv`: satu baris per frame yang diproses.
- `calibrations/<calibration_id>_<fase>.csv`: sampel mentah kalibrasi.
- `status-<meja>.json`: keadaan proses pelabelan untuk dashboard.

Folder ini di luar folder rekaman, jadi penataan folder shift tidak pernah terganggu.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import time
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from app.config import Settings
from app.labeling.core import Observation

logger = logging.getLogger(__name__)

CSV_COLUMNS = (
    "session_id", "participant_id", "capture_timestamp", "elapsed_ms", "frame_id",
    "ear_left", "ear_right", "ear_mean", "eye_state", "tracking_valid", "quality_reason", "calibration_id",
    "yaw_deg", "pitch_deg", "eye_width_px", "extractor_reason",
)
FLUSH_INTERVAL_S = 1.0


def session_prefix(station: str, seq: int, subject_id: str, source: str) -> str:
    return f"{station}_S{seq}_{subject_id}_{source}"


def shift_dir(settings: Settings, shift_id: str) -> Path:
    return settings.labeling_dir / shift_id


def observation_files(settings: Settings, shift_id: str, prefix: str) -> list[Path]:
    folder = shift_dir(settings, shift_id)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob(f"{prefix}*.csv") if p.stem == prefix or p.stem.startswith(prefix + "_"))


def _num(value: float | None, digits: int) -> str:
    return "" if value is None else f"{value:.{digits}f}"


class ObservationWriter:
    """Penulis CSV append-only; di-flush tiap detik agar paling banyak ±1 detik hilang bila proses mati."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists() or path.stat().st_size == 0
        self.path = path
        self._file = path.open("a", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        if new:
            self._writer.writerow(CSV_COLUMNS)
        self.rows = 0
        self._flushed = time.monotonic()

    def write(
        self, obs: Observation, *, session_id: str, participant_id: str, captured_at: datetime,
        eye_state: str, tracking_valid: bool, quality_reason: str, calibration_id: str | None,
    ) -> None:
        self.rows += 1
        self._writer.writerow((
            session_id, participant_id, captured_at.isoformat(timespec="microseconds"), _num(obs.t_us / 1000, 3),
            self.rows, _num(obs.ear_left, 6), _num(obs.ear_right, 6), _num(obs.ear_mean, 6), eye_state,
            int(tracking_valid), quality_reason, calibration_id or "", _num(obs.yaw, 2), _num(obs.pitch, 2),
            _num(obs.eye_width_px, 1), obs.reason,
        ))
        if time.monotonic() - self._flushed >= FLUSH_INTERVAL_S:
            self.flush()

    def flush(self) -> None:
        self._file.flush()
        self._flushed = time.monotonic()

    def close(self) -> None:
        self._file.close()


def _value(text: str | None) -> float | None:
    return float(text) if text else None


def read_observations(paths: Iterable[Path]) -> list[Observation]:
    """Gabungan beberapa file (mis. setelah proses dimulai ulang), urut waktu, tanpa duplikat.

    Baris terakhir yang terpotong karena proses mati diabaikan.
    """
    by_time: dict[int, Observation] = {}
    for path in paths:
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    obs = Observation(
                        t_us=round(float(row["elapsed_ms"]) * 1000),
                        ear_left=_value(row["ear_left"]),
                        ear_right=_value(row["ear_right"]),
                        yaw=_value(row["yaw_deg"]),
                        pitch=_value(row["pitch_deg"]),
                        eye_width_px=_value(row["eye_width_px"]),
                        reason=row["extractor_reason"],
                    )
                except (KeyError, TypeError, ValueError):
                    continue
                if row["extractor_reason"] is None:
                    continue  # baris terpotong
                by_time[obs.t_us] = obs
    return [by_time[t] for t in sorted(by_time)]


def captured_at(session_start: datetime, t_us: int) -> datetime:
    return session_start + timedelta(microseconds=t_us)


# ---- Status proses ----------------------------------------------------------------


def status_path(settings: Settings, station: str) -> Path:
    return settings.labeling_dir / f"status-{station}.json"


def write_status(settings: Settings, station: str, status: dict) -> None:
    target = status_path(settings, station)
    tmp = target.with_suffix(".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:  # di Windows file bisa sedang dibaca; dicoba lagi pada siklus berikutnya
        logger.debug("Status %s tidak tertulis: %s", station, exc)


def read_status(settings: Settings, station: str) -> dict | None:
    try:
        return json.loads(status_path(settings, station).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---- Overlay live di dashboard (21/12) ----------------------------------------------------
#
# API dan proses pelabelan berkomunikasi lewat dua file kecil per meja (tanpa jaringan, sama
# seperti status): API menandai bahwa overlay sedang ditonton, proses pelabelan menulis cuplikan
# terbaru (titik wajah, EAR, status mata, pose, PERCLOS) beberapa kali per detik selama ditandai.

LIVE_WANT_S = 15.0  # overlay dianggap masih ditonton selama ini sejak permintaan terakhir


def live_path(settings: Settings, station: str) -> Path:
    return settings.labeling_dir / f"live-{station}.json"


def live_want_path(settings: Settings, station: str) -> Path:
    return settings.labeling_dir / f"live-want-{station}"


def request_live(settings: Settings, station: str, now: float) -> None:
    """Dipanggil API tiap kali overlay meminta data."""
    target = live_want_path(settings, station)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{now:.3f}", encoding="utf-8")
    except OSError as exc:
        logger.debug("Permintaan overlay %s tidak tertulis: %s", station, exc)


def live_wanted(settings: Settings, station: str, now: float) -> bool:
    try:
        requested = float(live_want_path(settings, station).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return 0 <= now - requested <= LIVE_WANT_S


def write_live(settings: Settings, station: str, snapshot: dict) -> None:
    target = live_path(settings, station)
    tmp = target.with_suffix(".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:  # di Windows file bisa sedang dibaca; cuplikan berikutnya menyusul
        logger.debug("Cuplikan overlay %s tidak tertulis: %s", station, exc)


def read_live(settings: Settings, station: str) -> dict | None:
    try:
        return json.loads(live_path(settings, station).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
