"""Riwayat metrik server untuk grafik halaman Sistem (redesign 4/12).

Setiap `ATC_METRICS_INTERVAL_S` detik diambil satu titik: CPU% dan RAM% (dari /proc, Linux) serta
FPS per kamera dari `FpsProbe`. Titik disimpan di ring buffer memori selama `ATC_METRICS_WINDOW_S`
(bawaan 1 jam) dan hilang bila server di-restart. Di luar Linux (dev Windows) CPU/RAM = None.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from pathlib import Path

from app.config import Settings
from app.services.fps import FpsProbe

PROC_STAT = Path("/proc/stat")
PROC_MEMINFO = Path("/proc/meminfo")


def read_cpu_times(stat_path: Path = PROC_STAT) -> tuple[int, int] | None:
    """(idle, total) jiffies dari baris `cpu` /proc/stat; None bila tidak tersedia."""
    try:
        first = stat_path.read_text().splitlines()[0].split()
    except (OSError, IndexError):
        return None
    if not first or first[0] != "cpu":
        return None
    values = [int(v) for v in first[1:]]
    idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
    return idle, sum(values)


def cpu_percent(prev: tuple[int, int] | None, cur: tuple[int, int] | None) -> float | None:
    if prev is None or cur is None:
        return None
    d_idle, d_total = cur[0] - prev[0], cur[1] - prev[1]
    if d_total <= 0:
        return None
    return round(100.0 * (1 - d_idle / d_total), 1)


def ram_percent(meminfo_path: Path = PROC_MEMINFO) -> float | None:
    try:
        fields = {}
        for line in meminfo_path.read_text().splitlines():
            key, _, rest = line.partition(":")
            fields[key] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        return None
    total, available = fields.get("MemTotal"), fields.get("MemAvailable")
    if not total or available is None:
        return None
    return round(100.0 * (1 - available / total), 1)


class MetricsHistory:
    def __init__(self, settings: Settings, fps: FpsProbe) -> None:
        self.settings = settings
        self.fps = fps
        self.points: deque[dict] = deque(maxlen=max(1, settings.metrics_window_s // settings.metrics_interval_s))
        self._prev_cpu = read_cpu_times()

    def sample(self) -> dict:
        cur = read_cpu_times()
        point = {
            "t": round(time.time(), 1),
            "cpu": cpu_percent(self._prev_cpu, cur),
            "ram": ram_percent(),
            "fps": {},
        }
        self._prev_cpu = cur
        for path in self.settings.camera_paths:
            reading = self.fps.current(path)
            point["fps"][path] = reading.fps if reading else None
        self.points.append(point)
        return point

    def snapshot(self) -> dict:
        return {
            "interval_s": self.settings.metrics_interval_s,
            "window_s": self.settings.metrics_window_s,
            "paths": self.settings.camera_paths,
            "points": list(self.points),
        }

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.settings.metrics_interval_s)
            self.sample()
