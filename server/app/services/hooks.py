"""Hook MediaMTX → event & segmen (C6; arsitektur §5, §10, §17.5).

Prinsip:
- **Rekaman tidak pernah dibuang karena metadata.** Hook yang tidak bisa dipetakan
  ke shift tetap dicatat sebagai event `segment_unmapped` (file tetap di disk) dan
  muncul di log server, bukan diabaikan diam-diam.
- **Idempoten.** Hook yang terkirim ulang tidak menggandakan segmen atau event:
  `recording_segments.file_path` unik, dan status `complete` tidak ditimpa.
- Shift dibaca dari path segmen (`<ATC_RECORDINGS_DIR>/<shift_id>/<path>_<waktu>.mp4`),
  meja + kamera dari `MTX_PATH` (`meja1` = wajah, `meja1_atas` = atas; 28/11).
- Segmen pertama shift yang sedang merekam memasang jadwal tukar & stop (C7, `lifecycle`).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePath

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import REPO_ROOT, Settings
from app.models import (
    RECORDING_STATUSES,
    SHIFT_ID_RE,
    Camera,
    EventSource,
    RecordingSegment,
    SegmentStatus,
    Shift,
    Station,
)
from app.services.events import record_event
from app.services.stations import sync_stations
from app.timeutil import utc_now

logger = logging.getLogger(__name__)

# Nama file dari recordPath `%path_%Y-%m-%d_%H-%M-%S-%f[_%z]` (§17.5).
SEGMENT_NAME_RE = re.compile(
    r"^(?P<path>[a-z][a-z0-9_]{0,31})_"
    r"(?P<ts>\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{6})"
    r"(?:_(?P<tz>[+-]\d{4}))?\.mp4$"
)
_GO_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(h|ms|us|µs|ns|m|s)")
_GO_UNITS = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 1e-3, "us": 1e-6, "µs": 1e-6, "ns": 1e-9}


class HookInvalid(Exception):
    """Input hook tidak sah (mis. meja tidak dikenal). Dibalas 422."""


@dataclass(frozen=True)
class SegmentRef:
    rel_path: str | None  # relatif terhadap ATC_RECORDINGS_DIR (POSIX); None bila di luar folder
    shift_id: str | None
    file_name: str
    file_start_at: datetime | None
    name_matches_station: bool


def parse_go_duration(value: str | None) -> float | None:
    """`MTX_SEGMENT_DURATION` (format durasi Go, mis. `15m0.5s`) → detik."""
    if not value:
        return None
    text_value = value.strip()
    try:
        return float(text_value)  # jaga-jaga bila dikirim sebagai detik
    except ValueError:
        pass
    parts = _GO_DURATION_PART.findall(text_value)
    if not parts or "".join(n + u for n, u in parts) != text_value.lstrip("+"):
        return None
    return sum(float(n) * _GO_UNITS[u] for n, u in parts)


def _parse_file_start(match: re.Match) -> datetime | None:
    """Waktu mulai dari nama file. Hanya dipakai bila zona waktunya tertulis (`%z`).

    Tanpa `%z`, waktu di nama file adalah jam lokal server yang tidak tercatat
    zonanya, sehingga tidak disimpan sebagai UTC (agar tidak salah tafsir).
    """
    tz_text = match.group("tz")
    if tz_text is None:
        return None
    naive = datetime.strptime(match.group("ts"), "%Y-%m-%d_%H-%M-%S-%f")
    sign = 1 if tz_text[0] == "+" else -1
    offset = timedelta(hours=int(tz_text[1:3]), minutes=int(tz_text[3:5])) * sign
    return naive.replace(tzinfo=timezone(offset)).astimezone(timezone.utc)


def resolve_segment(settings: Settings, station: str, segment_path: str) -> SegmentRef:
    """Petakan `MTX_SEGMENT_PATH` ke shift.

    Path relatif dianggap relatif terhadap akar repo, karena MediaMTX mode dev
    dijalankan dari akar repo (deploy/mediamtx.dev.yml). Produksi memakai path absolut.
    """
    raw = Path(segment_path)
    absolute = raw if raw.is_absolute() else REPO_ROOT / raw
    absolute = Path(absolute).resolve(strict=False)
    root = settings.resolved_recordings_dir.resolve(strict=False)
    file_name = PurePath(segment_path.replace("\\", "/")).name
    match = SEGMENT_NAME_RE.fullmatch(file_name)
    try:
        rel = absolute.relative_to(root)
    except ValueError:
        rel = None
    shift_id = None
    if rel is not None and len(rel.parts) >= 2 and SHIFT_ID_RE.fullmatch(rel.parts[0]):
        shift_id = rel.parts[0]
    return SegmentRef(
        rel_path=rel.as_posix() if rel is not None else None,
        shift_id=shift_id,
        file_name=file_name,
        file_start_at=_parse_file_start(match) if match else None,
        name_matches_station=bool(match and match.group("path") == station),
    )


def station_by_name(db: Session, settings: Settings, name: str) -> Station:
    stations = {s.name: s for s in sync_stations(db, settings.stations)}
    if name not in stations:
        raise HookInvalid(f"Meja {name!r} tidak ada di ATC_STATIONS")
    return stations[name]


@dataclass(frozen=True)
class CameraPath:
    path: str  # nama path MediaMTX, mis. meja1_atas
    station: Station
    camera: str  # Camera.WAJAH / Camera.ATAS


def camera_by_path(db: Session, settings: Settings, path: str) -> CameraPath:
    info = settings.path_info(path)
    if info is None:
        raise HookInvalid(f"Path {path!r} bukan kamera meja yang dikenal (ATC_STATIONS/ATC_TOP_CAMERAS)")
    station_name, camera = info
    return CameraPath(path=path, station=station_by_name(db, settings, station_name), camera=camera)


def recording_shift(db: Session) -> Shift | None:
    """Shift yang sedang merekam/menghentikan (maksimal satu, dijamin database)."""
    return db.scalars(select(Shift).where(Shift.status.in_([s.value for s in RECORDING_STATUSES]))).first()


def handle_stream_state(db: Session, settings: Settings, path: str, available: bool) -> None:
    cam = camera_by_path(db, settings, path)
    shift = recording_shift(db)
    record_event(
        db,
        type="stream_available" if available else "stream_unavailable",
        source=EventSource.MEDIAMTX,
        shift_id=shift.shift_id if shift else None,
        station_id=cam.station.id,
        payload={"path": path, "camera": cam.camera},
    )
    db.commit()
    if not available and shift is not None:
        # Kamera atas opsional: putusnya tidak menghentikan shift, cukup tercatat.
        log = logger.warning if cam.camera == Camera.WAJAH else logger.info
        log("Stream %s terputus saat shift %s merekam", path, shift.shift_id)


def _unmapped(db: Session, cam: CameraPath, segment_path: str, ref: SegmentRef, stage: str, reason: str) -> None:
    logger.error("Segmen tidak terpetakan (%s, %s): %s — file tetap di disk", stage, reason, segment_path)
    record_event(
        db,
        type="segment_unmapped",
        source=EventSource.MEDIAMTX,
        station_id=cam.station.id,
        payload={"stage": stage, "reason": reason, "path": cam.path, "segment_path": segment_path,
                 "rel_path": ref.rel_path},
    )
    db.commit()


def _map_segment(db: Session, settings: Settings, cam: CameraPath, segment_path: str, stage: str):
    ref = resolve_segment(settings, cam.path, segment_path)
    if ref.rel_path is None:
        _unmapped(db, cam, segment_path, ref, stage, "di luar ATC_RECORDINGS_DIR")
        return ref, None
    shift = db.get(Shift, ref.shift_id) if ref.shift_id else None
    if shift is None:
        _unmapped(db, cam, segment_path, ref, stage, "folder bukan shift yang terdaftar")
        return ref, None
    return ref, shift


def _segment_payload(ref: SegmentRef, shift: Shift, cam: CameraPath) -> dict:
    payload = {"file_path": ref.rel_path, "file_name": ref.file_name, "camera": cam.camera}
    if ref.file_start_at is not None:
        payload["file_start_at"] = ref.file_start_at.isoformat()
    warnings = []
    if not ref.name_matches_station:
        warnings.append("nama file tidak cocok dengan meja")
    if shift.status not in {s.value for s in RECORDING_STATUSES}:
        warnings.append(f"shift berstatus {shift.status}")
    if warnings:
        payload["warnings"] = warnings
    return payload


def _existing_segment(db: Session, rel_path: str) -> RecordingSegment | None:
    return db.scalars(select(RecordingSegment).where(RecordingSegment.file_path == rel_path)).first()


def _insert_segment(db: Session, ref: SegmentRef, shift: Shift, cam: CameraPath, event_type: str) -> RecordingSegment | None:
    """Tambah segmen + event dalam satu commit. None bila hook kembar sudah menambahkannya."""
    segment = RecordingSegment(
        shift_id=shift.shift_id,
        station_id=cam.station.id,
        camera=cam.camera,
        file_path=ref.rel_path,
        status=SegmentStatus.WRITING.value,
        file_start_at=ref.file_start_at,
    )
    db.add(segment)
    record_event(
        db,
        type=event_type,
        source=EventSource.MEDIAMTX,
        shift_id=shift.shift_id,
        station_id=cam.station.id,
        payload=_segment_payload(ref, shift, cam),
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # hook kembar menang lebih dulu
        return None
    return segment


def handle_segment_create(db: Session, settings: Settings, path: str, segment_path: str) -> None:
    cam = camera_by_path(db, settings, path)
    ref, shift = _map_segment(db, settings, cam, segment_path, "create")
    if shift is None or _existing_segment(db, ref.rel_path) is not None:
        return
    segment = _insert_segment(db, ref, shift, cam, "segment_created")
    if segment is not None:
        _start_timers(db, shift, segment)


def _start_timers(db: Session, shift: Shift, segment: RecordingSegment) -> None:
    """Segmen pertama KAMERA WAJAH shift yang merekam memasang jadwal sesi & stop (C7).

    Kamera atas opsional dan bisa menyala belakangan, jadi tidak dipakai sebagai patokan.
    """
    from app.services.lifecycle import mark_first_segment  # hindari impor melingkar

    if segment.camera != Camera.WAJAH.value:
        return
    at = segment.file_start_at or segment.created_at
    if mark_first_segment(db, shift, at, source="hook_segment_create"):
        db.commit()


def handle_segment_complete(
    db: Session, settings: Settings, path: str, segment_path: str, duration: str | None
) -> None:
    cam = camera_by_path(db, settings, path)
    ref, shift = _map_segment(db, settings, cam, segment_path, "complete")
    if shift is None:
        return
    segment = _existing_segment(db, ref.rel_path)
    if segment is None:
        # Hook create terlewat (mis. FastAPI sedang restart): segmen tetap dicatat.
        _insert_segment(db, ref, shift, cam, "segment_created_late")
        segment = _existing_segment(db, ref.rel_path)
        if segment is not None:
            _start_timers(db, shift, segment)
    if segment is None or segment.status == SegmentStatus.COMPLETE.value:
        return  # idempoten

    full_path = settings.resolved_recordings_dir / ref.rel_path
    try:
        size = full_path.stat().st_size
    except OSError:
        size = None
    segment.status = SegmentStatus.COMPLETE.value
    segment.completed_at = utc_now()
    segment.duration_s = parse_go_duration(duration)
    segment.size_bytes = size
    payload = _segment_payload(ref, shift, cam) | {"duration_s": segment.duration_s, "size_bytes": size}
    if size is None:
        payload.setdefault("warnings", []).append("file tidak ditemukan saat segmen selesai")
    record_event(
        db,
        type="segment_completed",
        source=EventSource.MEDIAMTX,
        shift_id=shift.shift_id,
        station_id=cam.station.id,
        payload=payload,
    )
    db.commit()
