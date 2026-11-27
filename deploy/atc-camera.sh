#!/usr/bin/env bash
# Kamera USB satu meja -> H.264 -> RTSP lokal MediaMTX (arsitektur §6).
# Dipanggil MediaMTX (runOnInit) dengan: atc-camera.sh <path meja> <port RTSP>
# MediaMTX menyalakannya ulang bila berhenti (runOnInitRestart), mis. kamera dicabut.
#
# Perangkat per meja dipilih di dashboard (disimpan di /var/lib/atc/camera-devices.env), atau
# diisi manual di /etc/atc/cameras.env. Pengaturan lain di /etc/atc/cameras.env (contoh: deploy/cameras.env.example):
#   ATC_CAM_<MEJA>          perangkat stabil, mis. /dev/v4l/by-path/...-video-index0
#   ATC_CAM_INPUT_FORMAT    format dari kamera (default mjpeg)
#   ATC_CAM_CAPTURE_SIZE    mode yang diminta dari kamera (default 1280x720; keputusan 28/11)
#   ATC_CAM_OUTPUT_SIZE     ukuran akhir; bila beda dari capture, di-scale (default = capture)
#   ATC_CAM_FRAMERATE       default 30
#   ATC_CAM_BITRATE         default 4000k (720p30; benchmark 27/11: 2 kamera 30 fps penuh, CPU ±7% server)
# Nilai final ditentukan setelah verifikasi kamera di server (arsitektur §6, "Verifikasi wajib").
set -euo pipefail

MEJA="${1:?path meja (meja1/meja2) wajib}"
RTSP_PORT="${2:-8554}"
CONF="${ATC_CAMERAS_ENV:-/etc/atc/cameras.env}"

if [[ -r "$CONF" ]]; then
  # shellcheck disable=SC1090
  source "$CONF"
fi
# Pilihan kamera dari dashboard (Sistem → Kamera per meja) mengalahkan /etc/atc/cameras.env.
CHOICE="${ATC_CAMERA_DEVICES_FILE:-/var/lib/atc/camera-devices.env}"
if [[ -r "$CHOICE" ]]; then
  # shellcheck disable=SC1090
  source "$CHOICE"
fi

var="ATC_CAM_${MEJA^^}"
DEVICE="${!var:-}"
INPUT_FORMAT="${ATC_CAM_INPUT_FORMAT:-mjpeg}"
CAPTURE_SIZE="${ATC_CAM_CAPTURE_SIZE:-1280x720}"
OUTPUT_SIZE="${ATC_CAM_OUTPUT_SIZE:-$CAPTURE_SIZE}"
FRAMERATE="${ATC_CAM_FRAMERATE:-30}"
BITRATE="${ATC_CAM_BITRATE:-4000k}"

if [[ -z "$DEVICE" ]]; then
  echo "atc-camera: kamera $MEJA belum dipilih (dashboard: Sistem → Kamera per meja)" >&2
  sleep 10   # hindari restart beruntun; MediaMTX akan mencoba lagi
  exit 1
fi
if [[ ! -e "$DEVICE" ]]; then
  echo "atc-camera: perangkat $DEVICE ($MEJA) tidak ada — kamera tercabut?" >&2
  sleep 5
  exit 1
fi

VF=()
if [[ "$OUTPUT_SIZE" != "$CAPTURE_SIZE" ]]; then
  VF=(-vf "scale=${OUTPUT_SIZE/x/:}")
fi

# -tune zerolatency/ultrafast => tanpa B-frame (wajib untuk WebRTC); -g 30 => keyframe ±1 dtk.
exec ffmpeg -hide_banner -loglevel warning -nostdin \
  -f v4l2 -input_format "$INPUT_FORMAT" -video_size "$CAPTURE_SIZE" -framerate "$FRAMERATE" \
  -i "$DEVICE" \
  "${VF[@]}" \
  -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -g 30 -b:v "$BITRATE" \
  -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:${RTSP_PORT}/${MEJA}"
