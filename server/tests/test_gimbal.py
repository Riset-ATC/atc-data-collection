"""Gimbal kamera (24/12): konsol, posisi tersimpan, dan pemulihan otomatis, dengan v4l2-ctl tiruan.

Kamera tiruan = file biasa; keadaan kontrolnya di FAKE_V4L2_STATE (JSON per path perangkat).
"""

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
from app.services import gimbal

LOCAL = ("127.0.0.1", 50123)

# `-d DEV --info --list-ctrls` mencetak seperti v4l2-ctl; `-d DEV -c a=1,b=2` mengubah nilai.
FAKE = r"""
import json, os, sys
args = sys.argv[1:]
state_file = os.environ["FAKE_V4L2_STATE"]
state = json.load(open(state_file, encoding="utf-8"))
dev = args[args.index("-d") + 1]
cam = state.get(dev)
if cam is None:
    sys.stderr.write(f"Cannot open device {dev}\n"); sys.exit(1)
if "-c" in args:
    for pair in args[args.index("-c") + 1].split(","):
        name, value = pair.split("=")
        if name not in cam["controls"]:
            sys.stderr.write(f"unknown control '{name}'\n"); sys.exit(1)
        cam["controls"][name]["value"] = int(value)
    json.dump(state, open(state_file, "w", encoding="utf-8"))
    with open(os.environ["FAKE_V4L2_LOG"], "a", encoding="utf-8") as log:
        log.write(dev + " " + args[args.index("-c") + 1] + "\n")
else:
    print("Driver Info:\n\tDriver name      : uvcvideo\n\tCard type        : " + cam["name"])
    print("\nUser Controls\n\n                     brightness 0x00980900 (int)    : min=0 max=100 step=1 default=50 value=50")
    print("\nCamera Controls\n")
    for name, c in cam["controls"].items():
        print(f"{name:>31} 0x009a0908 (int)    : min={c['min']} max={c['max']} step={c['step']} "
              f"default=0 value={c['value']} flags=has-min-max")
"""

GIMBAL = {
    "pan_absolute": {"min": -468000, "max": 468000, "step": 3600, "value": 0},
    "tilt_absolute": {"min": -324000, "max": 324000, "step": 7200, "value": 0},
    "zoom_absolute": {"min": 0, "max": 100, "step": 1, "value": 0},
}


@pytest.fixture
def cams(tmp_path, monkeypatch, app_db):
    """meja1 = OBSBOT Tiny 2 Lite (gimbal), meja1_atas = webcam biasa, meja2 = belum dipilih."""
    fake = tmp_path / "fake_v4l2ctl.py"
    fake.write_text(FAKE, encoding="utf-8")
    face, top = tmp_path / "video0", tmp_path / "video2"
    face.write_text("")
    top.write_text("")
    state = tmp_path / "v4l2.json"
    state.write_text(json.dumps({
        str(face): {"name": "OBSBOT Tiny 2 Lite", "controls": json.loads(json.dumps(GIMBAL))},
        str(top): {"name": "Rexus SW-10 Webcam", "controls": {}},
    }), encoding="utf-8")
    log = tmp_path / "v4l2.log"
    monkeypatch.setenv("FAKE_V4L2_STATE", str(state))
    monkeypatch.setenv("FAKE_V4L2_LOG", str(log))
    monkeypatch.setenv("ATC_CAMERA_BACKEND", "v4l")
    monkeypatch.setenv("ATC_GIMBAL_RESTORE_DELAY_S", "0.05")
    monkeypatch.setenv("ATC_GIMBAL_RESTORE_RETRY_S", "0.05")
    get_settings.cache_clear()
    monkeypatch.setattr(gimbal, "_v4l2ctl_base", lambda settings: [sys.executable, str(fake)])
    settings = get_settings()
    settings.camera_devices_file.parent.mkdir(parents=True, exist_ok=True)
    settings.camera_devices_file.write_text(f"ATC_CAM_MEJA1={face}\nATC_CAM_MEJA1_ATAS={top}\n", encoding="utf-8")

    def value(name: str, dev: Path = face) -> int:
        return json.loads(state.read_text(encoding="utf-8"))[str(dev)]["controls"][name]["value"]

    def rename(name: str) -> None:
        data = json.loads(state.read_text(encoding="utf-8"))
        data[str(face)]["name"] = name
        state.write_text(json.dumps(data), encoding="utf-8")

    return {"face": face, "value": value, "rename": rename, "log": log}


