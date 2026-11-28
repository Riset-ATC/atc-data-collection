"""Pilih kamera per meja dari dashboard (C9; kamera atas 28/11).

Tiap meja punya dua pilihan: kamera wajah (path `meja1`) dan kamera atas (path `meja1_atas`).

Kamera tercolok di SERVER, sedangkan dashboard dibuka dari laptop lain, jadi daftar kamera dibaca
server (bukan `navigator.mediaDevices` di browser seperti multimodal):
- perangkat = symlink stabil di `/dev/v4l/by-path` (berdasarkan port USB fisik) yang berakhiran
  `-video-index0` (node capture; index lain biasanya metadata);
- nama dari `/sys/class/video4linux/videoN/name`.

Pilihan disimpan di `<ATC_DATA_DIR>/camera-devices.env` (ditulis user layanan `atc`) dan dibaca
`deploy/atc-camera.sh`, mengalahkan `/etc/atc/cameras.env`. Format/resolusi/FPS/bitrate tidak
dipilih dari dashboard (keputusan 21/11): tetap di `/etc/atc/cameras.env`.

Setelah disimpan, FFmpeg meja itu dihentikan; MediaMTX menyalakannya ulang (`runOnInitRestart`)
dengan perangkat baru. Perubahan ditolak selama shift merekam/menghentikan.
"""

from __future__ import annotations

import os
import re
import signal
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EventSource
from app.services.events import record_event
from app.services.hooks import recording_shift
from app.services.stations import sync_stations

_LINE = re.compile(r"^ATC_CAM_([A-Z0-9_]+)=(.*)$")
# Hanya path by-path yang wajar (tanpa spasi/kutip) yang ditulis ke file env.
_SAFE_PATH = re.compile(r"^/[A-Za-z0-9_./:+-]+$")


class CameraError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class CameraDevice:
    path: str  # /dev/v4l/by-path/...-video-index0 (disimpan)
    video_node: str  # /dev/videoN (bisa berubah setelah reboot; hanya informasi)
    name: str  # dari sysfs, mis. "OBSBOT Tiny 2"
    usb_port: str  # bagian by-path tanpa awalan/akhiran, mis. "pci-0000:00:14.0-usb-0:3:1.0"

    def as_dict(self) -> dict:
        return {"path": self.path, "video_node": self.video_node, "name": self.name, "usb_port": self.usb_port}


def list_devices(settings: Settings) -> list[CameraDevice]:
    """Kamera yang terdeteksi sekarang. Kosong bila folder by-path tidak ada (mis. Windows/dev)."""
    folder = settings.v4l_by_path_dir
    if not folder.is_dir():
        return []
    out = []
    seen: set[Path] = set()
    for link in sorted(folder.iterdir()):
        if not link.name.endswith("-video-index0"):
            continue
        try:
            target = link.resolve(strict=True)
        except OSError:
            continue  # symlink rusak (kamera baru dicabut)
        # udev baru membuat dua symlink per port (`...-usb-0:2:1.0` dan `...-usbv2-0:2:1.0`) ke node
        # yang sama. Satu kamera fisik = satu pilihan; urutan sort menyimpan nama lama (`usb-`) lebih dulu.
        if target in seen:
            continue
        seen.add(target)
        name_file = settings.sysfs_video_dir / target.name / "name"
        try:
            name = name_file.read_text(encoding="utf-8", errors="replace").strip() or target.name
        except OSError:
            name = target.name
        port = link.name.removesuffix("-video-index0")
        out.append(CameraDevice(path=str(folder / link.name), video_node=str(target), name=name, usb_port=port))
    return out


def read_assignments(settings: Settings) -> dict[str, str]:
    """{path kamera (meja1 / meja1_atas): perangkat} dari file pilihan dashboard."""
    path = settings.camera_devices_file
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line.strip())
        if m and m.group(2):
            out[m.group(1).lower()] = m.group(2)
    return out


