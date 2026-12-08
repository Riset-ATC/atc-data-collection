"""Sumber frame: stream RTSP lokal MediaMTX (langsung) dan file rekaman (susulan), lewat PyAV.

Kamera tidak dibuka lagi; pelabelan hanya menjadi pembaca tambahan dari stream yang sudah ada.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Iterator
from pathlib import Path

import av
import numpy as np

from app.labeling.session import ClockMapper

logger = logging.getLogger(__name__)

QUEUE_FRAMES = 5
RECONNECT_S = 2.0


def to_rgb(frame: av.VideoFrame, max_width: int = 0) -> np.ndarray:
    """Konversi (dan bila perlu perkecil) hanya untuk inferensi; rekaman tidak berubah."""
    if max_width and frame.width > max_width:
        height = max(2, round(frame.height * max_width / frame.width / 2) * 2)
        return frame.reformat(width=max_width, height=height, format="rgb24").to_ndarray()
    return frame.to_ndarray(format="rgb24")


class RtspReader:
    """Thread pembaca dengan antrean terbatas: bila inferensi tertinggal, frame terlama dibuang.

    Stream dibaca terus-menerus sehingga MediaMTX tidak menahan data untuk pembaca lambat.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self.connected = False
        self.error: str | None = None
        self.dropped = 0
        self.non_monotonic = 0
        self.reconnects = 0
        self._frames: deque = deque()
        self._ready = threading.Condition()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="rtsp-reader", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=8)

    @property
    def depth(self) -> int:
        return len(self._frames)

    def get(self, timeout: float) -> tuple[float, av.VideoFrame] | None:
        """(waktu capture, frame) atau None bila belum ada."""
        with self._ready:
            if not self._frames:
                self._ready.wait(timeout)
            return self._frames.popleft() if self._frames else None

    def _push(self, item: tuple[float, av.VideoFrame]) -> None:
        with self._ready:
            if len(self._frames) >= QUEUE_FRAMES:
                self._frames.popleft()
                self.dropped += 1
            self._frames.append(item)
            self._ready.notify()

    def _run(self) -> None:
        clock = ClockMapper()
        while not self._stop.is_set():
            try:
                with av.open(self.url, options={"rtsp_transport": "tcp"}, timeout=(10.0, 5.0)) as container:
                    self.connected, self.error = True, None
                    clock.reset()
                    for frame in container.decode(video=0):
                        arrival = time.time()
                        if self._stop.is_set():
                            break
                        if frame.pts is None:
                            continue
                        captured = clock.capture_time(float(frame.pts * frame.time_base), arrival)
                        if captured is None:
                            self.non_monotonic += 1
                            continue
                        self._push((captured, frame))
            except Exception as exc:  # noqa: BLE001 - kamera tercabut/MediaMTX restart: coba lagi
                self.error = f"{type(exc).__name__}: {exc}"
                logger.warning("Stream %s tidak terbaca: %s", self.url, self.error)
            self.connected = False
            if not self._stop.is_set():
                self.reconnects += 1
                self._stop.wait(RECONNECT_S)


def iter_file(path: Path) -> Iterator[tuple[float, av.VideoFrame]]:
    """(detik sejak frame pertama, frame) dari file rekaman."""
    with av.open(str(path)) as container:
        first = None
        for frame in container.decode(video=0):
            if frame.pts is None:
                continue
            at = float(frame.pts * frame.time_base)
            first = at if first is None else first
            yield at - first, frame
