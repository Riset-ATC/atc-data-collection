"""Unduh semua hasil rekaman satu shift sebagai satu ZIP (21/12).

Isi: semua file video shift (struktur `<tanggal>_<label>/SesiN/MejaN/…` dipertahankan), `manifest.json`,
file lain di folder rekaman shift (mis. `Label/` hasil ekspor pelabelan), dan ekspor Excel shift.

- ZIP tanpa kompresi (`ZIP_STORED`): video sudah terkompresi, kompresi ulang hanya membebani CPU server.
- Dialirkan langsung ke browser tanpa file sementara (ukurannya bisa puluhan GB). Daftar file dibaca
  dari database sebelum streaming dimulai, jadi koneksi database tidak ditahan selama unduhan.
- Ditolak selama shift merekam/menghentikan: segmen terakhir masih ditulis MediaMTX.
- Hanya file di dalam folder rekaman (`ATC_RECORDINGS_DIR`) yang ikut, walau database menunjuk ke luar.
"""

from __future__ import annotations

import io
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import RECORDING_STATUSES, RecordingSegment
from app.services import reporting
from app.services.shifts import ShiftConflict, ShiftError, get_shift

CHUNK = 1 << 20  # 1 MiB per potongan yang dikirim
ZIP64_FROM = 1 << 31  # entri sebesar ini ke atas ditulis ZIP64 sejak awal


class NoRecordings(ShiftError):
    status = 404


@dataclass(frozen=True)
class ExportFile:
    path: Path
    arcname: str
    size: int
    mtime: float


@dataclass(frozen=True)
class ExportPlan:
    filename: str
    files: list[ExportFile]
    extra: list[tuple[str, bytes]]  # (nama di ZIP, isi) mis. Excel

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files) + sum(len(b) for _, b in self.extra)


def _inside(root: Path, path: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def plan_export(db: Session, settings: Settings, shift_id: str) -> ExportPlan:
    shift = get_shift(db, shift_id)
    if shift.status in {s.value for s in RECORDING_STATUSES}:
        raise ShiftConflict("Shift masih merekam atau sedang dihentikan; unduh rekaman setelah shift selesai.")
    root = settings.resolved_recordings_dir.resolve()
    candidates: list[Path] = [
        root / rel
        for rel in db.scalars(select(RecordingSegment.file_path).where(RecordingSegment.shift_id == shift.shift_id))
    ]
    # Folder rekaman shift (setelah dirapikan) dan folder ID shift (file yang gagal dipindah)
    for folder_name in {shift.recording_dir, shift.shift_id} - {None, ""}:
        folder = root / folder_name
        if folder.is_dir():
            candidates += sorted(p for p in folder.rglob("*") if p.is_file())
    files: list[ExportFile] = []
    seen: set[Path] = set()
    for candidate in candidates:
        path = candidate.resolve()
        if path in seen or not _inside(root, path) or not path.is_file() or path.name.startswith("."):
            continue
        seen.add(path)
        stat = path.stat()
        files.append(ExportFile(path, path.relative_to(root).as_posix(), stat.st_size, stat.st_mtime))
    if not files:
        raise NoRecordings(f"Shift {shift.shift_id} belum punya file rekaman di server")
    top = shift.recording_dir or shift.shift_id
    xlsx, xlsx_name = reporting.export_xlsx(db, settings, shift.shift_id)
    return ExportPlan(filename=f"{top}_rekaman.zip", files=files, extra=[(f"{top}/{xlsx_name}", xlsx)])


class _Sink(io.RawIOBase):
    """Tujuan tulis ZipFile yang tidak bisa di-seek: isi dikumpulkan lalu diambil per potongan."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []
        self._pos = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:  # noqa: ANN001 - bytes-like
        data = bytes(data)
        self._parts.append(data)
        self._pos += len(data)
        return len(data)

    def tell(self) -> int:
        return self._pos

    def take(self) -> bytes:
        out = b"".join(self._parts)
        self._parts.clear()
        return out


def _zipinfo(name: str, mtime: float, size: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=time.localtime(max(mtime, 315532800))[:6])  # >= 1980
    info.compress_type = zipfile.ZIP_STORED
    info.file_size = size
    return info


def stream_zip(plan: ExportPlan) -> Iterator[bytes]:
    """Byte ZIP per potongan. Dipakai sebagai iterator sinkron (Starlette menjalankannya di threadpool)."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
        for item in plan.files:
            with item.path.open("rb") as src, zf.open(
                _zipinfo(item.arcname, item.mtime, item.size), "w", force_zip64=item.size >= ZIP64_FROM
            ) as dst:
                while chunk := src.read(CHUNK):
                    dst.write(chunk)
                    yield sink.take()
            yield sink.take()
        for name, data in plan.extra:
            with zf.open(_zipinfo(name, time.time(), len(data)), "w") as dst:
                dst.write(data)
            yield sink.take()
    yield sink.take()  # direktori pusat ZIP, ditulis saat ditutup
