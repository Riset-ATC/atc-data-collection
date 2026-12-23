"""Unggah rekaman shift ke Google Drive lewat rclone (22/12), dengan rclone tiruan."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import SessionEvent, Shift, ShiftStatus
from app.services import drive_upload
from test_organize import MIN, T0, finalize_with_segments, make_shift

# rclone tiruan: `copy <src> <remote>: --files-from <list> ...` menyalin file ke FAKE_DRIVE_DIR dan
# menulis log JSON seperti rclone (stats + error). FAKE_RCLONE_MODE: ok | fail | slow.
FAKE = r"""
import json, os, shutil, sys, time
args = sys.argv[1:]
src = args[1]
listing = args[args.index("--files-from") + 1]
folder = args[args.index("--drive-root-folder-id") + 1]
mode = os.environ.get("FAKE_RCLONE_MODE", "ok")
names = [l.strip() for l in open(listing, encoding="utf-8") if l.strip()]
total = sum(os.path.getsize(os.path.join(src, n)) for n in names)
def log(**kw):
    sys.stderr.write(json.dumps(kw) + "\n"); sys.stderr.flush()
if mode == "fail":
    log(level="error", msg="googleapi: Error 403: The user's Drive storage quota has been exceeded.")
    sys.exit(7)
done = 0
for i, n in enumerate(names, 1):
    if mode == "slow":
        time.sleep(0.5)
    dest = os.path.join(os.environ["FAKE_DRIVE_DIR"], folder, n)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(os.path.join(src, n), dest)
    done += os.path.getsize(os.path.join(src, n))
    log(level="notice", msg="stats", stats={"bytes": done, "totalBytes": total, "transfers": i,
        "totalTransfers": len(names), "checks": 0, "speed": 1000.0, "eta": 0, "errors": 0})
