"""FFmpeg satu kamera di Windows (padanan `deploy/atc-camera.sh`), dijalankan MediaMTX:

    server/.venv/Scripts/python.exe server/app/camera_capture.py <path> <port RTSP>

Membaca pilihan kamera/mikrofon dari dashboard. Bila pilihan berubah, FFmpeg dihentikan dan
MediaMTX menjalankan skrip ini lagi (`runOnInitRestart`).
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):  # dijalankan sebagai skrip oleh MediaMTX dari akar repo
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import CAMERA_FACE, Settings, get_settings  # noqa: E402
from app.services import cameras  # noqa: E402

# FFmpeg yang berhenti secepat ini dianggap gagal membuka mode kamera
QUICK_EXIT_S = 8.0


def build_command(
    ffmpeg: str, settings: Settings, device: str, mic: str | None, url: str, *, requested_mode: bool
) -> list[str]:
    """`requested_mode` = minta format/ukuran/FPS dari konfigurasi; False = mode bawaan kamera."""
    # Tanpa -thread_queue_size: FFmpeg 9 menolaknya sebagai opsi input. Penyangga input = -rtbufsize.
    command = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin",
               "-f", "dshow", "-rtbufsize", "100M"]
    if requested_mode:
        command += ["-vcodec", settings.cam_input_format, "-video_size", settings.cam_capture_size,
                    "-framerate", str(settings.cam_framerate)]
    source = f"video={device}" + (f":audio={mic}" if mic else "")
    command += ["-i", source, "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                "-pix_fmt", "yuv420p", "-g", "30", "-b:v", settings.cam_bitrate_raw]
    if mic:
        command += ["-c:a", "libopus", "-b:a", settings.cam_audio_bitrate, "-ac", "1", "-ar", "48000",
                    "-af", "aresample=async=1000"]
    return command + ["-f", "rtsp", "-rtsp_transport", "tcp", url]


def choice(settings: Settings, path: str) -> tuple[str | None, str | None]:
    return (cameras.read_assignments(settings).get(path), cameras.read_assignments(settings, "MIC").get(path))


def resolve_mic(settings: Settings, path: str, camera: cameras.CameraDevice, mic_choice: str | None,
                devices: list[cameras.CameraDevice], mics: list[cameras.MicDevice]) -> str | None:
    """Id mic yang direkam, atau None. Kamera atas selalu tanpa audio."""
    info = settings.path_info(path)
    if info is None or info[1] != CAMERA_FACE or "off" in (settings.cam_audio, mic_choice):
        return None
    if mic_choice:
        found = next((m for m in mics if m.id == mic_choice), None)
    else:
        found = cameras.auto_mic(camera, devices, mics)
    if found is None:
        print(f"atc-camera: {path} tanpa mic (tidak ada yang cocok; pilih di dashboard): rekam video saja",
              file=sys.stderr, flush=True)
    return found.id if found else None


def run_ffmpeg(command: list[str], changed) -> tuple[bool, float]:  # noqa: ANN001
    """(pilihan berubah, lama berjalan)."""
    started = time.monotonic()
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    try:
        while process.poll() is None:
            if changed():
                return True, time.monotonic() - started
            time.sleep(1)
        return False, time.monotonic() - started
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def main(argv: list[str]) -> int:
    path, port = argv[0], argv[1] if len(argv) > 1 else "8554"
    settings = get_settings()
    selected = choice(settings, path)
    device_id, mic_choice = selected
    ffmpeg = cameras.find_ffmpeg(settings)
    if ffmpeg is None or not device_id:
        reason = "FFmpeg tidak ditemukan" if ffmpeg is None else "kamera belum dipilih di dashboard"
        print(f"atc-camera: {path}: {reason}", file=sys.stderr, flush=True)
        time.sleep(10)  # MediaMTX akan mencoba lagi
        return 1
    devices, mics = cameras.detect(settings)
    camera = next((d for d in devices if d.path == device_id), None)
    if camera is None:
        print(f"atc-camera: kamera {path} tidak terdeteksi (tercabut?)", file=sys.stderr, flush=True)
        time.sleep(5)
        return 1
    mic = resolve_mic(settings, path, camera, mic_choice, devices, mics)
    url = f"rtsp://127.0.0.1:{port}/{path}"
    for requested_mode in (True, False):
        command = build_command(ffmpeg, settings, device_id, mic, url, requested_mode=requested_mode)
        changed, ran = run_ffmpeg(command, lambda: choice(settings, path) != selected)
        if changed:
            return 0
        if ran >= QUICK_EXIT_S:
            return 1
        print(f"atc-camera: {path} gagal dibuka; mencoba mode bawaan kamera", file=sys.stderr, flush=True)
    time.sleep(5)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
