"""Penataan folder rekaman setelah shift selesai (keputusan 22/11).

Selama merekam, MediaMTX menulis ke `<recordings>/<shift_id>/<meja>_<waktu>.mp4`. Nama folder = ID
shift dipakai hook untuk mengenali shift, jadi tidak diubah selama merekam. Setelah finalisasi
berhasil, file DIPINDAH (rename di disk yang sama: tanpa menyalin, isi file tidak berubah) ke:

    <recordings>/<YYYY-MM-DD>_<label>/Sesi1/Meja1/meja1_<YYYY-MM-DD>_segmen1.mp4

- Sesi: segmen yang MULAI sebelum akhir sesi 1 (`swap_at`, menit 60) → Sesi1, selainnya → Sesi2.
  Masa pergantian operator ada di awal segmen pertama Sesi2; waktu persisnya di manifest.
- Nomor segmen urut per sesi per meja menurut waktu mulai; tanggal = tanggal mulai segmen (WIB).
- Nama & waktu asli tidak hilang: `file_start_at` tetap di database/manifest, dan pemetaan nama
  lama → baru dicatat di event `recording_organized` (ikut manifest).
- Folder: tanggal mulai shift + label (karakter selain huruf/angka/-/_ dibuang, spasi → `_`).
  Bila sudah dipakai, ditambah `_2`, `_3`, ….
Tidak ada file yang dihapus. Bila gagal di tengah, file yang belum dipindah tetap di folder asal,
database hanya menunjuk lokasi yang benar-benar ada, dan masalahnya dikembalikan ke pemanggil.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import EventSource, RecordingSegment, SegmentStatus, Shift, Station
from app.services.events import record_event

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


def _local_date(value: datetime, settings: Settings) -> str:
    return value.astimezone(ZoneInfo(settings.display_tz)).strftime("%Y-%m-%d")


def safe_label(label: str) -> str:
    text = _UNSAFE.sub("", re.sub(r"\s+", "_", label.strip()))
    return re.sub(r"_+", "_", text).strip("_-")[:60]


def target_dir_name(db: Session, settings: Settings, shift: Shift) -> str:
    started = shift.first_segment_at or shift.start_requested_at or shift.created_at
    base = f"{_local_date(started, settings)}_{safe_label(shift.label) or shift.shift_id}"
    root = settings.resolved_recordings_dir
    taken = set(db.scalars(select(Shift.recording_dir).where(Shift.shift_id != shift.shift_id)))
    name, n = base, 1
    while name in taken or (root / name).exists():
        n += 1
        name = f"{base}_{n}"
    return name


def is_organized(shift: Shift) -> bool:
    return bool(shift.recording_dir) and shift.recording_dir != shift.shift_id


def plan(db: Session, settings: Settings, shift: Shift, dir_name: str) -> list[tuple[RecordingSegment, str]]:
    """(segmen, path relatif baru) untuk semua segmen complete shift ini."""
    stations = {s.id: s for s in db.scalars(select(Station))}
    segments = list(db.scalars(
        select(RecordingSegment).where(
            RecordingSegment.shift_id == shift.shift_id, RecordingSegment.status == SegmentStatus.COMPLETE.value
        )
    ))
    groups: dict[tuple[int, int], list[RecordingSegment]] = {}
    for seg in segments:
        start = seg.file_start_at or seg.created_at
        seq = 2 if shift.swap_at is not None and start >= shift.swap_at else 1
        groups.setdefault((seq, seg.station_id), []).append(seg)
    out = []
    for (seq, station_id), segs in sorted(groups.items()):
        station = stations[station_id].name
        segs.sort(key=lambda s: (s.file_start_at or s.created_at, s.id))
        for n, seg in enumerate(segs, start=1):
            start = seg.file_start_at or seg.created_at
            ext = Path(seg.file_path).suffix or ".mp4"
            rel = f"{dir_name}/Sesi{seq}/{station.capitalize()}/{station}_{_local_date(start, settings)}_segmen{n}{ext}"
            out.append((seg, rel))
    return out


def organize_shift(db: Session, settings: Settings, shift: Shift) -> dict:
    """Pindahkan rekaman shift yang sudah selesai ke struktur Sesi/Meja. Idempoten.

    Mengembalikan {"dir", "moved", "problems"}. Commit dilakukan per file yang berhasil dipindah.
    """
    if is_organized(shift):
        return {"dir": shift.recording_dir, "moved": 0, "problems": []}
    root = settings.resolved_recordings_dir
    old_dir = root / (shift.recording_dir or shift.shift_id)
    dir_name = target_dir_name(db, settings, shift)
    moves: list[dict] = []
    problems: list[str] = []
    for seg, rel in plan(db, settings, shift, dir_name):
        src, dst = root / seg.file_path, root / rel
        if not src.is_file():
            problems.append(f"{seg.file_path} tidak ada di disk (tidak dipindah)")
            continue
        if dst.exists():
            problems.append(f"{rel} sudah ada (tidak ditimpa)")
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)  # disk sama: atomik, tanpa menyalin
        except OSError as exc:
            problems.append(f"{seg.file_path}: {exc}")
            continue
        moves.append({"from": seg.file_path, "to": rel})
        seg.file_path = rel
        db.commit()  # database selalu menunjuk lokasi file yang sebenarnya
    if moves:
        shift.recording_dir = dir_name
    # File lain di folder lama (mis. manifest lama, segmen tak terpetakan) ikut dipindah apa adanya.
    if moves and old_dir.is_dir():
        for leftover in sorted(old_dir.iterdir()):
            # manifest lama ikut dipindah; pemanggil menimpanya secara atomik dengan versi baru.
            dst = root / dir_name / leftover.name
            if not dst.exists():
                os.rename(leftover, dst)
        try:
            old_dir.rmdir()
        except OSError:
            pass  # tidak kosong: biarkan, tidak ada yang dihapus
    record_event(db, type="recording_organized", source=EventSource.SYSTEM, shift_id=shift.shift_id,
                 payload={"dir": shift.recording_dir, "moves": moves, "problems": problems})
    db.commit()
    return {"dir": shift.recording_dir, "moved": len(moves), "problems": problems}
