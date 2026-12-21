"""Unduh semua hasil rekaman shift sebagai ZIP (21/12)."""

from __future__ import annotations

import io
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import RecordingSegment, SegmentStatus, Shift, ShiftStatus
from app.services import recording_export
from test_organize import MIN, T0, finalize_with_segments, make_shift, run


def download(admin_client, shift_id: str):  # noqa: ANN201
    return admin_client.get(f"/api/admin/shifts/{shift_id}/recordings.zip")


def test_zip_contains_all_videos_manifest_and_excel(admin_client):
    sid = make_shift(admin_client)
    starts = [T0, T0 + 15 * MIN]
    finalize_with_segments(sid, {"meja1": starts, "meja2": starts}, swap=None)
    run(sid)  # dirapikan ke <tanggal>_<label>/Sesi1/MejaN/
    root = get_settings().resolved_recordings_dir
    (root / "2026-11-22_SHIFT_1" / "manifest.json").write_text('{"shift": "uji"}', encoding="utf-8")

    r = download(admin_client, sid)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert 'filename="2026-11-22_SHIFT_1_rekaman.zip"' in r.headers["content-disposition"]
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    assert zf.testzip() is None, "semua entri utuh (CRC cocok)"
    names = set(zf.namelist())
    videos = {n for n in names if n.endswith(".mp4")}
    on_disk = {p.relative_to(root).as_posix() for p in (root / "2026-11-22_SHIFT_1").rglob("*.mp4")}
    assert len(on_disk) == 4 and videos == on_disk, "semua video shift, struktur Sesi/Meja dipertahankan"
    assert all("/Sesi1/" in n for n in videos)
    assert "2026-11-22_SHIFT_1/manifest.json" in names
    assert any(n.startswith("2026-11-22_SHIFT_1/") and n.endswith(".xlsx") for n in names), names
    # Isi file video sama persis dengan file di server
    sample = sorted(videos)[0]
    assert zf.read(sample) == (root / sample).read_bytes()
    assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist()), "video tidak dikompresi ulang"
    assert int(r.headers["x-recording-bytes"]) >= sum(i.file_size for i in zf.infolist() if i.filename.endswith(".mp4"))


def test_large_file_is_streamed_in_chunks(admin_client):
    sid = make_shift(admin_client)
    finalize_with_segments(sid, {"meja1": [T0]}, swap=None)
    root = get_settings().resolved_recordings_dir
    big = next((root / sid).glob("meja1_*.mp4"))
    payload = bytes(range(256)) * (3 * recording_export.CHUNK // 256 + 7)  # > 3 potongan
    big.write_bytes(payload)
    with Session(get_engine(), expire_on_commit=False) as db:
        plan = recording_export.plan_export(db, get_settings(), sid)
    chunks = [c for c in recording_export.stream_zip(plan) if c]
    assert len(chunks) > 3, "dikirim bertahap, tidak ditampung utuh di memori"
    zf = zipfile.ZipFile(io.BytesIO(b"".join(chunks)))
    assert zf.read(f"{sid}/{big.name}") == payload


def test_rejected_while_recording_and_without_files(admin_client):
    sid = make_shift(admin_client)
    r = download(admin_client, sid)
    assert r.status_code == 404 and "belum punya file rekaman" in r.json()["detail"]
    with Session(get_engine()) as db:
        db.get(Shift, sid).status = ShiftStatus.RECORDING.value
        db.commit()
    r = download(admin_client, sid)
    assert r.status_code == 409 and "masih merekam" in r.json()["detail"]
    assert download(admin_client, "SH-00000000").status_code == 404


def test_paths_outside_recordings_dir_are_never_included(admin_client, tmp_path):
    sid = make_shift(admin_client)
    finalize_with_segments(sid, {"meja1": [T0]}, swap=None)
    secret = get_settings().resolved_recordings_dir.parent / "rahasia.txt"
    secret.write_text("jangan ikut", encoding="utf-8")
    with Session(get_engine()) as db:
        from sqlalchemy import select

        from app.models import Station

        st = db.scalars(select(Station).where(Station.name == "meja1")).one()
        db.add(RecordingSegment(shift_id=sid, station_id=st.id, file_path="../rahasia.txt",
                                status=SegmentStatus.COMPLETE.value, file_start_at=T0))
        db.commit()
    names = zipfile.ZipFile(io.BytesIO(download(admin_client, sid).content)).namelist()
    assert not any("rahasia" in n for n in names) and all(n.startswith(f"{sid}/") for n in names)


def test_requires_admin(admin_client):
    assert TestClient(admin_client.app).get("/api/admin/shifts/SH-00000000/recordings.zip").status_code == 401
