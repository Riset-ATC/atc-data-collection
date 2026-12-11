"""FPS nyata per kamera.

ffprobe membaca RTSP lokal beberapa detik tanpa decode, lalu fps = (paket - 1) / rentang waktu.
Kamera diukur bergiliran; hasilnya disimpan di memori.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

from app.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FpsReading:
    fps: float
    measured_at: float  # time.time()


def fps_from_timestamps(timestamps: Iterable[float]) -> float | None:
    """FPS dari timestamp paket video (detik). None bila data terlalu sedikit."""
    values = sorted(t for t in timestamps if t is not None)
    if len(values) < 3:
        return None
    span = values[-1] - values[0]
    if span <= 0:
        return None
    return round((len(values) - 1) / span, 1)


def plausible_fps(timestamps: list[float], window_s: float, target_fps: int) -> float | None:
    """Seperti fps_from_timestamps, tetapi None bila bacaannya mustahil.

    Saat sumber tersendat lalu mengejar ketinggalan (mis. kamera USB yang hampir putus), banyak frame bisa
    membawa timestamp berdempetan sehingga hasilnya ratusan fps. Bacaan seperti itu dibuang agar
    dashboard tetap menampilkan bacaan sah terakhir.
    """
    values = sorted(timestamps)
    if len(values) >= 2 and values[-1] - values[0] < window_s / 2:
        return None
    fps = fps_from_timestamps(values)
    if fps is not None and fps > 2 * target_fps:
        return None
    return fps


def parse_pts_lines(lines: Iterable[str]) -> list[float]:
    """Keluaran `ffprobe -show_entries packet=pts_time -of csv=p=0` → daftar detik (baris rusak diabaikan)."""
    out = []
    for line in lines:
        text = line.strip().rstrip(",")
        if not text or text == "N/A":
            continue
        try:
            out.append(float(text))
        except ValueError:
            continue
    return out


class FpsProbe:
    """Cache FPS per path + satu loop latar yang mengukur kamera bergiliran."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.readings: dict[str, FpsReading] = {}

    def current(self, path: str) -> FpsReading | None:
        """Bacaan terakhir, atau None bila sudah basi (> 3 siklus) atau belum ada."""
        reading = self.readings.get(path)
        if reading is None:
            return None
        if time.time() - reading.measured_at > 3 * self.settings.fps_probe_interval_s + 10:
            return None
        return reading

    async def measure(self, path: str) -> float | None:
        s = self.settings
        url = f"{s.mediamtx_rtsp_url.rstrip('/')}/{path}"
        cmd = [
            s.ffprobe_bin, "-v", "error", "-rtsp_transport", "tcp", "-i", url,
            "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, stdin=asyncio.subprocess.DEVNULL
            )
        except (FileNotFoundError, PermissionError) as exc:
            logger.warning("ffprobe tidak bisa dijalankan (%s): FPS tidak diukur", exc)
            return None
        lines: list[str] = []

        async def collect() -> None:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                lines.append(raw.decode(errors="ignore"))

        # Batas waktu = jendela ukur + waktu sambung RTSP; lalu ffprobe dihentikan (stream live tidak berakhir).
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(collect(), timeout=s.fps_probe_window_s + 1.5)
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=2)
        stamps = parse_pts_lines(lines)
        # Buang ±1,5 dtk pertama hasil sambungan tidak terukur: pakai jendela terakhir saja.
        if stamps:
            cutoff = stamps[-1] - s.fps_probe_window_s
            stamps = [t for t in stamps if t >= cutoff]
        return plausible_fps(stamps, s.fps_probe_window_s, s.cam_framerate)

    async def run(self, available_paths: Callable[[], Awaitable[list[str]]]) -> None:
        """Loop selamanya: ukur setiap path yang tersedia, lalu tunggu sisa interval."""
        while True:
            started = time.monotonic()
            try:
                paths = await available_paths()
            except Exception:  # noqa: BLE001 - MediaMTX mati: coba lagi siklus berikutnya
                paths = []
            for path in paths:
                try:
                    fps = await self.measure(path)
                except Exception:  # noqa: BLE001
                    logger.exception("Gagal mengukur FPS %s", path)
                    fps = None
                if fps is not None:
                    self.readings[path] = FpsReading(fps=fps, measured_at=time.time())
            elapsed = time.monotonic() - started
            await asyncio.sleep(max(1.0, self.settings.fps_probe_interval_s - elapsed))