def events(type_: str) -> list[SessionEvent]:
    with Session(get_engine()) as db:
        return list(db.scalars(select(SessionEvent).where(SessionEvent.type == type_).order_by(SessionEvent.id)))


def wait_for(cond, timeout: float = 5.0) -> None:  # noqa: ANN001
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError("kondisi tidak terpenuhi")


def test_parse_probe_reads_real_v4l2ctl_output():
    out = (
        "Driver Info:\n\tCard type        : OBSBOT Tiny 2 Lite: OBSBOT Tiny\n\nCamera Controls\n\n"
        "                   pan_absolute 0x009a0908 (int)    : min=-468000 max=468000 step=3600 default=0 value=-9180 flags=has-min-max\n"
        "                  tilt_absolute 0x009a0909 (int)    : min=-324000 max=324000 step=7200 default=0 value=4284 flags=has-min-max\n"
        "                 focus_absolute 0x009a090a (int)    : min=0 max=100 step=1 default=0 value=0 flags=inactive, has-min-max\n"
        "                  zoom_absolute 0x009a090d (int)    : min=0 max=100 step=1 default=0 value=0 flags=has-min-max\n"
    )
    p = gimbal.parse_probe(out)
    assert p.name == "OBSBOT Tiny 2 Lite" and p.has_gimbal, "nama antarmuka setelah ': ' dibuang"
    assert set(p.controls) == {"pan_absolute", "tilt_absolute", "zoom_absolute"}
    assert p.controls["pan_absolute"].value == -9180 and p.controls["tilt_absolute"].step == 7200
    # Pembulatan ke step dari min, lalu dibatasi ke rentang kamera
    assert p.controls["tilt_absolute"].clamp(10000) == 7200 and p.controls["pan_absolute"].clamp(10**7) == 468000


def test_status_lists_gimbal_only_for_cameras_that_have_one(admin_client, cams):
    body = admin_client.get("/api/admin/gimbal").json()
    assert body["supported"] is True and body["locked_by_shift"] is None
    by_path = {c["path"]: c for c in body["cameras"]}
    face = by_path["meja1"]
    assert face["available"] is True and face["name"] == "OBSBOT Tiny 2 Lite"
    assert face["position"] == {"pan_deg": 0.0, "tilt_deg": 0.0, "zoom": 0}
    assert face["limits"]["pan"] == {"min": -130.0, "max": 130.0, "step": 1.0}
    assert by_path["meja1_atas"]["available"] is False and "tidak punya gimbal" in by_path["meja1_atas"]["reason"]
    assert by_path["meja2"]["available"] is False and "Belum ada kamera" in by_path["meja2"]["reason"]


def test_move_relative_absolute_and_center(admin_client, cams):
    r = admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 5, "relative": True})
    assert r.status_code == 200, r.text
    assert cams["value"]("pan_absolute") == 5 * 3600 and r.json()["position"]["pan_deg"] == 5.0
    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 5, "tilt_deg": 3, "relative": True})
    assert cams["value"]("pan_absolute") == 10 * 3600
    assert cams["value"]("tilt_absolute") == 7200, "tilt OBSBOT Tiny ber-step 2°: 3° dibulatkan ke 2°"
    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 200, "zoom": 40})
    assert cams["value"]("pan_absolute") == 468000 and cams["value"]("zoom_absolute") == 40, "dibatasi ke rentang kamera"
    r = admin_client.post("/api/admin/gimbal/meja1/center")
    assert r.json()["position"]["pan_deg"] == 0 and r.json()["position"]["tilt_deg"] == 0
    assert cams["value"]("zoom_absolute") == 40, "Tengah tidak mengubah zoom"
    moved = events("gimbal_moved")
    assert len(moved) == 4 and moved[0].payload["pan_deg"] == 5.0 and moved[0].payload["relative"] is True

    assert admin_client.post("/api/admin/gimbal/meja1_atas/move", json={"pan_deg": 1}).status_code == 409
    assert admin_client.post("/api/admin/gimbal/meja2/move", json={"pan_deg": 1}).status_code == 409
    assert admin_client.post("/api/admin/gimbal/meja9/move", json={"pan_deg": 1}).status_code == 404


