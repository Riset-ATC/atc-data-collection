"""Pilihan kamera dan mikrofon per meja dari dashboard.

Kamera bawaan laptop maupun USB:
- Linux: `/dev/v4l/by-path` (node `-video-index0`), nama dari sysfs, mikrofon dari `/proc/asound`.
- Windows: perangkat DirectShow yang dilaporkan FFmpeg.
- Khusus uji (ATC_REMOTE_CAMERA): "Kamera jarak jauh" `remote:jauh1`, video yang dikirim laptop lewat SSH.

Pilihan disimpan di `<ATC_DATA_DIR>/camera-devices.env`, dibaca `deploy/atc-camera.sh` (Linux)
atau `app/camera_capture.py` (Windows). Setelah disimpan, FFmpeg meja itu dijalankan ulang.
Perubahan ditolak selama shift merekam.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import CAMERA_FACE, REPO_ROOT, Settings
from app.models import EventSource
from app.services.events import record_event
from app.services.hooks import recording_shift
from app.services.stations import sync_stations

_LINE = re.compile(r"^ATC_(CAM|MIC)_([A-Z0-9_]+)=(.*)$")
# File env di-`source` oleh bash di Linux: hanya nilai tanpa spasi/kutip/karakter shell yang ditulis.
_SAFE_PATH = re.compile(r"^/[A-Za-z0-9_./:+-]+$")
_SAFE_ALSA = re.compile(r"^plughw:CARD=[A-Za-z0-9_]+,DEV=\d+$")
REMOTE_PREFIX = "remote:"  # perangkat kamera jarak jauh: remote:<path penerima>, mis. remote:jauh1
# Keluaran `ffmpeg -list_devices true -f dshow -i dummy`
_DSHOW_DEVICE = re.compile(r'\]\s+"(?P<name>.+)" \((?P<kinds>[a-z, ]+)\)\s*$')
_DSHOW_ALT = re.compile(r'Alternative name "(?P<id>.+)"\s*$')
MIC_OFF = "off"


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


@dataclass
class MicDevice:
    id: str  # plughw:CARD=...,DEV=n (Linux) atau nama alternatif DirectShow (Windows)
    name: str

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name}


def backend(settings: Settings) -> str:
    """`v4l` atau `dshow`."""
    if settings.camera_backend != "auto":
        return settings.camera_backend
    if sys.platform == "win32" and not settings.v4l_by_path_dir.is_dir():
        return "dshow"
    return "v4l"


def find_ffmpeg(settings: Settings) -> str | None:
    bundled = REPO_ROOT / "bin" / "ffmpeg" / "ffmpeg.exe"
    return shutil.which(settings.ffmpeg_bin) or (str(bundled) if bundled.is_file() else None)


def parse_dshow(output: str) -> list[tuple[str, str, set[str]]]:
    """(nama, nama alternatif, jenis). Kamera virtual yang tidak aktif berjenis `none`."""
    out: list[tuple[str, str, set[str]]] = []
    pending: tuple[str, set[str]] | None = None
    for line in output.splitlines():
        if alt := _DSHOW_ALT.search(line):
            if pending:
                out.append((pending[0], alt["id"], pending[1]))
            pending = None
        elif device := _DSHOW_DEVICE.search(line):
            pending = device["name"], {k.strip() for k in device["kinds"].split(",")}
    return out


def _dshow_devices(settings: Settings) -> list[tuple[str, str, set[str]]]:
    ffmpeg = find_ffmpeg(settings)
    if ffmpeg is None:
        return []
    try:
        # Hanya enumerasi: kamera tidak dinyalakan. FFmpeg menulis daftar ke stderr lalu keluar dengan error.
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return parse_dshow(result.stderr.decode("utf-8", "replace"))


def _windows_cameras(found: list[tuple[str, str, set[str]]]) -> list[CameraDevice]:
    cameras = [(name, device_id) for name, device_id, kinds in found if "video" in kinds]
    names = [name for name, _ in cameras]
    out = []
    for name, device_id in cameras:
        # Dua kamera bernama sama dibedakan dari bagian instance (mengikuti port USB)
        parts = device_id.split("#")
        port = parts[2] if names.count(name) > 1 and len(parts) > 2 else ""
        out.append(CameraDevice(path=device_id, video_node="", name=name, usb_port=port))
    return out


def _windows_mics(found: list[tuple[str, str, set[str]]]) -> list[MicDevice]:
    return [MicDevice(id=device_id, name=name) for name, device_id, kinds in found if "audio" in kinds]


def _alsa_mics(proc_dir: Path) -> list[MicDevice]:
    """Perangkat capture ALSA. Nama kartu (bukan nomor) dipakai agar tahan reboot."""
    try:
        lines = (proc_dir / "pcm").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:  # "00-06: DMIC (*) : : capture 1"
        match = re.match(r"^(\d+)-(\d+):\s*(.*?)\s*:.*\bcapture\b", line)
        if not match:
            continue
        card, device, name = int(match[1]), int(match[2]), match[3]
        try:
            card_id = (proc_dir / f"card{card}" / "id").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        out.append(MicDevice(id=f"plughw:CARD={card_id},DEV={device}", name=f"{card_id} · {name}"))
    return out


def detect(settings: Settings) -> tuple[list[CameraDevice], list[MicDevice]]:
    """Kamera dan mikrofon yang tersambung sekarang (ditambah kamera jarak jauh bila diaktifkan)."""
    if backend(settings) == "dshow":
        found = _dshow_devices(settings)
        return _windows_cameras(found), _windows_mics(found)
    return _v4l_devices(settings) + _remote_devices(settings), _alsa_mics(settings.proc_asound_dir)


def _remote_devices(settings: Settings) -> list[CameraDevice]:
    """Selalu terdaftar selama ATC_REMOTE_CAMERA aktif; bila laptop belum mengirim, gambarnya kosong."""
    return [
        CameraDevice(path=f"{REMOTE_PREFIX}{path}", video_node="", name=f"Kamera jarak jauh {i}", usb_port="")
        for i, path in enumerate(settings.remote_paths, start=1)
    ]


def _safe_device(settings: Settings, device: str) -> bool:
    """Nilai yang aman ditulis ke file yang di-`source` bash."""
    if device.startswith(REMOTE_PREFIX):
        return device.removeprefix(REMOTE_PREFIX) in settings.remote_paths
    return bool(_SAFE_PATH.fullmatch(device))


def list_devices(settings: Settings) -> list[CameraDevice]:
    return detect(settings)[0]


def auto_mic(camera: CameraDevice, cameras: list[CameraDevice], mics: list[MicDevice]) -> MicDevice | None:
    """Mic otomatis di Windows: yang bernama sama dengan kamera, atau satu-satunya pasangan (laptop)."""
    named = [m for m in mics if camera.name.lower() in m.name.lower()]
    if len(named) == 1:
        return named[0]
    return mics[0] if len(cameras) == 1 and len(mics) == 1 else None


def _v4l_devices(settings: Settings) -> list[CameraDevice]:
    """Kosong bila folder by-path tidak ada."""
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


def read_assignments(settings: Settings, kind: str = "CAM") -> dict[str, str]:
    """{path kamera (meja1 / meja1_atas): perangkat} dari file pilihan dashboard. `kind` = CAM atau MIC."""
    path = settings.camera_devices_file
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _LINE.match(line.strip())
        if m and m.group(1) == kind and m.group(3):
            out[m.group(2).lower()] = m.group(3)
    return out


def _write_assignments(settings: Settings, assignments: dict[str, str], mics: dict[str, str]) -> None:
    path = settings.camera_devices_file
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Ditulis dashboard admin (Rekaman → pilihan kamera di kartu meja). Jangan diedit manual saat layanan berjalan.",
        *(f"ATC_CAM_{station.upper()}={device}" for station, device in sorted(assignments.items())),
        *(f"ATC_MIC_{station.upper()}={mic}" for station, mic in sorted(mics.items())),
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
    devices, mics = detect(settings)
    assignments = read_assignments(settings)
    mic_choices = read_assignments(settings, "MIC")
    detected = {d.path: d for d in devices}
    shift = recording_shift(db)
    kind = backend(settings)
    supported = find_ffmpeg(settings) is not None if kind == "dshow" else settings.v4l_by_path_dir.is_dir()

    def mic_auto(path: str) -> str | None:
        """Nama mic yang dipakai bila "otomatis"; hanya bisa ditentukan di sini untuk Windows."""
        camera = detected.get(assignments.get(path))
        found = auto_mic(camera, devices, mics) if kind == "dshow" and camera else None
        return found.name if found else None

    return {
        "supported": supported,
        "backend": kind,
        "reason": "FFmpeg tidak ditemukan (ATC_FFMPEG_BIN): kamera tidak bisa dideteksi"
        if kind == "dshow" and not supported else None,
        "devices": [d.as_dict() for d in devices],
        "mics": [m.as_dict() for m in mics],
        # Satu baris per kamera (`station` = path MediaMTX, nama lama dipertahankan untuk API).
        "stations": [
            {
                "station": path,
                "label": camera_label(labels, settings, path),
                "station_name": settings.path_info(path)[0],
                "camera": settings.path_info(path)[1],
                "device": assignments.get(path),
                "device_detected": assignments.get(path) in detected,
                "mic": mic_choices.get(path),  # null = otomatis, "off" = tanpa audio
                "mic_detected": mic_choices.get(path) in (None, MIC_OFF) or any(m.id == mic_choices[path] for m in mics),
                "mic_auto": mic_auto(path),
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


KEEP = object()  # pilihan mic tidak diubah


def assign(db: Session, settings: Settings, station: str, device: str | None, mic: object = KEEP) -> dict:
    """`station` = path kamera (meja1 = wajah, meja1_atas = atas). `mic`: None = otomatis, "off", atau id."""
    stations = {s.name: s for s in sync_stations(db, settings.stations)}
    info = settings.path_info(station)
    if info is None or info[0] not in stations:
        raise CameraError(404, f"Kamera {station} tidak dikenal")
    labels = {name: s.label for name, s in stations.items()}
    shift = recording_shift(db)
    if shift is not None:
        raise CameraError(409, f"Shift {shift.shift_id} sedang merekam; kamera tidak bisa diganti sampai shift selesai")
    assignments = read_assignments(settings)
    mic_choices = read_assignments(settings, "MIC")
    devices, mics = detect(settings)
    windows = backend(settings) == "dshow"
    if mic is not KEEP:
        if mic and info[1] != CAMERA_FACE:
            raise CameraError(422, "Kamera atas direkam tanpa audio")
        if mic and mic != MIC_OFF:
            if mic not in {m.id for m in mics} or not (windows or _SAFE_ALSA.fullmatch(mic)):
                raise CameraError(422, "Mikrofon tidak terdeteksi server. Muat ulang daftar.")
            other = next((s for s, chosen in mic_choices.items() if chosen == mic and s != station), None)
            if other:
                used_by = camera_label(labels, settings, other) if settings.path_info(other) else other
                raise CameraError(409, f"Mikrofon ini sudah dipakai {used_by}")
        if mic:
            mic_choices[station] = mic
        else:
            mic_choices.pop(station, None)
    if device:
        # Windows tidak men-`source` file ini, jadi nama DirectShow cukup dicocokkan dengan yang terdeteksi
        if device not in {d.path for d in devices} or not (windows or _safe_device(settings, device)):
            raise CameraError(422, "Kamera tidak terdeteksi server. Muat ulang daftar kamera.")
        other = next((s for s, d in assignments.items() if d == device and s != station), None)
        if other:
            used_by = camera_label(labels, settings, other) if settings.path_info(other) else other
            raise CameraError(409, f"Kamera ini sudah dipakai {used_by}")
        assignments[station] = device
    else:
        assignments.pop(station, None)
    _write_assignments(settings, assignments, mic_choices)
    record_event(db, type="camera_assigned", source=EventSource.ADMIN, station_id=stations[info[0]].id,
                 payload={"station": info[0], "path": station, "camera": info[1], "device": device,
                          "mic": mic_choices.get(station)})
    db.commit()
    restarted = restart_station_capture(station)
    return {**status(db, settings), "restarted_processes": restarted}
