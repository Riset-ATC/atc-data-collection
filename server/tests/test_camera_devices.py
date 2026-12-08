"""Deteksi kamera/mikrofon Windows (DirectShow) dan mikrofon Linux, pilihan mic, dan perintah FFmpeg.

Keluaran FFmpeg dan `/proc/asound` ditiru, sehingga tidak ada perangkat yang dibuka.
"""

from __future__ import annotations

import pytest

from app import camera_capture
from app.config import get_settings
from app.services import cameras

BUILTIN = r"@device_pnp_\\?\usb#vid_0408&pid_5425&mi_00#6&2c366651&0&0000#{65e8773d}\global"
USB = r"@device_pnp_\\?\usb#vid_1111&pid_2222&mi_00#7&aaaa&0&0000#{65e8773d}\global"
MIC = r"@device_cm_{33D9A762}\wave_{9927A1B9}"
USB_MIC = r"@device_cm_{33D9A762}\wave_{BBBB}"


def listing(*devices: tuple[str, str, str]) -> str:
    return "\n".join(
        f'[in#0 @ 000001] "{name}" ({kind})\n[in#0 @ 000001]   Alternative name "{device_id}"'
        for name, device_id, kind in devices
    ) + "\nError opening input file dummy.\n"


LAPTOP = (("HP Wide Vision HD Camera", BUILTIN, "video"),
          ("OBS Virtual Camera", r"@device_sw_{860B}\{A3FC}", "none"),
          ("Microphone Array (Intel® Smart Sound)", MIC, "audio"))
WITH_USB = (*LAPTOP, ("OBSBOT Tiny 2", USB, "video"), ("Microphone (OBSBOT Tiny 2 Microphone)", USB_MIC, "audio"))


@pytest.fixture
def windows(monkeypatch):
    """Backend DirectShow dengan daftar perangkat tiruan."""
    state = {"devices": LAPTOP}
    monkeypatch.setenv("ATC_CAMERA_BACKEND", "dshow")
    get_settings.cache_clear()
    monkeypatch.setattr(cameras, "find_ffmpeg", lambda settings: "ffmpeg")
    monkeypatch.setattr(cameras, "_dshow_devices", lambda settings: cameras.parse_dshow(listing(*state["devices"])))
    return state


def test_dshow_listing_keeps_real_cameras_and_microphones(windows):
    devices, mics = cameras.detect(get_settings())
    assert [(d.name, d.path) for d in devices] == [("HP Wide Vision HD Camera", BUILTIN)], "kamera virtual diabaikan"
    assert [(m.name, m.id) for m in mics] == [("Microphone Array (Intel® Smart Sound)", MIC)]


def test_identical_camera_names_are_told_apart(windows):
    windows["devices"] = (("Webcam", BUILTIN, "video"), ("Webcam", USB, "video"))
    ports = [d.usb_port for d in cameras.list_devices(get_settings())]
    assert ports == ["6&2c366651&0&0000", "7&aaaa&0&0000"]


def test_auto_mic(windows):
    devices, mics = cameras.detect(get_settings())
    assert cameras.auto_mic(devices[0], devices, mics).id == MIC, "laptop: satu kamera, satu mic"
    windows["devices"] = WITH_USB
    devices, mics = cameras.detect(get_settings())
    by_name = {d.name: d for d in devices}
    assert cameras.auto_mic(by_name["OBSBOT Tiny 2"], devices, mics).id == USB_MIC
    assert cameras.auto_mic(by_name["HP Wide Vision HD Camera"], devices, mics) is None, "tidak menebak"


def test_choose_camera_and_mic_through_api(windows, admin_client):
    windows["devices"] = WITH_USB
    body = admin_client.get("/api/admin/cameras").json()
    assert body["supported"] is True and body["backend"] == "dshow"
    assert len(body["devices"]) == 2 and len(body["mics"]) == 2

    def put(station: str, **payload):  # noqa: ANN202
        return admin_client.put(f"/api/admin/cameras/{station}", json=payload)

    row = put("meja1", device=BUILTIN, mic=MIC).json()["stations"][0]
    assert (row["device"], row["mic"], row["device_detected"], row["mic_detected"]) == (BUILTIN, MIC, True, True)
    assert put("meja1", device=BUILTIN).json()["stations"][0]["mic"] == MIC, "tanpa `mic` pilihan tidak berubah"
    assert put("meja2", device=USB, mic=MIC).status_code == 409, "satu mic tidak untuk dua meja"
    assert put("meja2", device=USB, mic="tidak-ada").status_code == 422
    assert put("meja1_atas", device=None, mic=USB_MIC).status_code == 422, "kamera atas tanpa audio"
    row = put("meja2", device=USB, mic=None).json()["stations"][2]
    assert row["mic"] is None and row["mic_auto"] == "Microphone (OBSBOT Tiny 2 Microphone)"
    assert put("meja2", device=USB, mic="off").json()["stations"][2]["mic"] == "off"
    assert cameras.read_assignments(get_settings()) == {"meja1": BUILTIN, "meja2": USB}
    assert cameras.read_assignments(get_settings(), "MIC") == {"meja1": MIC, "meja2": "off"}


def test_missing_ffmpeg_is_explained(windows, admin_client, monkeypatch):
    monkeypatch.setattr(cameras, "find_ffmpeg", lambda settings: None)
    body = admin_client.get("/api/admin/cameras").json()
    assert body["supported"] is False and "FFmpeg" in body["reason"]


def test_capture_command_and_mic_resolution(windows):
    settings = get_settings()
    devices, mics = cameras.detect(settings)
    assert camera_capture.resolve_mic(settings, "meja1", devices[0], None, devices, mics) == MIC
    assert camera_capture.resolve_mic(settings, "meja1", devices[0], "off", devices, mics) is None
    assert camera_capture.resolve_mic(settings, "meja1_atas", devices[0], None, devices, mics) is None
    command = camera_capture.build_command("ffmpeg", settings, BUILTIN, MIC, "rtsp://x/meja1", requested_mode=True)
    assert command[command.index("-i") + 1] == f"video={BUILTIN}:audio={MIC}"
    assert command[command.index("-video_size") + 1] == "1280x720" and "libopus" in command
    fallback = camera_capture.build_command("ffmpeg", settings, BUILTIN, None, "rtsp://x/meja1", requested_mode=False)
    assert "-video_size" not in fallback and "libopus" not in fallback
    assert fallback[fallback.index("-i") + 1] == f"video={BUILTIN}"


def test_alsa_microphones_use_stable_card_names(tmp_path, monkeypatch):
    (tmp_path / "pcm").write_text(
        "00-00: ALC236 Analog : ALC236 Analog : playback 1 : capture 1\n"
        "00-03: HDMI 0 : : playback 1\n"
        "00-06: DMIC (*) : : capture 1\n"
        "01-00: USB Audio : USB Audio : capture 1\n", encoding="utf-8")
    for card, name in ((0, "sofhdadsp"), (1, "Tiny2")):
        (tmp_path / f"card{card}").mkdir()
        (tmp_path / f"card{card}" / "id").write_text(name + "\n", encoding="utf-8")
    monkeypatch.setenv("ATC_PROC_ASOUND_DIR", str(tmp_path))
    get_settings.cache_clear()
    mics = cameras.detect(get_settings())[1]
    assert [m.id for m in mics] == [
        "plughw:CARD=sofhdadsp,DEV=0", "plughw:CARD=sofhdadsp,DEV=6", "plughw:CARD=Tiny2,DEV=0"]
    assert all(cameras._SAFE_ALSA.fullmatch(m.id) for m in mics)
