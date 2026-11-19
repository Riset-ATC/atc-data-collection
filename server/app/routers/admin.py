"""Endpoint admin. Semua route di router ini wajib login (dependency tingkat router).

Endpoint subjek, shift, dan meja ditambahkan di C5–C8 ke router ini (model shift, arsitektur §17.6).
"""

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends

from app import __version__
from app.auth import require_admin
from app.config import get_settings
from app.timeutil import utc_now

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

_GB = 1024**3


def _nearest_existing(path: Path) -> Path:
    """Folder rekaman mungkin belum dibuat; ukur disk dari induk terdekat yang ada."""
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return Path.cwd()


@router.get("/system")
def system_status() -> dict:
    """Sisa disk penyimpanan rekaman, versi, dan jam server (arsitektur §16 layar Sistem)."""
    settings = get_settings()
    recordings_dir = settings.resolved_recordings_dir
    usage = shutil.disk_usage(_nearest_existing(recordings_dir))
    free_gb = usage.free / _GB
    return {
        "version": __version__,
        "server_time_utc": utc_now().isoformat(),
        "disk": {
            "recordings_dir": str(recordings_dir),
            "total_gb": round(usage.total / _GB, 2),
            "free_gb": round(free_gb, 2),
            "min_free_gb": settings.min_free_disk_gb,
            "enough": free_gb >= settings.min_free_disk_gb,
        },
    }
