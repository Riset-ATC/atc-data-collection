"""Penataan folder rekaman setelah shift selesai (keputusan 22/11).

Selama merekam, MediaMTX menulis ke `<recordings>/<shift_id>/<meja>_<waktu>.mp4`. Nama folder = ID
shift dipakai hook untuk mengenali shift, jadi tidak diubah selama merekam. Setelah finalisasi
berhasil, file DIPINDAH (rename di disk yang sama: tanpa menyalin, isi file tidak berubah) ke:

    <recordings>/<YYYY-MM-DD>_<label>/Sesi1/Meja1/Wajah/meja1_<YYYY-MM-DD>_segmen1.mp4
    <recordings>/<YYYY-MM-DD>_<label>/Sesi1/Meja1/Atas/meja1_atas_<YYYY-MM-DD>_segmen1.mp4

- Kamera (28/11): tiap meja punya subfolder per kamera, `Wajah` (path `meja1`) dan `Atas`
  (path `meja1_atas`). Sejak 28/11 rekaman dipotong saat Ganti sesi, jadi segmen tidak lagi
  melintasi pergantian; aturan "masuk sesi tempat ia mulai" tetap berlaku untuk shift lama.

- Sesi: segmen masuk ke sesi tempat ia MULAI (batas sesi k = akhir sesi k-1, yaitu waktu Ganti sesi;
  pada shift model lama = `swap_at`). Segmen yang melintasi Ganti sesi tetap utuh di folder sesi
  awalnya; waktu persis pergantian ada di manifest (event `session_changed`, `assignments`).
- Nomor segmen urut per sesi per meja per kamera menurut waktu mulai; tanggal = tanggal mulai segmen (WIB).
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
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import TOP_SUFFIX, Settings
from app.models import Camera, EventSource, RecordingSegment, SegmentStatus, Shift, Station
from app.services.events import record_event

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


def _local_date(value: datetime, settings: Settings) -> str:
    return value.astimezone(ZoneInfo(settings.display_tz)).strftime("%Y-%m-%d")


def safe_label(label: str) -> str:
    text = _UNSAFE.sub("", re.sub(r"\s+", "_", label.strip()))
    return re.sub(r"_+", "_", text).strip("_-")[:60]


# Batas sesi diberi toleransi: MediaMTX memotong segmen beberapa mikrodetik di sekitar menit 60
# (uji 22/11: segmen meja2 mulai 0,16 ms SEBELUM swap_at, padahal isinya pergantian + sesi 2).
# Segmen sesi 1 lainnya mulai jauh lebih awal (±15 menit), jadi toleransi ini tidak salah sasaran.
SESSION_BOUNDARY_TOLERANCE = timedelta(seconds=5)


def session_boundaries(shift: Shift) -> dict[int, datetime]:
    """{seq: awal sesi} untuk seq >= 2. Awal sesi k = akhir sesi k-1 (waktu Ganti sesi; shift lama:
    `swap_at`, sehingga masa pergantian ikut sesi 2), atau mulai sesi k bila akhir itu tidak ada."""
    ends: dict[int, list[datetime]] = {}
    starts: dict[int, list[datetime]] = {}
    for a in shift.assignments:
        if a.ends_at is not None:
            ends.setdefault(a.seq, []).append(a.ends_at)
        if a.starts_at is not None:
            starts.setdefault(a.seq, []).append(a.starts_at)
    out = {}
    for seq in sorted({a.seq for a in shift.assignments if a.seq >= 2}):
        boundary = min(ends[seq - 1]) if seq - 1 in ends else min(starts.get(seq, []), default=None)
        if boundary is not None:
            out[seq] = boundary
    return out


def session_of(shift: Shift, start: datetime) -> int:
    """Sesi sebuah segmen menurut waktu mulainya (dipakai penataan folder dan ringkasan segmen)."""
    seq = 1
    for k, boundary in sorted(session_boundaries(shift).items()):
        if start >= boundary - SESSION_BOUNDARY_TOLERANCE:
            seq = k
    return seq


def target_dir_name(db: Session, settings: Settings, shift: Shift) -> str:
    started = shift.first_segment_at or shift.start_requested_at or shift.created_at
    base = f"{_local_date(started, settings)}_{safe_label(shift.label) or shift.shift_id}"
    root = settings.resolved_recordings_dir
    # Dibandingkan tanpa membedakan huruf besar/kecil: folder bisa disalin ke Windows/macOS.
    taken = {d.lower() for d in db.scalars(select(Shift.recording_dir).where(Shift.shift_id != shift.shift_id)) if d}
    existing = {p.name.lower() for p in root.iterdir()} if root.is_dir() else set()
    name, n = base, 1
    while name.lower() in taken or name.lower() in existing:
        n += 1
        name = f"{base}_{n}"
    return name


def is_organized(shift: Shift) -> bool:
    return bool(shift.recording_dir) and shift.recording_dir != shift.shift_id


def plan(db: Session, settings: Settings, shift: Shift, dir_name: str) -> list[tuple[RecordingSegment, str]]:
    """(segmen, path relatif tujuan) untuk semua segmen complete shift ini."""
    stations = {s.id: s for s in db.scalars(select(Station))}
    segments = list(db.scalars(
        select(RecordingSegment).where(
            RecordingSegment.shift_id == shift.shift_id, RecordingSegment.status == SegmentStatus.COMPLETE.value
        )
    ))
    groups: dict[tuple[int, int, str], list[RecordingSegment]] = {}
    for seg in segments:
        key = (session_of(shift, seg.file_start_at or seg.created_at), seg.station_id, seg.camera)
        groups.setdefault(key, []).append(seg)
    out = []
    for (seq, station_id, camera), segs in sorted(groups.items()):
        station = stations[station_id].name
        path = station if camera == Camera.WAJAH.value else f"{station}{TOP_SUFFIX}"
        segs.sort(key=lambda s: (s.file_start_at or s.created_at, s.id))
        for n, seg in enumerate(segs, start=1):
            start = seg.file_start_at or seg.created_at
            ext = Path(seg.file_path).suffix or ".mp4"
            folder = f"{dir_name}/Sesi{seq}/{station.capitalize()}/{camera.capitalize()}"
            out.append((seg, f"{folder}/{path}_{_local_date(start, settings)}_segmen{n}{ext}"))
    return out


def organize_shift(db: Session, settings: Settings, shift: Shift) -> dict:
    """Pindahkan rekaman shift yang sudah selesai ke struktur Sesi/Meja. Idempoten.

    Shift yang sudah dirapikan diperiksa ulang: hanya file yang lokasinya tidak sesuai aturan yang
    dipindah (mis. setelah aturan batas sesi diperbaiki). Pemindahan dua tahap (ke nama sementara,
    lalu ke tujuan) agar nama tujuan tidak pernah bertabrakan dengan file yang belum dipindah.
    Mengembalikan {"dir", "moved", "problems"}. Database di-commit per file yang dipindah.
    """
    root = settings.resolved_recordings_dir
    already = is_organized(shift)
    old_dir = root / (shift.recording_dir or shift.shift_id)
    dir_name = shift.recording_dir if already else target_dir_name(db, settings, shift)
    moves: list[dict] = []
    problems: list[str] = []
    todo = [(seg, rel) for seg, rel in plan(db, settings, shift, dir_name) if seg.file_path != rel]
    staged: list[tuple[RecordingSegment, str, str]] = []
    for seg, rel in todo:
        src = root / seg.file_path
        if not src.is_file():
            problems.append(f"{seg.file_path} tidak ada di disk (tidak dipindah)")
            continue
        tmp_rel = f"{Path(seg.file_path).parent.as_posix()}/.pindah-{seg.id}{src.suffix}"
        try:
            os.rename(src, root / tmp_rel)  # tahap 1: nama sementara di folder yang sama
        except OSError as exc:
            problems.append(f"{seg.file_path}: {exc}")
            continue
        staged.append((seg, tmp_rel, seg.file_path))
        seg.file_path = tmp_rel
        db.commit()  # database selalu menunjuk lokasi file yang sebenarnya
    targets = dict(todo)
    for seg, tmp_rel, original in staged:
        rel = targets[seg]
        dst = root / rel
        if dst.exists():
            problems.append(f"{rel} sudah ada (tidak ditimpa); file tetap di {tmp_rel}")
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(root / tmp_rel, dst)  # tahap 2: disk sama, atomik, tanpa menyalin
        except OSError as exc:
            problems.append(f"{original}: {exc}; file tetap di {tmp_rel}")
            continue
        moves.append({"from": original, "to": rel})
        seg.file_path = rel
        db.commit()
    if already:
        _remove_empty_dirs(root / dir_name)
        if moves or problems:
            record_event(db, type="recording_organized", source=EventSource.SYSTEM, shift_id=shift.shift_id,
                         payload={"dir": dir_name, "moves": moves, "problems": problems})
            db.commit()
        return {"dir": dir_name, "moved": len(moves), "problems": problems}
    if moves:
        shift.recording_dir = dir_name
    # File lain di folder lama (mis. manifest lama, segmen tak terpetakan) ikut dipindah apa adanya.
    if moves and old_dir.is_dir():
        for leftover in sorted(old_dir.iterdir()):
            if leftover.name.startswith(".pindah-"):
                continue  # gagal di tahap 2: database menunjuk lokasi ini, jadi jangan dipindah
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


def _remove_empty_dirs(base: Path) -> None:
    """Hapus folder Sesi/Meja yang kosong setelah penataan ulang (hanya folder kosong, bukan file)."""
    if not base.is_dir():
        return
    for folder in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass
