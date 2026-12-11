"""Kamera per meja dari dashboard.

Folder `/dev/v4l/by-path` dan `/sys/class/video4linux` ditiru di folder sementara, sehingga tes
berjalan di Windows maupun Linux tanpa kamera sungguhan.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import Shift, ShiftStatus
from app.services import cameras

P1 = "pci-0000:00:14.0-usb-0:3:1.0"
P2 = "pci-0000:00:14.0-usb-0:4:1.0"


@pytest.fixture
def fake_v4l(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    by_path = tmp_path / "by-path"
    sysfs = tmp_path / "video4linux"
    dev = tmp_path / "dev"
    for d in (by_path, sysfs, dev):
        d.mkdir()
    for idx, (port, name) in enumerate([(P1, "OBSBOT Tiny 2"), (P2, "OBSBOT Tiny 2 StreamCam")]):
        node = dev / f"video{idx * 2}"
        node.write_text("")
        (sysfs / node.name).mkdir()
        (sysfs / node.name / "name").write_text(name + "\n")
        _link(by_path / f"{port}-video-index0", node)
        # udev baru: symlink kedua (`usbv2`) ke node yang sama — harus tidak muncul dua kali.
        _link(by_path / f"{port.replace('-usb-', '-usbv2-')}-video-index0", node)
        meta = dev / f"video{idx * 2 + 1}"
        meta.write_text("")
        _link(by_path / f"{port}-video-index1", meta)  # node metadata: diabaikan
    monkeypatch.setenv("ATC_V4L_BY_PATH_DIR", str(by_path))
    monkeypatch.setenv("ATC_SYSFS_VIDEO_DIR", str(sysfs))
    get_settings.cache_clear()
    return {"by_path": by_path, "cam1": str(by_path / f"{P1}-video-index0"), "cam2": str(by_path / f"{P2}-video-index0")}


def _link(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("symlink tidak diizinkan di sistem ini (Windows tanpa Developer Mode)")


def test_list_devices_reads_by_path_and_sysfs(fake_v4l):
    devices = cameras.list_devices(get_settings())
    assert [d.path for d in devices] == [fake_v4l["cam1"], fake_v4l["cam2"]], "hanya -video-index0"
    assert devices[0].name == "OBSBOT Tiny 2" and devices[0].usb_port == P1
    assert devices[0].video_node.endswith("video0")


def test_no_by_path_folder_means_unsupported(app_db, monkeypatch, tmp_path):
    monkeypatch.setenv("ATC_V4L_BY_PATH_DIR", str(tmp_path / "tidak-ada"))
    get_settings.cache_clear()
    assert cameras.list_devices(get_settings()) == []


def test_assign_via_api_writes_file_and_validates(admin_client, fake_v4l):
    r = admin_client.get("/api/admin/cameras")
    assert r.status_code == 200
    body = r.json()
    assert body["supported"] is True and len(body["devices"]) == 2 and body["locked_by_shift"] is None
    # Satu baris per kamera: wajah + atas per meja
    assert [s["station"] for s in body["stations"]] == ["meja1", "meja1_atas", "meja2", "meja2_atas"]
    assert [s["label"] for s in body["stations"]][:2] == ["Meja 1 · Wajah", "Meja 1 · Atas"]
    assert [s["device"] for s in body["stations"]] == [None] * 4

    r = admin_client.put("/api/admin/cameras/meja1", json={"device": fake_v4l["cam1"]})
    assert r.status_code == 200, r.text
    assert r.json()["stations"][0] == {"station": "meja1", "label": "Meja 1 · Wajah", "station_name": "meja1",
                                       "camera": "wajah", "device": fake_v4l["cam1"], "device_detected": True,
                                       "mic": None, "mic_detected": True, "mic_auto": None}
    text = get_settings().camera_devices_file.read_text(encoding="utf-8")
    assert f"ATC_CAM_MEJA1={fake_v4l['cam1']}" in text

    # Satu kamera tidak boleh dipakai dua meja; perangkat tak terdeteksi ditolak.
    assert admin_client.put("/api/admin/cameras/meja2", json={"device": fake_v4l["cam1"]}).status_code == 409
    assert admin_client.put("/api/admin/cameras/meja2", json={"device": "/dev/video9"}).status_code == 422
    assert admin_client.put("/api/admin/cameras/meja9", json={"device": fake_v4l["cam2"]}).status_code == 404
    r = admin_client.put("/api/admin/cameras/meja1_atas", json={"device": fake_v4l["cam1"]})
    assert r.status_code == 409 and "Meja 1 · Wajah" in r.json()["detail"]
    assert admin_client.put("/api/admin/cameras/meja2", json={"device": fake_v4l["cam2"]}).status_code == 200

    # Kosongkan pilihan meja1.
    r = admin_client.put("/api/admin/cameras/meja1", json={"device": None})
    assert r.json()["stations"][0]["device"] is None
    assert "MEJA1" not in get_settings().camera_devices_file.read_text(encoding="utf-8")

    # Kamera yang dipilih lalu dicabut: tetap tersimpan, ditandai tidak terdeteksi.
    os.remove(fake_v4l["cam2"])
    st = admin_client.get("/api/admin/cameras").json()
    assert st["stations"][2]["device"] == fake_v4l["cam2"] and st["stations"][2]["device_detected"] is False

    # Kamera atas disimpan dengan nama path-nya sendiri.
    admin_client.put("/api/admin/cameras/meja2", json={"device": None})
    admin_client.put("/api/admin/cameras/meja1", json={"device": None})
    assert admin_client.put("/api/admin/cameras/meja1_atas", json={"device": fake_v4l["cam1"]}).status_code == 200
    assert f"ATC_CAM_MEJA1_ATAS={fake_v4l['cam1']}" in get_settings().camera_devices_file.read_text(encoding="utf-8")
    assert cameras.read_assignments(get_settings()) == {"meja1_atas": fake_v4l["cam1"]}


def test_assign_locked_while_recording(admin_client, fake_v4l):
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    sid = admin_client.post("/api/admin/shifts", json={"label": "Rekam", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]
    with Session(get_engine()) as db:
        db.get(Shift, sid).status = ShiftStatus.RECORDING.value
        db.commit()
    assert admin_client.get("/api/admin/cameras").json()["locked_by_shift"] == sid
    r = admin_client.put("/api/admin/cameras/meja1", json={"device": fake_v4l["cam1"]})
    assert r.status_code == 409 and "sedang merekam" in r.json()["detail"]
    assert not get_settings().camera_devices_file.exists()


def test_cameras_require_login(client, admin):
    assert client.get("/api/admin/cameras").status_code == 401
    assert client.put("/api/admin/cameras/meja1", json={"device": None}).status_code == 401


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc hanya ada di Linux")
def test_restart_station_capture_ignores_unrelated_processes():
    assert cameras.restart_station_capture("meja-yang-tidak-ada") == 0


def test_restart_station_capture_without_proc(tmp_path):
    assert cameras.restart_station_capture("meja1", proc_dir=tmp_path / "tidak-ada") == 0


def test_restart_station_capture_does_not_touch_top_camera(tmp_path, monkeypatch):
    """`meja1` tidak boleh ikut mematikan FFmpeg/skrip `meja1_atas` (dan sebaliknya)."""
    procs = {
        "101": ["/bin/bash", "/opt/atc-data-collection/deploy/atc-camera.sh", "meja1", "8554"],
        "102": ["ffmpeg", "-i", "/dev/video0", "-f", "rtsp", "rtsp://127.0.0.1:8554/meja1"],
        "201": ["/bin/bash", "/opt/atc-data-collection/deploy/atc-camera.sh", "meja1_atas", "8554"],
        "202": ["ffmpeg", "-i", "/dev/video2", "-f", "rtsp", "rtsp://127.0.0.1:8554/meja1_atas"],
    }
    for pid, args in procs.items():
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "cmdline").write_bytes(b"\0".join(a.encode() for a in args) + b"\0")
    killed: list[int] = []
    monkeypatch.setattr(cameras.os, "kill", lambda pid, sig: killed.append(pid))
    assert cameras.restart_station_capture("meja1", proc_dir=tmp_path) == 2 and sorted(killed) == [101, 102]
    killed.clear()
    assert cameras.restart_station_capture("meja1_atas", proc_dir=tmp_path) == 2 and sorted(killed) == [201, 202]


# ---- Kamera jarak jauh (khusus uji, ATC_REMOTE_CAMERA) ----------------------------


def test_remote_camera_hidden_by_default(admin_client):
    devices = admin_client.get("/api/admin/cameras").json()["devices"]
    assert all(not d["path"].startswith("remote:") for d in devices)
    assert admin_client.put("/api/admin/cameras/meja1", json={"device": "remote:jauh1"}).status_code == 422


def test_remote_camera_selectable_when_enabled(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_REMOTE_CAMERA", "true")
    get_settings.cache_clear()
    devices = admin_client.get("/api/admin/cameras").json()["devices"]
    assert {"path": "remote:jauh1", "video_node": "", "name": "Kamera jarak jauh 1", "usb_port": ""} in devices
    r = admin_client.put("/api/admin/cameras/meja1", json={"device": "remote:jauh1"})
    assert r.status_code == 200, r.text
    assert "ATC_CAM_MEJA1=remote:jauh1" in get_settings().camera_devices_file.read_text(encoding="utf-8")
    assert r.json()["stations"][0]["device_detected"] is True
    # Satu sumber hanya untuk satu kamera meja; nilai lain berawalan remote: ditolak (file di-source bash)
    assert admin_client.put("/api/admin/cameras/meja2", json={"device": "remote:jauh1"}).status_code == 409
    for bad in ("remote:jauh2", "remote:jauh1;reboot", "remote:"):
        assert admin_client.put("/api/admin/cameras/meja2", json={"device": bad}).status_code == 422