def _write_assignments(settings: Settings, assignments: dict[str, str]) -> None:
    path = settings.camera_devices_file
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Ditulis dashboard admin (Sistem → Kamera per meja). Jangan diedit manual saat layanan berjalan.",
        *(f"ATC_CAM_{station.upper()}={device}" for station, device in sorted(assignments.items())),
    ]
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # atomik: atc-camera.sh tidak pernah membaca file setengah jadi


def camera_label(labels: dict[str, str], settings: Settings, path: str) -> str:
    """"Meja 1 · Wajah" / "Meja 1 · Atas"."""
    station, camera = settings.path_info(path)
    return f"{labels.get(station, station)} · {camera.capitalize()}"


def status(db: Session, settings: Settings) -> dict:
    labels = {s.name: s.label for s in sync_stations(db, settings.stations)}
    devices = list_devices(settings)
    assignments = read_assignments(settings)
    detected = {d.path for d in devices}
    shift = recording_shift(db)
    return {
        "supported": settings.v4l_by_path_dir.is_dir(),
        "devices": [d.as_dict() for d in devices],
        # Satu baris per kamera (`station` = path MediaMTX, nama lama dipertahankan untuk API).
        "stations": [
            {
                "station": path,
                "label": camera_label(labels, settings, path),
                "station_name": settings.path_info(path)[0],
                "camera": settings.path_info(path)[1],
                "device": assignments.get(path),
                "device_detected": assignments.get(path) in detected,
            }
            for path in settings.camera_paths
        ],
        "locked_by_shift": shift.shift_id if shift else None,
    }


def restart_station_capture(station: str, proc_dir: Path = Path("/proc")) -> int:
    """Hentikan FFmpeg/skrip kamera meja ini (milik user yang sama); MediaMTX menyalakannya ulang.

    Dicari dari cmdline: `atc-camera.sh <meja>` atau FFmpeg yang mem-publish ke `rtsp://…/<meja>`.
    Mengembalikan jumlah proses yang diberi SIGTERM. Di luar Linux (tanpa /proc) tidak melakukan apa-apa.
    """
    if not proc_dir.is_dir():
        return 0
    killed = 0
    for entry in proc_dir.iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        text = [a.decode("utf-8", "replace") for a in args if a]
        is_wrapper = any(a.endswith("atc-camera.sh") for a in text) and station in text
        is_ffmpeg = bool(text) and Path(text[0]).name == "ffmpeg" and any(a.endswith(f"/{station}") and a.startswith("rtsp://") for a in text)
        if is_wrapper or is_ffmpeg:
            try:
                os.kill(int(entry.name), signal.SIGTERM)
                killed += 1
            except (ProcessLookupError, PermissionError):
                pass
    return killed


def assign(db: Session, settings: Settings, station: str, device: str | None) -> dict:
    """`station` = path kamera (meja1 = wajah, meja1_atas = atas)."""
    stations = {s.name: s for s in sync_stations(db, settings.stations)}
    info = settings.path_info(station)
    if info is None or info[0] not in stations:
        raise CameraError(404, f"Kamera {station} tidak dikenal")
    labels = {name: s.label for name, s in stations.items()}
    shift = recording_shift(db)
    if shift is not None:
        raise CameraError(409, f"Shift {shift.shift_id} sedang merekam; kamera tidak bisa diganti sampai shift selesai")
    assignments = read_assignments(settings)
    if device:
        detected = {d.path for d in list_devices(settings)}
        if device not in detected or not _SAFE_PATH.fullmatch(device):
            raise CameraError(422, "Kamera tidak terdeteksi server. Muat ulang daftar kamera.")
        other = next((s for s, d in assignments.items() if d == device and s != station), None)
        if other:
            used_by = camera_label(labels, settings, other) if settings.path_info(other) else other
            raise CameraError(409, f"Kamera ini sudah dipakai {used_by}")
        assignments[station] = device
    else:
        assignments.pop(station, None)
    _write_assignments(settings, assignments)
    record_event(db, type="camera_assigned", source=EventSource.ADMIN, station_id=stations[info[0]].id,
                 payload={"station": info[0], "path": station, "camera": info[1], "device": device})
    db.commit()
    restarted = restart_station_capture(station)
    return {**status(db, settings), "restarted_processes": restarted}