def test_preset_save_restore_and_clear(admin_client, cams):
    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": -12, "tilt_deg": 6, "zoom": 20})
    r = admin_client.post("/api/admin/gimbal/meja1/preset")
    assert r.status_code == 200, r.text
    preset = r.json()["preset"]
    assert (preset["pan_deg"], preset["tilt_deg"], preset["zoom"]) == (-12.0, 6.0, 20)
    assert preset["camera_name"] == "OBSBOT Tiny 2 Lite"
    assert json.loads(gimbal.presets_file(get_settings()).read_text(encoding="utf-8"))["meja1"]["pan_deg"] == -12.0

    admin_client.post("/api/admin/gimbal/meja1/center")
    r = admin_client.post("/api/admin/gimbal/meja1/restore")
    assert r.status_code == 200, r.text
    assert (cams["value"]("pan_absolute"), cams["value"]("tilt_absolute"), cams["value"]("zoom_absolute")) == (-12 * 3600, 6 * 3600, 20)
    assert events("gimbal_restored")[-1].payload["reason"] == "manual"

    r = admin_client.delete("/api/admin/gimbal/meja1/preset")
    assert r.json()["preset"] is None and len(events("gimbal_preset_cleared")) == 1
    assert admin_client.post("/api/admin/gimbal/meja1/restore").status_code == 404


def test_recording_blocks_console_but_allows_restore_and_save(admin_client, cams):
    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 8})
    admin_client.post("/api/admin/gimbal/meja1/preset")
    a = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    b = admin_client.post("/api/admin/subjects", json={}).json()["subject_id"]
    sid = admin_client.post("/api/admin/shifts", json={"label": "Rekam", "assignments": {"meja1": a, "meja2": b}}).json()["shift_id"]
    with Session(get_engine()) as db:
        db.get(Shift, sid).status = ShiftStatus.RECORDING.value
        db.commit()
    assert admin_client.get("/api/admin/gimbal").json()["locked_by_shift"] == sid
    r = admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 1, "relative": True})
    assert r.status_code == 409 and "sedang merekam" in r.json()["detail"]
    assert admin_client.post("/api/admin/gimbal/meja1/center").status_code == 409
    assert cams["value"]("pan_absolute") == 8 * 3600, "posisi tidak berubah saat merekam"

    restored = admin_client.post("/api/admin/gimbal/meja1/restore")
    assert restored.status_code == 200
    assert events("gimbal_restored")[-1].shift_id == sid, "pemulihan saat merekam tercatat di shift"
    assert admin_client.post("/api/admin/gimbal/meja1/preset").status_code == 200


def test_restore_refuses_a_different_camera_on_the_same_port(admin_client, cams):
    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 15})
    admin_client.post("/api/admin/gimbal/meja1/preset")
    admin_client.post("/api/admin/gimbal/meja1/center")
    cams["rename"]("OBSBOT Tiny")  # kabel tertukar: kamera lain di port yang sama
    r = admin_client.post("/api/admin/gimbal/meja1/restore")
    assert r.status_code == 409 and "bukan OBSBOT Tiny 2 Lite" in r.json()["detail"]
    assert cams["value"]("pan_absolute") == 0
    state = admin_client.get("/api/admin/gimbal").json()["cameras"][0]
    assert "Kabel tertukar" in state["reason"]


