"""Endpoint sistem dasar: health dan waktu server (arsitektur §7, §17.6)."""

import time
from datetime import datetime, timezone

from fastapi import APIRouter

from app import __version__
from app.config import get_settings
from app.db import schema_status

router = APIRouter(prefix="/api", tags=["system"])


def _now_ms() -> float:
    """Waktu server (UTC epoch) dalam milidetik, presisi sub-milidetik."""
    return time.time_ns() / 1_000_000


@router.get("/health")
def health() -> dict:
    """`status` = API hidup; `database.status` = ok | needs_migration | error."""
    return {
        "status": "ok",
        "version": __version__,
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
        "database": schema_status(),
    }


@router.get("/ui-config")
def ui_config() -> dict:
    """Konfigurasi tampilan yang tidak rahasia untuk frontend."""
    settings = get_settings()
    return {
        "stations": settings.stations,
        "display_tz": settings.display_tz,
        # Model shift (C5–C8): dipakai form & teks UI; tidak rahasia.
        "session_min": settings.session_min,
        "shift_max_hours": settings.shift_max_hours,
        "test_mode": settings.test_mode,
        # KSS diarsipkan (30/11): dashboard menulis "SP-7" saja bila false.
        "questionnaire_kss": settings.questionnaire_kss,
        # Target encoder kamera (redesign 4/12), dari /etc/atc/cameras.env: kartu kamera menampilkan
        # bitrate & FPS aktual terhadap target ini.
        "camera_target": {"bitrate_kbps": settings.cam_bitrate_kbps, "fps": settings.cam_framerate},
        "fps_probe": settings.fps_probe,
    }


@router.get("/time")
def server_time() -> dict:
    """Sinkronisasi jam ala NTP.

    Klien mencatat t0 (kirim) dan t3 (terima). Server mengembalikan
    t1 (request diterima) dan t2 (respons dikirim), dalam ms UTC epoch.
    offset = ((t1 - t0) + (t2 - t3)) / 2
    """
    t1 = _now_ms()
    # Tidak ada pemrosesan berarti di antara t1 dan t2; keduanya tetap
    # dikirim agar protokol lengkap dan klien tidak perlu asumsi.
    t2 = _now_ms()
    return {"t1": t1, "t2": t2}