"""


@pytest.fixture
def drive(tmp_path, monkeypatch):
    fake = tmp_path / "fake_rclone.py"
    fake.write_text(FAKE, encoding="utf-8")
    conf = tmp_path / "rclone.conf"
    conf.write_text("[atcdrive]\ntype = drive\n", encoding="utf-8")
    out = tmp_path / "drive"
    monkeypatch.setenv("ATC_DRIVE_FOLDER_ID", "FOLDER123")
    monkeypatch.setenv("ATC_RCLONE_CONFIG", str(conf))
    monkeypatch.setenv("ATC_RCLONE_BIN", sys.executable)
    monkeypatch.setenv("FAKE_DRIVE_DIR", str(out))
    monkeypatch.setattr(drive_upload, "_rclone_base", lambda s: [sys.executable, str(fake)])
    monkeypatch.setattr(drive_upload, "uploads", drive_upload.DriveUploads())
    get_settings.cache_clear()
    yield out / "FOLDER123"
    get_settings.cache_clear()


def wait_done(admin_client, sid: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = admin_client.get(f"/api/admin/shifts/{sid}/drive-upload").json()
        if body["job"] and body["job"]["state"] != "running":
            return body
        time.sleep(0.1)
    raise AssertionError("upload tidak selesai")


def finished_shift(admin_client) -> str:
    sid = make_shift(admin_client)
    finalize_with_segments(sid, {"meja1": [T0, T0 + 15 * MIN], "meja2": [T0]}, swap=None)
    return sid


def events(sid: str) -> list[SessionEvent]:
    with Session(get_engine()) as db:
        return list(db.scalars(select(SessionEvent).where(
            SessionEvent.shift_id == sid, SessionEvent.type.like("drive_upload_%")).order_by(SessionEvent.id)))


def test_upload_copies_videos_and_excel_into_shift_folder(admin_client, drive):
    sid = finished_shift(admin_client)
    before = admin_client.get(f"/api/admin/shifts/{sid}/drive-upload").json()
    assert before["configured"] is True and before["job"] is None
    assert before["folder_url"] == "https://drive.google.com/drive/folders/FOLDER123"

    r = admin_client.post(f"/api/admin/shifts/{sid}/drive-upload")
    assert r.status_code == 202, r.text
    body = wait_done(admin_client, sid)
    job = body["job"]
    assert job["state"] == "done", job
    assert job["phase"] == "excel" and job["total_files"] == 4  # 3 video + Excel
    assert job["uploaded_files"] == 4 and job["skipped_files"] == 0, "total dua tahap, bukan tahap terakhir saja"
    root = get_settings().resolved_recordings_dir
    uploaded = sorted(p.relative_to(drive).as_posix() for p in drive.rglob("*") if p.is_file())
    videos = sorted(p.relative_to(root).as_posix() for p in (root / sid).glob("*.mp4"))
    assert [u for u in uploaded if u.endswith(".mp4")] == videos, "struktur folder sama dengan di server"
    assert any(u.startswith(f"{sid}/") and u.endswith(".xlsx") for u in uploaded)
    assert [e.type for e in events(sid)] == ["drive_upload_started", "drive_upload_finished"]
    assert events(sid)[-1].payload["transfers"] == 4
    assert body["last"]["type"] == "drive_upload_finished" and body["last"]["interrupted"] is False


def test_failure_message_is_reported(admin_client, drive, monkeypatch):
    monkeypatch.setenv("FAKE_RCLONE_MODE", "fail")
    sid = finished_shift(admin_client)
    admin_client.post(f"/api/admin/shifts/{sid}/drive-upload")
    job = wait_done(admin_client, sid)["job"]
    assert job["state"] == "failed" and "storage quota" in job["messages"][0]
    assert events(sid)[-1].type == "drive_upload_failed"


def test_only_one_upload_at_a_time_and_cancel(admin_client, drive, monkeypatch):
    monkeypatch.setenv("FAKE_RCLONE_MODE", "slow")
    first, second = finished_shift(admin_client), finished_shift(admin_client)
    assert admin_client.post(f"/api/admin/shifts/{first}/drive-upload").status_code == 202
    r = admin_client.post(f"/api/admin/shifts/{second}/drive-upload")
    assert r.status_code == 409 and first in r.json()["detail"]
    admin_client.post(f"/api/admin/shifts/{first}/drive-upload/cancel")
    assert wait_done(admin_client, first)["job"]["state"] == "cancelled"
    assert events(first)[-1].type == "drive_upload_cancelled"


def test_refused_when_not_configured_recording_or_empty(admin_client, drive, monkeypatch):
    sid = finished_shift(admin_client)
    monkeypatch.setenv("ATC_DRIVE_FOLDER_ID", "")
    get_settings.cache_clear()
    body = admin_client.get(f"/api/admin/shifts/{sid}/drive-upload").json()
    assert body["configured"] is False and "ATC_DRIVE_FOLDER_ID" in body["reason"]
    r = admin_client.post(f"/api/admin/shifts/{sid}/drive-upload")
    assert r.status_code == 503 and "belum siap" in r.json()["detail"]

    monkeypatch.setenv("ATC_DRIVE_FOLDER_ID", "FOLDER123")
    get_settings.cache_clear()
    with Session(get_engine()) as db:
        db.get(Shift, sid).status = ShiftStatus.RECORDING.value
        db.commit()
    assert admin_client.post(f"/api/admin/shifts/{sid}/drive-upload").status_code == 409
    empty = make_shift(admin_client)
    assert admin_client.post(f"/api/admin/shifts/{empty}/drive-upload").status_code == 404


def test_interrupted_upload_is_reported_after_restart(admin_client, drive):
    sid = finished_shift(admin_client)
    with Session(get_engine()) as db:
        from app.models import EventSource
        from app.services.events import record_event

        record_event(db, type="drive_upload_started", source=EventSource.ADMIN, shift_id=sid, payload={})
        db.commit()
    body = admin_client.get(f"/api/admin/shifts/{sid}/drive-upload").json()
    assert body["job"] is None and body["last"]["interrupted"] is True


def test_requires_admin(admin_client):
    anon = TestClient(admin_client.app)
    assert anon.get("/api/admin/shifts/SH-00000000/drive-upload").status_code == 401
    assert anon.post("/api/admin/shifts/SH-00000000/drive-upload").status_code == 401


def test_job_parses_rclone_json_log():
    job = drive_upload.Job(shift_id="SH-1", folder="x", total_files=1, planned_bytes=10)
    job.feed(json.dumps({"level": "notice", "stats": {"bytes": 5, "totalBytes": 10, "transfers": 0,
                                                      "totalTransfers": 1, "speed": 2.5, "eta": 2, "errors": 0}}))
    job.feed("bukan json")
    job.feed(json.dumps({"level": "error", "msg": "Failed to copy: timeout\n"}))
    assert (job.bytes, job.total_bytes, job.speed, job.eta) == (5, 10, 2.5, 2)
    assert job.messages == ["Failed to copy: timeout"]