def test_stream_available_restores_saved_position_automatically(admin_client, cams):
    hooks = TestClient(admin_client.app, client=LOCAL)
    assert hooks.post("/internal/mediamtx/hooks/available", params={"path": "meja1"}).status_code == 204
    time.sleep(0.3)
    assert events("gimbal_restored") == [], "tanpa posisi tersimpan tidak ada pemulihan"

    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": -20, "tilt_deg": 10})
    admin_client.post("/api/admin/gimbal/meja1/preset")
    admin_client.post("/api/admin/gimbal/meja1/center")  # tiru gimbal kembali ke tengah setelah kalibrasi
    assert hooks.post("/internal/mediamtx/hooks/available", params={"path": "meja1"}).status_code == 204
    wait_for(lambda: len(events("gimbal_restored")) == 2)
    assert cams["value"]("pan_absolute") == -20 * 3600 and cams["value"]("tilt_absolute") == 10 * 3600
    first = events("gimbal_restored")[0]
    assert first.source == "system" and first.payload["reason"] == "stream_available#1"


def test_auto_restore_failure_is_recorded_once(admin_client, cams):
    admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 4})
    admin_client.post("/api/admin/gimbal/meja1/preset")
    cams["face"].unlink()  # kamera tercabut lagi sebelum sempat dipulihkan
    hooks = TestClient(admin_client.app, client=LOCAL)
    hooks.post("/internal/mediamtx/hooks/available", params={"path": "meja1"})
    wait_for(lambda: len(events("gimbal_restore_failed")) == 1)
    time.sleep(0.2)
    assert len(events("gimbal_restore_failed")) == 1 and events("gimbal_restored") == []
    assert "tidak terdeteksi" in events("gimbal_restore_failed")[0].payload["error"]


def test_unsupported_on_windows_backend(admin_client, monkeypatch):
    monkeypatch.setenv("ATC_CAMERA_BACKEND", "dshow")
    get_settings.cache_clear()
    body = admin_client.get("/api/admin/gimbal").json()
    assert body["supported"] is False and body["cameras"] == []
    assert admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 1}).status_code == 409


def test_gimbal_requires_login(client, admin):
    assert client.get("/api/admin/gimbal").status_code == 401
    assert client.post("/api/admin/gimbal/meja1/center").status_code == 401


def test_single_camera_endpoint_used_by_the_dashboard_card(admin_client, cams):
    body = admin_client.get("/api/admin/gimbal/meja1").json()
    assert body["supported"] is True and body["available"] is True and body["locked_by_shift"] is None
    moved = admin_client.post("/api/admin/gimbal/meja1/move", json={"tilt_deg": -4}).json()
    assert moved["locked_by_shift"] is None and moved["position"]["tilt_deg"] == -4.0
    assert admin_client.get("/api/admin/gimbal/meja9").status_code == 404


def test_every_action_response_keeps_the_panel_visible(admin_client, cams):
    """Dashboard menyembunyikan panel bila `supported`/`available` tidak true (panel berkedip, 24/12)."""
    admin_client.post("/api/admin/gimbal/meja1/preset")
    responses = [
        admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 5, "relative": True}),
        admin_client.post("/api/admin/gimbal/meja1/center"),
        admin_client.post("/api/admin/gimbal/meja1/preset"),
        admin_client.post("/api/admin/gimbal/meja1/restore"),
        admin_client.delete("/api/admin/gimbal/meja1/preset"),
        admin_client.get("/api/admin/gimbal/meja1"),
    ]
    for r in responses:
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["supported"] is True and body["available"] is True and body["position"] is not None, body


def test_held_button_moves_in_steps_and_logs_one_event(admin_client, cams):
    """Tombol ditahan (24/12): langkah perantara tanpa event, satu event posisi akhir saat dilepas."""
    for _ in range(4):
        r = admin_client.post("/api/admin/gimbal/meja1/move", json={"pan_deg": 5, "relative": True, "record": False})
        assert r.status_code == 200, r.text
    assert cams["value"]("pan_absolute") == 20 * 3600 and events("gimbal_moved") == []
    released = admin_client.post("/api/admin/gimbal/meja1/move", json={"relative": True})
    assert released.status_code == 200 and cams["value"]("pan_absolute") == 20 * 3600, "lepas tombol tidak menggeser"
    moved = events("gimbal_moved")
    assert len(moved) == 1 and moved[0].payload["pan_deg"] == 20.0
