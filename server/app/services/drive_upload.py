"""Unggah hasil rekaman shift ke Google Drive lewat rclone (22/12).

Isi yang diunggah sama dengan ZIP rekaman (`recording_export.plan_export`): semua video shift dengan
struktur `<tanggal>_<label>/SesiN/MejaN/…`, manifest, file lain di folder rekaman shift, dan ekspor
Excel. Tujuan: folder Drive `ATC_DRIVE_FOLDER_ID`, di bawah subfolder bernama folder rekaman shift.

- Login Drive memakai remote rclone (`ATC_DRIVE_REMOTE`, bawaan `atcdrive`) di `ATC_RCLONE_CONFIG`
  (bawaan `<ATC_DATA_DIR>/rclone/rclone.conf`); token diperbarui rclone sendiri, jadi berkasnya harus
  bisa ditulis user layanan. Service account Google tidak bisa dipakai untuk Drive pribadi (tanpa kuota).
- Berjalan di latar belakang (satu upload pada satu waktu); progres dibaca dari log JSON rclone.
- Bisa diulang: rclone melewati file yang sudah ada dan identik, jadi upload yang terputus tinggal
  dijalankan lagi. Restart API menghentikan upload yang berjalan (tercatat sebagai terputus).
- Ditolak selama shift merekam (aturan yang sama dengan ZIP).
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.models import EventSource, SessionEvent
from app.services import recording_export
from app.services.events import record_event
from app.services.shifts import ShiftConflict, ShiftError
from app.timeutil import utc_now

logger = logging.getLogger(__name__)

EVENT_TYPES = ("drive_upload_started", "drive_upload_finished", "drive_upload_failed", "drive_upload_cancelled")
MAX_MESSAGES = 5


class DriveNotConfigured(ShiftError):
    status = 503


def folder_url(settings: Settings) -> str | None:
    return f"https://drive.google.com/drive/folders/{settings.drive_folder_id}" if settings.drive_folder_id else None


def config_problem(settings: Settings) -> str | None:
    """Alasan upload Drive belum bisa dipakai, atau None bila siap."""
    if not settings.drive_folder_id:
        return "ATC_DRIVE_FOLDER_ID belum diisi di /etc/atc/atc.env"
    if shutil.which(settings.rclone_bin) is None and not Path(settings.rclone_bin).is_file():
        return f"rclone tidak ditemukan ({settings.rclone_bin}); jalankan deploy/update.sh untuk memasangnya"
    if not settings.resolved_rclone_config.is_file():
        return f"Akun Google belum dihubungkan: {settings.resolved_rclone_config} belum ada (lihat docs/deploy_fedora.md)"
    return None


def _rclone_base(settings: Settings) -> list[str]:
    """Perintah dasar rclone (diganti di test)."""
    return [settings.rclone_bin]


@dataclass
class Job:
    shift_id: str
    folder: str
    total_files: int
    planned_bytes: int
    started_at: datetime = field(default_factory=utc_now)
    state: str = "running"  # running | done | failed | cancelled
    phase: str = "video"
    bytes: int = 0
    total_bytes: int = 0
    transfers: int = 0
    total_transfers: int = 0
    checks: int = 0
    speed: float = 0.0
    eta: float | None = None
    errors: int = 0
    messages: list[str] = field(default_factory=list)
    finished_at: datetime | None = None
    cancel_requested: bool = False
    # Jumlah dari tahap yang sudah selesai (statistik rclone dimulai dari nol tiap tahap)
    done_bytes: int = 0
    done_transfers: int = 0
    done_checks: int = 0
    process: subprocess.Popen | None = None

    def public(self) -> dict:
        return {
            "shift_id": self.shift_id,
            "folder": self.folder,
            "state": self.state,
            "phase": self.phase,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "total_files": self.total_files,
            "planned_bytes": self.planned_bytes,
            "bytes": self.bytes,
            "total_bytes": self.total_bytes,
            "transfers": self.transfers,
            "total_transfers": self.total_transfers,
            "checks": self.checks,
            "speed": self.speed,
            "eta": self.eta,
            "errors": self.errors,
            "messages": list(self.messages),
            # Total semua tahap (video + Excel): file baru diunggah, file yang sudah ada dilewati
            "uploaded_files": self.done_transfers + self.transfers,
            "skipped_files": self.done_checks + self.checks,
            "uploaded_bytes": self.done_bytes + self.bytes,
        }

    def next_phase(self, phase: str) -> None:
        """Tutup statistik tahap sebelumnya ke total, lalu mulai tahap baru dari nol."""
        self.done_bytes += self.bytes
        self.done_transfers += self.transfers
        self.done_checks += self.checks
        self.bytes = self.total_bytes = self.transfers = self.total_transfers = self.checks = 0
        self.speed, self.eta = 0.0, None
        self.phase = phase

    def feed(self, line: str) -> None:
        """Satu baris log JSON rclone → progres / pesan error."""
        try:
            entry = json.loads(line)
        except ValueError:
            return
        if not isinstance(entry, dict):
            return
        stats = entry.get("stats")
        if isinstance(stats, dict):
            self.bytes = int(stats.get("bytes") or 0)
            self.total_bytes = int(stats.get("totalBytes") or 0)
            self.transfers = int(stats.get("transfers") or 0)
            self.total_transfers = int(stats.get("totalTransfers") or 0)
            self.checks = int(stats.get("checks") or 0)
            self.speed = float(stats.get("speed") or 0.0)
            self.eta = stats.get("eta")
            self.errors = int(stats.get("errors") or 0)
            if stats.get("lastError"):
                self._message(str(stats["lastError"]))
        elif entry.get("level") in ("error", "critical"):
            self._message(str(entry.get("msg", "")).strip())

    def _message(self, text: str) -> None:
        if text and text not in self.messages:
            self.messages.append(text[:300])
            del self.messages[:-MAX_MESSAGES]


class DriveUploads:
    """Satu upload pada satu waktu; status upload terakhir per shift disimpan di memori."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}

    def job(self, shift_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(shift_id)

    def running(self) -> Job | None:
        with self._lock:
            return next((j for j in self._jobs.values() if j.state == "running"), None)

    def start(self, shift_id: str) -> Job:
        settings = get_settings()
        problem = config_problem(settings)
        if problem:
            raise DriveNotConfigured(f"Upload Google Drive belum siap: {problem}")
        with Session(get_engine(), expire_on_commit=False) as db:
            plan = recording_export.plan_export(db, settings, shift_id)  # 409 saat merekam, 404 tanpa file
            with self._lock:
                busy = next((j for j in self._jobs.values() if j.state == "running"), None)
                if busy is not None:
                    raise ShiftConflict(f"Masih ada upload ke Drive yang berjalan (shift {busy.shift_id})")
                top = plan.extra[0][0].split("/", 1)[0] if plan.extra else plan.files[0].arcname.split("/", 1)[0]
                job = Job(shift_id=shift_id, folder=top, total_files=len(plan.files) + len(plan.extra),
                          planned_bytes=plan.total_bytes)
                self._jobs[shift_id] = job
            record_event(db, type="drive_upload_started", source=EventSource.ADMIN, shift_id=shift_id,
                         payload={"folder": top, "files": job.total_files, "bytes": plan.total_bytes,
                                  "drive_folder_id": settings.drive_folder_id})
            db.commit()
        threading.Thread(target=self._run, args=(job, plan, settings), name=f"drive-{shift_id}", daemon=True).start()
        return job

    def cancel(self, shift_id: str) -> Job | None:
        job = self.job(shift_id)
        if job is None or job.state != "running":
            return job
        job.cancel_requested = True
        if job.process is not None and job.process.poll() is None:
            job.process.terminate()
        return job

    # ---- Proses latar ----------------------------------------------------------------

    def _run(self, job: Job, plan: recording_export.ExportPlan, settings: Settings) -> None:
        staging = settings.data_dir / "drive-upload" / job.shift_id
        try:
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True, exist_ok=True)
            videos = staging / "files.txt"
            videos.write_text("".join(f"{f.arcname}\n" for f in plan.files), encoding="utf-8")
            extra_root = staging / "extra"
            extra_list = staging / "extra.txt"
            for name, data in plan.extra:
                target = extra_root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            extra_list.write_text("".join(f"{name}\n" for name, _ in plan.extra), encoding="utf-8")
            phases = [("video", settings.resolved_recordings_dir, videos)]
            if plan.extra:
                phases.append(("excel", extra_root, extra_list))
            for i, (phase, source, listing) in enumerate(phases):
                if i:
                    job.next_phase(phase)
                code = self._rclone(job, settings, source, listing)
                if job.cancel_requested:
                    job.state = "cancelled"
                    break
                if code != 0:
                    job.state = "failed"
                    if not job.messages:
                        job._message(f"rclone berhenti dengan kode {code}")
                    break
            else:
                job.state = "done"
        except Exception as exc:  # noqa: BLE001 - dilaporkan ke dashboard, tidak menjatuhkan API
            logger.exception("Upload Drive shift %s gagal", job.shift_id)
            job.state = "failed"
            job._message(f"{type(exc).__name__}: {exc}")
        finally:
            job.finished_at = utc_now()
            job.process = None
            shutil.rmtree(staging, ignore_errors=True)
            self._record_end(job)

    def _rclone(self, job: Job, settings: Settings, source: Path, listing: Path) -> int:
        cmd = [
            *_rclone_base(settings), "copy", str(source), f"{settings.drive_remote}:",
            "--files-from", str(listing),
            "--drive-root-folder-id", settings.drive_folder_id,
            "--config", str(settings.resolved_rclone_config),
            "--use-json-log", "--stats", "2s", "--stats-log-level", "NOTICE",
            "--transfers", str(settings.drive_transfers), "--drive-chunk-size", "32M",
            "--retries", "5", "--low-level-retries", "20",
        ]
        if settings.drive_bwlimit:
            cmd += ["--bwlimit", settings.drive_bwlimit]
        job.process = subprocess.Popen(  # noqa: S603 - perintah dari konfigurasi server, bukan input pengguna
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        assert job.process.stderr is not None
        for line in job.process.stderr:
            job.feed(line)
        return job.process.wait()

    @staticmethod
    def _record_end(job: Job) -> None:
        kind = {"done": "drive_upload_finished", "cancelled": "drive_upload_cancelled"}.get(job.state, "drive_upload_failed")
        try:
            with Session(get_engine()) as db:
                record_event(db, type=kind, source=EventSource.SYSTEM, shift_id=job.shift_id, payload={
                    "folder": job.folder, "transfers": job.done_transfers + job.transfers,
                    "checks": job.done_checks + job.checks, "bytes": job.done_bytes + job.bytes,
                    "errors": job.errors, "messages": job.messages,
                    "duration_s": round((job.finished_at - job.started_at).total_seconds(), 1) if job.finished_at else None,
                })
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Event akhir upload Drive shift %s tidak tercatat", job.shift_id)


uploads = DriveUploads()


def status(shift_id: str) -> dict:
    settings = get_settings()
    job = uploads.job(shift_id)
    with Session(get_engine()) as db:
        last = db.scalars(
            select(SessionEvent)
            .where(SessionEvent.shift_id == shift_id, SessionEvent.type.in_(EVENT_TYPES))
            .order_by(SessionEvent.id.desc())
        ).first()
        last_public = None if last is None else {
            "type": last.type, "at": last.server_ts.isoformat(), "payload": last.payload,
            # Mulai tercatat tetapi tidak ada upload di memori: API sempat restart di tengah upload
            "interrupted": last.type == "drive_upload_started" and (job is None or job.state != "running"),
        }
    return {
        "configured": config_problem(settings) is None,
        "reason": config_problem(settings),
        "folder_url": folder_url(settings),
        "job": job.public() if job else None,
        "last": last_public,
    }
