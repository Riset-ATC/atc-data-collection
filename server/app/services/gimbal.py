"""Gimbal kamera (OBSBOT Tiny, Tiny 2 Lite, ...) lewat kontrol UVC standar, dengan `v4l2-ctl`.

- Konsol: geser pan/tilt/zoom dari dashboard. Ditolak selama shift merekam, agar sudut kamera tidak
  berubah tanpa sengaja di tengah shift.
- Posisi tersimpan per path kamera (`meja1`, `meja1_atas`, ...) di `<ATC_DATA_DIR>/gimbal-presets.json`,
  bersama nama kamera saat disimpan.
- Pemulihan: setiap kali stream kamera tersedia (server menyala, kamera dicolok ulang, FFmpeg
  dijalankan ulang), posisi tersimpan dipasang lagi setelah gimbal selesai kalibrasi sendiri, lalu
  dipasang sekali lagi untuk berjaga bila kalibrasi belum selesai. Dilewati bila kamera di port itu
  bukan kamera yang dulu disimpan (kabel tertukar). Tombol "Kembalikan" boleh dipakai saat merekam.

Satuan UVC: pan/tilt dalam detik busur (3600 = 1°), zoom 0–100. API memakai derajat.
Hanya Linux (V4L2); di Windows status melaporkan tidak didukung.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EventSource
from app.services import cameras
from app.services.events import record_event
from app.services.hooks import recording_shift
from app.services.stations import sync_stations

logger = logging.getLogger(__name__)

ARCSEC_PER_DEG = 3600
CONTROLS = ("pan_absolute", "tilt_absolute", "zoom_absolute")
# "  pan_absolute 0x009a0908 (int)    : min=-468000 max=468000 step=3600 default=0 value=-9180 flags=..."
_CTRL = re.compile(
    r"^\s*(?P<name>\w+)\s+0x[0-9a-f]+\s+\(int\)\s*:\s*min=(?P<min>-?\d+)\s+max=(?P<max>-?\d+)"
    r"\s+step=(?P<step>\d+)\s+default=(?P<default>-?\d+)\s+value=(?P<value>-?\d+)",
    re.IGNORECASE,
)
_CARD = re.compile(r"^\s*Card type\s*:\s*(?P<name>.+?)\s*$", re.MULTILINE)
_TIMEOUT_S = 5

_lock = threading.Lock()  # satu perintah gimbal sekaligus; file preset ditulis bergantian
_restore_tokens: dict[str, int] = {}  # pemulihan otomatis terbaru per path; yang lama dibatalkan


class GimbalError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Control:
    min: int
    max: int
    step: int
    default: int
    value: int

    def clamp(self, raw: float) -> int:
        """Bulatkan ke kelipatan step dari min, lalu batasi ke rentang kamera."""
        step = self.step or 1
        snapped = self.min + round((raw - self.min) / step) * step
        return int(max(self.min, min(self.max, snapped)))


@dataclass
class Probe:
    name: str
    controls: dict[str, Control]

    @property
    def has_gimbal(self) -> bool:
        return "pan_absolute" in self.controls and "tilt_absolute" in self.controls


def _v4l2ctl_base(settings: Settings) -> list[str]:
    """Diganti di tes dengan v4l2-ctl tiruan."""
    return [settings.v4l2ctl_bin]


def _run(settings: Settings, args: list[str]) -> str:
    try:
        result = subprocess.run(
            [*_v4l2ctl_base(settings), *args], capture_output=True, timeout=_TIMEOUT_S, stdin=subprocess.DEVNULL
        )
    except FileNotFoundError as exc:
        raise GimbalError(503, "v4l2-ctl tidak terpasang di server (paket v4l-utils)") from exc
    except subprocess.TimeoutExpired as exc:
        raise GimbalError(504, "Kamera tidak menjawab perintah gimbal") from exc
    out = result.stdout.decode("utf-8", "replace")
    err = result.stderr.decode("utf-8", "replace").strip()
    if result.returncode != 0 or "failed" in err.lower():
        raise GimbalError(502, f"Perintah gimbal gagal: {err or out.strip() or result.returncode}")
    return out


def parse_probe(output: str) -> Probe:
    controls = {}
    for line in output.splitlines():
        m = _CTRL.match(line)
        if m and m["name"] in CONTROLS:
            controls[m["name"]] = Control(*(int(m[k]) for k in ("min", "max", "step", "default", "value")))
    card = _CARD.search(output)
    # uvcvideo menulis "<produk>: <nama antarmuka>", mis. "OBSBOT Tiny 2 Lite: OBSBOT Tiny"
    name = card["name"].split(": ", 1)[0].strip() if card else ""
    return Probe(name=name, controls=controls)


def probe(settings: Settings, device: str) -> Probe:
    return parse_probe(_run(settings, ["-d", device, "--info", "--list-ctrls"]))


def _set(settings: Settings, device: str, values: dict[str, int]) -> None:
    if values:
        _run(settings, ["-d", device, "-c", ",".join(f"{k}={v}" for k, v in values.items())])


def _degrees(probe_: Probe) -> dict:
    c = probe_.controls
    return {
        "pan_deg": c["pan_absolute"].value / ARCSEC_PER_DEG,
        "tilt_deg": c["tilt_absolute"].value / ARCSEC_PER_DEG,
        "zoom": c["zoom_absolute"].value if "zoom_absolute" in c else None,
    }


def _limits(probe_: Probe) -> dict:
    c = probe_.controls

    def deg(name: str) -> dict:
        x = c[name]
        return {"min": x.min / ARCSEC_PER_DEG, "max": x.max / ARCSEC_PER_DEG, "step": x.step / ARCSEC_PER_DEG}

    out = {"pan": deg("pan_absolute"), "tilt": deg("tilt_absolute"), "zoom": None}
    if "zoom_absolute" in c:
        z = c["zoom_absolute"]
        out["zoom"] = {"min": z.min, "max": z.max, "step": z.step}
    return out


# ---- Posisi tersimpan -----------------------------------------------------------------------------


def presets_file(settings: Settings) -> Path:
    return settings.data_dir / "gimbal-presets.json"


def read_presets(settings: Settings) -> dict[str, dict]:
    path = presets_file(settings)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_presets(settings: Settings, presets: dict[str, dict]) -> None:
    path = presets_file(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(presets, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _preset_values(preset: dict, probe_: Probe) -> dict[str, int]:
    c = probe_.controls
    values = {
        "pan_absolute": c["pan_absolute"].clamp(preset["pan_deg"] * ARCSEC_PER_DEG),
        "tilt_absolute": c["tilt_absolute"].clamp(preset["tilt_deg"] * ARCSEC_PER_DEG),
    }
    if "zoom_absolute" in c and preset.get("zoom") is not None:
        values["zoom_absolute"] = c["zoom_absolute"].clamp(preset["zoom"])
    return values


# ---- Status dan aksi dashboard --------------------------------------------------------------------


def supported(settings: Settings) -> bool:
    return cameras.backend(settings) == "v4l"


def station_id(db: Session, settings: Settings, path: str) -> int:
    info = settings.path_info(path)
    if info is None:
        raise GimbalError(404, f"Kamera {path} tidak dikenal")
    stations = {s.name: s for s in sync_stations(db, settings.stations)}
    if info[0] not in stations:
        raise GimbalError(404, f"Kamera {path} tidak dikenal")
    return stations[info[0]].id


def _device(settings: Settings, path: str) -> str:
    device = cameras.read_assignments(settings).get(path)
    if not device or device.startswith(cameras.REMOTE_PREFIX):
        raise GimbalError(409, "Belum ada kamera USB yang dipilih untuk posisi ini")
    if not Path(device).exists():
        raise GimbalError(409, "Kamera tidak terdeteksi (tercabut?)")
    return device


def _probe_gimbal(settings: Settings, device: str) -> Probe:
    found = probe(settings, device)
    if not found.has_gimbal:
        raise GimbalError(409, f"Kamera {found.name or device} tidak punya gimbal yang bisa diatur")
    return found


def camera_state(settings: Settings, path: str) -> dict:
    """Satu kamera: gimbal ada atau tidak, posisi sekarang, batas, dan posisi tersimpan."""
    preset = read_presets(settings).get(path)
    # `supported` ikut di setiap respons satu kamera (GET maupun hasil aksi): dashboard menyembunyikan
    # panel bila nilainya tidak true, jadi kolom yang hilang membuat panel berkedip setelah tiap tombol.
    out: dict = {"path": path, "supported": supported(settings), "available": False, "reason": None, "name": None,
                 "position": None, "limits": None, "preset": preset}
    try:
        device = _device(settings, path)
        found = probe(settings, device)
    except GimbalError as exc:
        out["reason"] = exc.message
        return out
    out["name"] = found.name or None
    if not found.has_gimbal:
        out["reason"] = "Kamera ini tidak punya gimbal"
        return out
    out.update(available=True, position=_degrees(found), limits=_limits(found))
    if preset and preset.get("camera_name") and found.name and preset["camera_name"] != found.name:
        out["reason"] = (f"Posisi tersimpan milik {preset['camera_name']}, sedangkan kamera di port ini {found.name}. "
                         "Kabel tertukar? Posisi tidak dipulihkan otomatis.")
    return out


def status(db: Session, settings: Settings) -> dict:
    shift = recording_shift(db)
    base = {"supported": supported(settings), "locked_by_shift": shift.shift_id if shift else None}
    if not base["supported"]:
        return {**base, "reason": "Pengaturan gimbal hanya tersedia di server Linux", "cameras": []}
    return {**base, "reason": None, "cameras": [camera_state(settings, p) for p in settings.camera_paths]}


def move(db: Session, settings: Settings, path: str, *, pan_deg: float | None = None,
         tilt_deg: float | None = None, zoom: float | None = None, relative: bool = False,
         record: bool = True) -> dict:
    """Geser gimbal (absolut, atau relatif terhadap posisi sekarang). Ditolak saat shift merekam.

    Tombol yang ditahan di dashboard mengirim langkah berulang dengan `record=False`, lalu satu
    permintaan tanpa nilai (hanya `record=True`) saat dilepas: satu event berisi posisi akhir per tekanan.
    """
    if not supported(settings):
        raise GimbalError(409, "Pengaturan gimbal hanya tersedia di server Linux")
    st_id = station_id(db, settings, path)
    shift = recording_shift(db)
    if shift is not None:
        raise GimbalError(409, f"Shift {shift.shift_id} sedang merekam: gimbal hanya bisa dikembalikan ke posisi tersimpan")
    with _lock:
        device = _device(settings, path)
        found = _probe_gimbal(settings, device)
        c = found.controls
        values: dict[str, int] = {}
        for name, requested, scale in (("pan_absolute", pan_deg, ARCSEC_PER_DEG),
                                       ("tilt_absolute", tilt_deg, ARCSEC_PER_DEG),
                                       ("zoom_absolute", zoom, 1)):
            if requested is None or name not in c:
                continue
            raw = requested * scale + (c[name].value if relative else 0)
            values[name] = c[name].clamp(raw)
        _set(settings, device, values)
        after = _probe_gimbal(settings, device)
    if record:
        record_event(db, type="gimbal_moved", source=EventSource.ADMIN, station_id=st_id,
                     payload={"path": path, "camera_name": after.name, "relative": relative, **_degrees(after)})
        db.commit()
    return camera_state(settings, path)


def center(db: Session, settings: Settings, path: str) -> dict:
    return move(db, settings, path, pan_deg=0, tilt_deg=0)


def save_preset(db: Session, settings: Settings, path: str) -> dict:
    """Simpan posisi sekarang sebagai posisi tetap kamera ini. Boleh saat merekam (tidak menggerakkan)."""
    if not supported(settings):
        raise GimbalError(409, "Pengaturan gimbal hanya tersedia di server Linux")
    st_id = station_id(db, settings, path)
    shift = recording_shift(db)
    with _lock:
        found = _probe_gimbal(settings, _device(settings, path))
        preset = {**_degrees(found), "camera_name": found.name or None,
                  "saved_at": datetime.now(UTC).isoformat(timespec="seconds")}
        presets = read_presets(settings)
        presets[path] = preset
        _write_presets(settings, presets)
    record_event(db, type="gimbal_preset_saved", source=EventSource.ADMIN, station_id=st_id,
                 shift_id=shift.shift_id if shift else None, payload={"path": path, **preset})
    db.commit()
    return camera_state(settings, path)


def clear_preset(db: Session, settings: Settings, path: str) -> dict:
    st_id = station_id(db, settings, path)
    with _lock:
        presets = read_presets(settings)
        removed = presets.pop(path, None)
        if removed is not None:
            _write_presets(settings, presets)
    if removed is not None:
        shift = recording_shift(db)
        record_event(db, type="gimbal_preset_cleared", source=EventSource.ADMIN, station_id=st_id,
                     shift_id=shift.shift_id if shift else None, payload={"path": path})
        db.commit()
    return camera_state(settings, path)


def restore(db: Session, settings: Settings, path: str, *, reason: str = "manual",
            source: EventSource = EventSource.ADMIN) -> dict:
    """Pasang posisi tersimpan. Boleh saat merekam. Kamera lain di port itu (kabel tertukar) → 409."""
    if not supported(settings):
        raise GimbalError(409, "Pengaturan gimbal hanya tersedia di server Linux")
    st_id = station_id(db, settings, path)
    preset = read_presets(settings).get(path)
    if preset is None:
        raise GimbalError(404, "Belum ada posisi tersimpan untuk kamera ini")
    with _lock:
        device = _device(settings, path)
        found = _probe_gimbal(settings, device)
        saved_name = preset.get("camera_name")
        if saved_name and found.name and saved_name != found.name:
            raise GimbalError(409, f"Kamera di port ini {found.name}, bukan {saved_name} yang posisinya disimpan")
        _set(settings, device, _preset_values(preset, found))
        after = _probe_gimbal(settings, device)
    shift = recording_shift(db)
    record_event(db, type="gimbal_restored", source=source, station_id=st_id,
                 shift_id=shift.shift_id if shift else None,
                 payload={"path": path, "reason": reason, "camera_name": after.name, **_degrees(after)})
    db.commit()
    return camera_state(settings, path)


# ---- Pemulihan otomatis saat kamera tersambung ----------------------------------------------------


def schedule_restore(settings: Settings, path: str, engine_factory) -> bool:  # noqa: ANN001
    """Dipanggil saat stream `path` tersedia. Tanpa posisi tersimpan: tidak melakukan apa-apa.

    Gimbal OBSBOT berkalibrasi sendiri beberapa detik setelah mendapat daya, jadi posisi dipasang
    setelah `gimbal_restore_delay_s`, lalu sekali lagi `gimbal_restore_retry_s` kemudian.
    """
    if not supported(settings) or path not in read_presets(settings):
        return False
    with _lock:
        token = _restore_tokens.get(path, 0) + 1
        _restore_tokens[path] = token
    delays = [settings.gimbal_restore_delay_s]
    if settings.gimbal_restore_retry_s > 0:
        delays.append(settings.gimbal_restore_retry_s)
    thread = threading.Thread(target=_auto_restore, args=(settings, path, token, delays, engine_factory),
                              name=f"gimbal-restore-{path}", daemon=True)
    thread.start()
    return True


def _auto_restore(settings: Settings, path: str, token: int, delays: list[float], engine_factory) -> None:  # noqa: ANN001
    for attempt, delay in enumerate(delays, start=1):
        time.sleep(delay)
        if _restore_tokens.get(path) != token:
            return  # stream tersambung ulang lagi: pemulihan yang lebih baru mengambil alih
        with Session(engine_factory(), expire_on_commit=False) as db:
            try:
                restore(db, settings, path, reason=f"stream_available#{attempt}", source=EventSource.SYSTEM)
            except GimbalError as exc:
                logger.warning("Pemulihan gimbal %s gagal (percobaan %d): %s", path, attempt, exc.message)
                if attempt == len(delays):
                    _record_skip(db, settings, path, exc.message)
            except Exception:  # noqa: BLE001 — thread latar tidak boleh mati diam-diam
                logger.exception("Pemulihan gimbal %s error", path)


def _record_skip(db: Session, settings: Settings, path: str, message: str) -> None:
    try:
        st_id = station_id(db, settings, path)
    except GimbalError:
        return
    shift = recording_shift(db)
    record_event(db, type="gimbal_restore_failed", source=EventSource.SYSTEM, station_id=st_id,
                 shift_id=shift.shift_id if shift else None, payload={"path": path, "error": message})
    db.commit()
