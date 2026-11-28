#!/usr/bin/env bash
# Kamera USB satu meja -> H.264 -> RTSP lokal MediaMTX (arsitektur §6).
# Dipanggil MediaMTX (runOnInit) dengan: atc-camera.sh <path kamera> <port RTSP>
# Path kamera (28/11): `meja1` = kamera wajah (dengan mic), `meja1_atas` = kamera atas
# (mouse/keyboard, selalu TANPA audio).
# MediaMTX menyalakannya ulang bila berhenti (runOnInitRestart), mis. kamera dicabut.
#
# Perangkat per meja dipilih di dashboard (disimpan di /var/lib/atc/camera-devices.env), atau
# diisi manual di /etc/atc/cameras.env. Pengaturan lain di /etc/atc/cameras.env (contoh: deploy/cameras.env.example):
#   ATC_CAM_<PATH>          perangkat stabil, mis. ATC_CAM_MEJA1 / ATC_CAM_MEJA1_ATAS=/dev/v4l/by-path/...-video-index0
#   ATC_CAM_INPUT_FORMAT    format dari kamera (default mjpeg)
#   ATC_CAM_CAPTURE_SIZE    mode yang diminta dari kamera (default 1280x720; keputusan 28/11)
#   ATC_CAM_OUTPUT_SIZE     ukuran akhir; bila beda dari capture, di-scale (default = capture)
#   ATC_CAM_FRAMERATE       default 30
#   ATC_CAM_BITRATE         default 4000k (720p30; benchmark 27/11: 2 kamera 30 fps penuh, CPU ±7% server)
#   ATC_CAM_AUDIO           auto (default) = mic bawaan kamera ikut terekam bila ada; off = video saja
#   ATC_CAM_AUDIO_BITRATE   default 64k (Opus mono 48 kHz)
#
# Audio (28/11): mic dicari dari perangkat USB yang SAMA dengan kamera terpilih (sysfs), jadi
# pilihan kamera di dashboard otomatis membawa mic-nya dan nomor card ALSA boleh berubah
# setelah reboot. Opus dipilih karena WebRTC (live view) hanya menerima Opus; MediaMTX merekam
# semua track ke fMP4 yang sama. Bila mic tidak ada/tidak bisa dibuka (mis. user atc belum di
# grup audio), kamera tetap merekam VIDEO SAJA: audio tidak boleh menggagalkan video.
# Nilai final ditentukan setelah verifikasi kamera di server (arsitektur §6, "Verifikasi wajib").
set -euo pipefail

MEJA="${1:?path kamera (meja1/meja1_atas/...) wajib}"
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
AUDIO_MODE="${ATC_CAM_AUDIO:-auto}"
AUDIO_BITRATE="${ATC_CAM_AUDIO_BITRATE:-64k}"
if [[ "$MEJA" == *_atas ]]; then
  AUDIO_MODE=off  # kamera atas hanya merekam gambar tangan/keyboard
fi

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

# Card ALSA milik perangkat USB yang sama dengan node video ini (kosong bila tidak ada mic).
camera_mic_card() {
  local node usbdev card
  node=$(basename "$(readlink -f "$DEVICE")")
  usbdev=$(readlink -f "/sys/class/video4linux/$node/device/..") || return 0
  for card in "$usbdev"/*/sound/card[0-9]*; do
    if [[ -e "$card" ]]; then
      echo "${card##*/card}"
      return 0
    fi
  done
}

# Saat kamera di-restart, FFmpeg lama bisa masih memegang mic beberapa saat (uji 28/11: mic
# gagal dibuka -> satu meja terekam tanpa suara). Jadi dicoba beberapa kali sebelum menyerah.
mic_opens() {
  local attempt
  for attempt in 1 2 3 4 5; do
    if timeout 5 ffmpeg -hide_banner -loglevel error -nostdin -f alsa -channels 1 -sample_rate 48000 \
        -i "plughw:$1" -t 0.2 -f null - 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  return 1
}

AUDIO_IN=()
AUDIO_OUT=()
if [[ "$AUDIO_MODE" != "off" ]]; then
  card=$(camera_mic_card)
  if [[ -z "$card" ]]; then
    echo "atc-camera: $MEJA tanpa mic (kamera tidak punya perangkat audio): rekam video saja" >&2
  elif ! mic_opens "$card"; then
    echo "atc-camera: mic $MEJA (plughw:$card) tidak bisa dibuka (user atc di grup audio?): rekam video saja" >&2
  else
    AUDIO_IN=(-f alsa -thread_queue_size 1024 -channels 1 -sample_rate 48000 -i "plughw:$card")
    AUDIO_OUT=(-map 0:v -map 1:a -c:a libopus -b:a "$AUDIO_BITRATE" -ac 1 -ar 48000 -af aresample=async=1000)
  fi
fi

# -tune zerolatency/ultrafast => tanpa B-frame (wajib untuk WebRTC); -g 30 => keyframe ±1 dtk.
# -ts mono2abs: timestamp frame dari kamera diubah ke jam yang sama dengan ALSA, agar gambar & suara sinkron.
exec ffmpeg -hide_banner -loglevel warning -nostdin \
  -f v4l2 -thread_queue_size 512 -ts mono2abs -input_format "$INPUT_FORMAT" -video_size "$CAPTURE_SIZE" \
  -framerate "$FRAMERATE" -i "$DEVICE" \
  "${AUDIO_IN[@]}" \
  "${VF[@]}" \
  -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -g 30 -b:v "$BITRATE" \
  "${AUDIO_OUT[@]}" \
  -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:${RTSP_PORT}/${MEJA}"
