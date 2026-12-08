"""Keadaan proses langsung: pemetaan jam capture, perekam sesi, dan perekaman kalibrasi.

Waktu `wall` = detik epoch jam server saat frame di-capture (perkiraan), bukan saat inferensi selesai.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import Settings
from app.labeling import core, service, store
from app.labeling.config import LabelingConfig
from app.labeling.core import Observation
from app.labeling.service import SessionInfo

logger = logging.getLogger(__name__)

SOURCE = "live"
# Window dihitung setelah jeda ini agar frame terakhirnya sempat diproses
EMIT_DELAY_S = 3.0
# CSV ditulis tertunda agar frame sesudah Ganti sesi (belum diketahui saat tiba) tidak tercatat
# atas nama subjek lama
WRITE_DELAY_S = 2.0


def utc(wall: float) -> datetime:
    return datetime.fromtimestamp(wall, timezone.utc)


class ClockMapper:
    """PTS stream -> jam server.

    Offset = selisih terkecil (waktu tiba - PTS) dalam `span_s` terakhir: antrean dan jitter hanya
    memperbesar selisih, jadi nilai terkecil paling mendekati waktu capture. Sisa latensi
    capture-encode tidak terukur.
    """

    def __init__(self, span_s: float = 30.0) -> None:
        self.span_s = span_s
        self._minima: deque[tuple[float, float]] = deque()  # (waktu tiba, offset), offset naik
        self._last: float | None = None

    def reset(self) -> None:
        self._minima.clear()

    def capture_time(self, pts_s: float, arrival: float) -> float | None:
        """None bila hasilnya tidak maju dari frame sebelumnya (timestamp tidak monotonik)."""
        offset = arrival - pts_s
        while self._minima and self._minima[-1][1] >= offset:
            self._minima.pop()
        self._minima.append((arrival, offset))
        while self._minima[0][0] < arrival - self.span_s:
            self._minima.popleft()
        captured = pts_s + self._minima[0][1]
        if self._last is not None and captured <= self._last:
            return None
        self._last = captured
        return captured


class SessionRecorder:
    """Satu sesi (subjek di satu meja): tulis CSV per frame dan keluarkan window PERCLOS."""

    def __init__(self, settings: Settings, info: SessionInfo, cfg: LabelingConfig, now: float) -> None:
        self.settings, self.info, self.cfg = settings, info, cfg
        self.start = info.starts_at.timestamp()
        self.calibration: core.Calibration | None = None
        self._times: list[int] = []
        self._observations: list[Observation] = []
        self._pending: deque[tuple[float, Observation]] = deque()  # belum ditulis ke CSV
        stamp = utc(now).strftime("%Y%m%dT%H%M%SZ")
        self.writer = store.ObservationWriter(
            store.shift_dir(settings, info.shift_id) / f"{info.prefix(SOURCE)}_{stamp}.csv"
        )
        # Bila proses baru dinyalakan di tengah sesi, window yang sudah lewat tidak dikarang;
        # `recompute` bisa mengisinya dari CSV.
        self.next_index = 0
        while self._window_end(self.next_index) + EMIT_DELAY_S <= now:
            self.next_index += 1
        self.windows_emitted = 0
        self.last_window: dict | None = None

    def _window_end(self, index: int) -> float:
        return self.start + service.window_bounds_us(index, self.cfg)[1] / 1e6

    @property
    def ends(self) -> float | None:
        return self.info.ends_at.timestamp() if self.info.ends_at else None

    def refresh(self, db: Session) -> None:
        """Ambil waktu akhir sesi dan kalibrasi. Kalibrasi pertama yang dipakai tidak diganti."""
        latest = service.session_by_assignment(db, self.info.assignment_id)
        if latest is not None:
            self.info = latest
        if self.calibration is None:
            row = service.find_calibration(
                db, self.info.subject_id, self.info.station_id, self.info.starts_at, self.cfg
            )
            if row is not None:
                self.calibration = service.to_calibration(row)

    def add(self, wall: float, obs: Observation) -> None:
        """`obs.t_us` diisi ulang relatif terhadap awal sesi; frame di luar sesi diabaikan."""
        if wall < self.start or (self.ends is not None and wall >= self.ends):
            return
        obs = replace(obs, t_us=core.us(wall - self.start))
        if self._times and obs.t_us <= self._times[-1]:
            return
        self._times.append(obs.t_us)
        self._observations.append(obs)
        self._pending.append((wall, obs))
        self._write_pending(wall - WRITE_DELAY_S)

    def _write_pending(self, until: float) -> None:
        while self._pending and self._pending[0][0] <= until:
            wall, obs = self._pending.popleft()
            if self.ends is not None and wall >= self.ends:
                continue
            state, reason = core.classify(obs, self.calibration, self.cfg)
            self.writer.write(
                obs,
                session_id=self.info.session_id,
                participant_id=self.info.subject_id,
                captured_at=store.captured_at(self.info.starts_at, obs.t_us),
                eye_state=state,
                tracking_valid=not core.tracking_reason(obs, self.calibration, self.cfg),
                quality_reason=reason,
                calibration_id=self.calibration.calibration_id if self.calibration else None,
            )

    def emit_due(self, db: Session, now: float) -> int:
        """Simpan window yang sudah selesai (tanpa menimpa) lalu pasangkan dengan SP-7. Commit."""
        emitted = 0
        while True:
            end = self._window_end(self.next_index)
            if self.ends is not None and end > self.ends + 1e-3:
                break  # window tidak pernah melewati akhir sesi (tidak mencampur subjek)
            if now < end + EMIT_DELAY_S:
                break
            service.register_config(db, self.cfg)
            states = [core.classify(o, self.calibration, self.cfg) for o in self._observations]
            values = service.window_values(
                self.info, SOURCE, self.next_index, self.cfg, self._times, states,
                self.calibration.calibration_id if self.calibration else None,
            )
            service.save_window(db, values, self.cfg, overwrite=False)
            db.commit()
            self.last_window = values
            self.next_index += 1
            self.windows_emitted += 1
            emitted += 1
            self._trim()
        if emitted:
            service.refine_assignment(db, self.info.assignment_id)
            db.commit()
        return emitted

    def _trim(self) -> None:
        """Buang sampel sebelum awal window berikutnya (sisakan satu untuk selang di batas)."""
        start_us = service.window_bounds_us(self.next_index, self.cfg)[0]
        keep = 0
        while keep + 1 < len(self._times) and self._times[keep + 1] < start_us:
            keep += 1
        del self._times[:keep], self._observations[:keep]

    def progress(self, now: float) -> dict:
        elapsed = max(0.0, now - self.start)
        return {
            "session_id": self.info.session_id,
            "assignment_id": self.info.assignment_id,
            "subject_id": self.info.subject_id,
            "elapsed_s": round(elapsed, 1),
            "warmup": elapsed < self.cfg.window_s,
            "window_s": self.cfg.window_s,
            "calibration_id": self.calibration.calibration_id if self.calibration else None,
            "windows_emitted": self.windows_emitted,
            "config_version": self.cfg.version,
        }

    def close(self) -> None:
        self._write_pending(float("inf"))
        self.writer.close()


class CalibrationCapture:
    """Kumpulkan sampel satu fase kalibrasi pada rentang [starts, ends]."""

    def __init__(self, settings: Settings, calibration_id: str, phase: str, cfg: LabelingConfig, now: float) -> None:
        self.calibration_id, self.phase, self.cfg = calibration_id, phase, cfg
        duration = cfg.calibration_open_s if phase == "open" else cfg.calibration_closed_s
        self.starts = now + cfg.calibration_lead_s
        self.ends = self.starts + duration
        self.samples: list[Observation] = []
        self.path = settings.labeling_dir / "calibrations" / f"{calibration_id}_{phase}.csv"
        self.path.unlink(missing_ok=True)
        self.writer = store.ObservationWriter(self.path)

    @property
    def window(self) -> tuple[datetime, datetime]:
        return utc(self.starts), utc(self.starts) + timedelta(seconds=self.ends - self.starts)

    def add(self, wall: float, obs: Observation) -> None:
        if not self.starts <= wall < self.ends:
            return
        obs = replace(obs, t_us=core.us(wall - self.starts))
        self.samples.append(obs)
        self.writer.write(
            obs, session_id=self.calibration_id, participant_id="", captured_at=utc(wall),
            eye_state=core.UNKNOWN, tracking_valid=not obs.reason, quality_reason=f"calibration_{self.phase}",
            calibration_id=self.calibration_id,
        )

    def done(self, now: float) -> bool:
        return now >= self.ends + 1.0

    def finish(self, db: Session) -> None:
        self.writer.close()
        service.finish_capture(
            db, self.calibration_id, self.phase, core.summarize_phase(self.samples, self.cfg), self.cfg
        )
