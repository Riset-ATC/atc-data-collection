"""Proses pelabelan langsung: satu proses per meja + pengawas.

Terpisah total dari API dan MediaMTX: bila proses ini lambat, gagal, atau mati, rekaman tetap
berjalan. Ia hanya membaca stream RTSP lokal dan menulis tabel serta file pelabelan sendiri.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import signal
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine, schema_status
from app.labeling import core, service, store
from app.labeling.config import LabelingConfig, load_config
from app.labeling.session import EMIT_DELAY_S, CalibrationCapture, SessionRecorder, utc
from app.models import RECORDING_STATUSES, Shift, Station, Subject
from app.models_labeling import PerclosWindow
from app.services.hooks import recording_shift
from app.timeutil import utc_now

logger = logging.getLogger(__name__)

POLL_S = 1.0
STATUS_S = 2.0
LOG_METRICS_S = 60.0
HISTORY_S = 20.0  # sampel terakhir, diputar ulang saat sesi baru terdeteksi
METRIC_FRAMES = 300
MAX_CONSECUTIVE_ERRORS = 30
REFINE_S = 10.0
# Overlay dashboard (21/12): cuplikan ditulis paling sering sekali per selang ini (±7 per detik)
LIVE_INTERVAL_S = 0.15


def rss_mb() -> float | None:
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1024**2, 1)
    except (OSError, ValueError, IndexError, AttributeError):
        return None


class StationWorker:
    """Logika satu meja. `reader_factory` dan `extractor_factory` bisa diganti di test."""

    def __init__(
        self, settings: Settings, station: str, cfg: LabelingConfig,
        reader_factory: Callable[[], object], extractor_factory: Callable[[LabelingConfig], object],
        clock: Callable[[], float] = time.time, restarts: int = 0,
    ) -> None:
        self.settings, self.station, self.cfg, self.clock = settings, station, cfg, clock
        self._reader_factory, self._extractor_factory = reader_factory, extractor_factory
        self.restarts = restarts
        self.reader = None
        self.extractor = None
        self.recorder: SessionRecorder | None = None
        self.capture: CalibrationCapture | None = None
        # Sesi yang baru berakhir: masih menerima frame yang sedang dalam perjalanan
        self.closing: list[SessionRecorder] = []
        self._excluded = (0.0, 0.0)  # rentang kalibrasi: tidak dihitung dalam PERCLOS
        self.history: deque = deque()
        self.errors = 0
        self._consecutive_errors = 0
        self.last_error: str | None = None
        self._processed: deque[tuple[float, float]] = deque(maxlen=METRIC_FRAMES)  # (selesai, latensi)
        self._polled = self._reported = self._logged = float("-inf")
        self._cpu = (time.monotonic(), time.process_time())
        # Overlay dashboard: ditonton? + subjek dan kalibrasi orang yang duduk di meja ini
        self._live_wanted = False
        self._live_context: dict | None = None
        self._live_written = float("-inf")

    # ---- Kendali (database) ----------------------------------------------------

    def poll(self, now: float) -> None:
        with Session(get_engine(), expire_on_commit=False) as db:
            self._poll_session(db, now)
            self._poll_calibration(db, now)
            # Disambung sejak shift merekam (sebelum sesi 1 tercatat), agar detik awal tidak hilang
            recording = recording_shift(db) is not None
            self._live_wanted = store.live_wanted(self.settings, self.station, now)
            self._live_context = self._load_live_context(db, now) if self._live_wanted else None
        # Overlay yang sedang ditonton juga membuka stream, agar posisi kamera bisa dicek sebelum shift
        need_stream = (
            recording or self.recorder is not None or self.capture is not None or bool(self.closing)
            or self._live_wanted
        )
        if need_stream and self.reader is None:
            self.reader = self._reader_factory()
            self.reader.start()
        elif not need_stream and self.reader is not None:
            self.reader.stop()
            self.reader = None
            self.history.clear()

    def _load_live_context(self, db: Session, now: float) -> dict:
        """Subjek dan kalibrasi untuk overlay: milik sesi berjalan, atau orang yang duduk di meja ini."""
        if self.recorder is not None:
            subject = db.get(Subject, self.recorder.info.subject_id)
            return {"subject_id": self.recorder.info.subject_id, "subject_note": subject.note if subject else None,
                    "calibration": self.recorder.calibration, "cfg": self.recorder.cfg}
        seated = service.seated_subject(db, self.station)
        if seated is None:
            return {"subject_id": None, "subject_note": None, "calibration": None, "cfg": self.cfg}
        row = service.find_calibration(db, seated["subject_id"], seated["station_id"], seated["at"] or utc(now), self.cfg)
        return {"subject_id": seated["subject_id"], "subject_note": seated["subject_note"],
                "calibration": service.to_calibration(row) if row else None, "cfg": self.cfg}

    def _write_live(self, captured: float, obs) -> None:  # noqa: ANN001 - Observation
        ctx = self._live_context or {"subject_id": None, "subject_note": None, "calibration": None, "cfg": self.cfg}
        cfg, cal = ctx["cfg"], ctx["calibration"]
        state, reason = core.classify(obs, cal, cfg)
        last = self.recorder.last_window if self.recorder else None
        window = None
        if last is not None:
            end = last.get("window_end")
            window = {
                "perclos": last.get("perclos"),
                "valid_coverage": last.get("valid_coverage"),
                "window_quality_status": last.get("window_quality_status"),
                "window_end": end.isoformat() if hasattr(end, "isoformat") else end,
            }
        store.write_live(self.settings, self.station, {
            "station": self.station,
            "updated_at": utc(self.clock()).isoformat(),
            "captured_at": utc(captured).isoformat(),
            "subject_id": ctx["subject_id"],
            "subject_note": ctx["subject_note"],
            "ear_left": obs.ear_left,
            "ear_right": obs.ear_right,
            "yaw": obs.yaw,
            "pitch": obs.pitch,
            "eye_width_px": obs.eye_width_px,
            "state": state,
            "reason": reason,
            "calibration": None if cal is None else {
                "calibration_id": cal.calibration_id,
                "threshold_left": round(cal.threshold("left", cfg.closure_ratio), 4),
                "threshold_right": round(cal.threshold("right", cfg.closure_ratio), 4),
                "yaw_ref": cal.yaw_ref,
                "pitch_ref": cal.pitch_ref,
            },
            "limits": {"max_yaw_deg": cfg.max_yaw_deg, "max_pitch_deg": cfg.max_pitch_deg},
            "window": window,
            "fps": self._fps(),
            "points": getattr(self.extractor, "last_points", None),
        })

    def _fps(self) -> float:
        mono = time.monotonic()
        recent = [done for done, _ in self._processed if mono - done <= 5]
        span = recent[-1] - recent[0] if len(recent) > 1 else 0
        return round((len(recent) - 1) / span, 1) if span > 0 else 0.0

    def _poll_session(self, db: Session, now: float) -> None:
        info = service.active_session(db, self.station)
        if self.recorder is not None and (info is None or info.assignment_id != self.recorder.info.assignment_id):
            self.closing.append(self.recorder)
            self.recorder = None
        for recorder in list(self.closing):
            self._finish_session(db, recorder, now)
        if info is not None and self.recorder is None:
            cfg = service.pinned_config(db, info.shift_id, self.cfg)
            if cfg.version != self.cfg.version:
                logger.warning("Shift %s memakai konfigurasi terkunci %s, bukan %s dari file",
                               info.shift_id, cfg.version, self.cfg.version)
            self.recorder = SessionRecorder(self.settings, info, cfg, now)
            self.recorder.refresh(db)
            for wall, obs in self.history:
                self.recorder.add(wall, obs)
            logger.info("%s: sesi %s subjek %s dimulai", self.station, info.session_id, info.subject_id)
        if self.recorder is not None:
            self.recorder.refresh(db)
            self.recorder.emit_due(db, now)

    def _finish_session(self, db: Session, recorder: SessionRecorder, now: float) -> None:
        """Window terakhir dihitung setelah frame sampai akhir sesi sempat diproses."""
        recorder.refresh(db)
        if recorder.ends is not None and now < recorder.ends + EMIT_DELAY_S:
            recorder.emit_due(db, now)
            return
        self.closing.remove(recorder)
        try:
            if recorder.ends is not None:
                recorder.emit_due(db, now)
        finally:
            recorder.close()
        logger.info("%s: sesi %s selesai (%d window)", self.station, recorder.info.session_id, recorder.windows_emitted)

    def _poll_calibration(self, db: Session, now: float) -> None:
        if self.capture is not None:
            if self.capture.done(now):
                capture, self.capture = self.capture, None
                capture.finish(db)
            return
        station_id = db.scalars(select(Station.id).where(Station.name == self.station)).first()
        if station_id is None:
            return
        row = service.pending_capture(db, station_id, utc(now))
        if row is None:
            return
        if row.capture_starts_at is not None:  # perekaman terputus karena proses dimulai ulang
            row.requested_phase = None
            row.reason = "Perekaman terputus karena proses pelabelan dimulai ulang. Ulangi fase ini."
            db.commit()
            return
        self.capture = CalibrationCapture(self.settings, row.calibration_id, row.requested_phase, self.cfg, now)
        row.capture_starts_at, row.capture_ends_at = self.capture.window
        # Mulai dari permintaan (subjek mungkin sudah memejam), bukan dari awal perekaman
        self._excluded = (row.requested_at.timestamp() - 2.0, self.capture.ends + service.EXCLUDE_AFTER_CAPTURE_S)
        service.record_capture(db, row, utc(self._excluded[0]), utc(self._excluded[1]))
        db.commit()

    # ---- Frame -----------------------------------------------------------------

    def process(self, captured: float, frame: object) -> None:
        began = time.perf_counter()
        try:
            if self.extractor is None:
                self.extractor = self._extractor_factory(self.cfg)
            obs = self.extractor.measure(frame, captured)
            self._consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 - dicatat; frame ini menjadi celah (UNKNOWN)
            self.errors += 1
            self._consecutive_errors += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            if self.errors <= 3 or self.errors % 100 == 0:
                logger.exception("%s: inferensi gagal (total %d)", self.station, self.errors)
            if self._consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                raise  # pengawas memulai ulang proses
            return
        self._processed.append((time.monotonic(), time.perf_counter() - began))
        self.history.append((captured, obs))
        while self.history and self.history[0][0] < captured - HISTORY_S:
            self.history.popleft()
        if self.capture is not None:
            self.capture.add(captured, obs)
        if self._excluded[0] <= captured < self._excluded[1]:
            obs = replace(obs, reason="calibration")
        for recorder in (*self.closing, *((self.recorder,) if self.recorder else ())):
            recorder.add(captured, obs)
        if self._live_wanted and captured - self._live_written >= LIVE_INTERVAL_S:
            self._live_written = captured
            try:
                self._write_live(captured, obs)
            except Exception:  # noqa: BLE001 - overlay tidak boleh mengganggu pelabelan
                logger.exception("%s: cuplikan overlay gagal ditulis", self.station)

    # ---- Status ------------------------------------------------------------------

    def metrics(self) -> dict:
        mono = time.monotonic()
        recent = [(done, latency) for done, latency in self._processed if mono - done <= 10]
        latencies = sorted(latency for _, latency in recent)
        cpu_mono, cpu_time = self._cpu
        cpu = (mono, time.process_time())
        self._cpu = cpu
        span = recent[-1][0] - recent[0][0] if len(recent) > 1 else 0
        return {
            "effective_fps": round((len(recent) - 1) / span, 1) if span > 0 else 0.0,
            "inference_ms_mean": round(1000 * sum(latencies) / len(latencies), 1) if latencies else None,
            "inference_ms_p95": round(1000 * latencies[int(0.95 * (len(latencies) - 1))], 1) if latencies else None,
            "dropped_frames": getattr(self.reader, "dropped", 0),
            "non_monotonic_frames": getattr(self.reader, "non_monotonic", 0),
            "queue_depth": getattr(self.reader, "depth", 0),
            "reconnects": getattr(self.reader, "reconnects", 0),
            "errors": self.errors,
            "restarts": self.restarts,
            # Persen satu core, proses meja ini saja
            "cpu_percent": round(100 * (cpu[1] - cpu_time) / (mono - cpu_mono), 1) if mono > cpu_mono else None,
            "rss_mb": rss_mb(),
        }

    def status(self, now: float) -> dict:
        state = "idle"
        if self.reader is not None:
            state = "processing" if getattr(self.reader, "connected", False) else "waiting_stream"
        last = self.recorder.last_window if self.recorder else None
        return {
            "station": self.station,
            "updated_at": utc(now).isoformat(),
            "pid": os.getpid(),
            "state": state,
            "stream_error": getattr(self.reader, "error", None),
            "last_error": self.last_error,
            "config_version": self.cfg.version,
            "session": self.recorder.progress(now) if self.recorder else None,
            "last_coverage": last["valid_coverage"] if last else None,
            "metrics": self.metrics(),
        }

    def report(self, now: float) -> None:
        status = self.status(now)
        store.write_status(self.settings, self.station, status)
        if self.reader is not None and now - self._logged >= LOG_METRICS_S:
            self._logged = now
            logger.info("%s: %s %s coverage=%s", self.station, status["state"], status["metrics"],
                        status["last_coverage"])

    def step(self) -> None:
        """Satu putaran: kendali tiap detik, lalu satu frame bila ada."""
        now = self.clock()
        if now - self._polled >= POLL_S:
            self._polled = now
            try:
                self.poll(now)
            except Exception:  # noqa: BLE001 - mis. database sedang terkunci: coba lagi
                logger.exception("%s: gagal membaca/menulis database", self.station)
        if now - self._reported >= STATUS_S:
            self._reported = now
            self.report(now)
        if self.reader is None:
            time.sleep(0.2)
            return
        item = self.reader.get(timeout=0.2)
        if item is not None:
            self.process(*item)

    def close(self) -> None:
        if self.reader is not None:
            self.reader.stop()
        for recorder in (*self.closing, *((self.recorder,) if self.recorder else ())):
            recorder.close()
        if self.capture is not None:
            self.capture.writer.close()
        if self.extractor is not None:
            self.extractor.close()


# ---- Proses -------------------------------------------------------------------------


def _live_factories(settings: Settings, station: str):
    from app.labeling.landmarker import FaceEyeExtractor
    from app.labeling.sources import RtspReader, to_rgb

    url = f"{settings.mediamtx_rtsp_url.rstrip('/')}/{station}"

    class Extractor(FaceEyeExtractor):
        def measure(self, frame, captured):  # noqa: ANN001, ANN201
            return super().measure(to_rgb(frame, self.cfg.inference_max_width), captured)

    return (lambda: RtspReader(url)), (lambda cfg: Extractor(settings.face_model_path, cfg))


def station_main(station: str, stop, restarts: int = 0) -> None:  # noqa: ANN001 - multiprocessing.Event
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # pengawas yang meminta berhenti
    terminated: list[int] = []
    signal.signal(signal.SIGTERM, lambda signum, _frame: terminated.append(signum))  # systemctl stop
    settings = get_settings()
    cfg = load_config(settings.labeling_config_path)
    worker = StationWorker(settings, station, cfg, *_live_factories(settings, station), restarts=restarts)
    parent = multiprocessing.parent_process()
    try:
        while not stop.is_set() and not terminated and (parent is None or parent.is_alive()):
            worker.step()
    finally:
        worker.close()


def refine_recent(db: Session) -> None:
    """Pasangkan SP-7 yang masuk belakangan untuk shift yang merekam atau baru selesai."""
    since = utc_now() - timedelta(hours=24)
    shift_ids = db.scalars(
        select(Shift.shift_id).where(
            Shift.status.in_([s.value for s in RECORDING_STATUSES]) | (Shift.stop_requested_at >= since),
            Shift.shift_id.in_(select(PerclosWindow.shift_id)),
        )
    ).all()
    for shift_id in shift_ids:
        service.refine_shift(db, shift_id)


def run_service(settings: Settings) -> int:
    """Pengawas: satu proses per meja, dimulai ulang bila mati."""
    cfg = load_config(settings.labeling_config_path)  # salah konfigurasi = gagal di awal
    if not settings.face_model_path.is_file():
        logger.error("Model %s tidak ada. Jalankan: python tools/fetch_face_landmarker.py", settings.face_model_path)
        return 2
    context = multiprocessing.get_context("spawn")
    stop = context.Event()
    stopping: list[int] = []
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), lambda signum, _frame: stopping.append(signum))
    while (status := schema_status())["status"] != "ok" and not stopping:
        logger.warning("Database belum siap (%s); menunggu alembic upgrade head", status["status"])
        time.sleep(5)
    logger.info("Pelabelan mata aktif: meja=%s konfigurasi=%s", ",".join(settings.stations), cfg.version)
    processes: dict[str, multiprocessing.process.BaseProcess] = {}
    restarts = dict.fromkeys(settings.stations, 0)
    not_before = dict.fromkeys(settings.stations, 0.0)
    refined = float("-inf")
    while not stopping:
        for station in settings.stations:
            process = processes.get(station)
            if process is not None and process.is_alive():
                continue
            if process is not None:
                restarts[station] += 1
                not_before[station] = time.monotonic() + min(30, 2 * restarts[station])
                logger.error("Proses %s berhenti (exit %s); dimulai ulang", station, process.exitcode)
                del processes[station]
            if time.monotonic() >= not_before[station]:
                processes[station] = context.Process(
                    target=station_main, args=(station, stop, restarts[station]), name=f"label-{station}"
                )
                processes[station].start()
        if time.monotonic() - refined >= REFINE_S:
            refined = time.monotonic()
            try:
                with Session(get_engine(), expire_on_commit=False) as db:
                    refine_recent(db)
            except Exception:  # noqa: BLE001
                logger.exception("Gagal memasangkan SP-7")
        time.sleep(1)
    stop.set()
    for process in processes.values():
        process.join(timeout=15)
        if process.is_alive():
            process.terminate()
    return 0
