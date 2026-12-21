#!/usr/bin/env bash

set -euo pipefail

MEJA="${1:?path kamera (meja1/meja1_atas/...) wajib}"
RTSP_PORT="${2:-8554}"
CONF="${ATC_CAMERAS_ENV:-/etc/atc/cameras.env}"

if [[ -r "$CONF" ]]; then
  # shellcheck disable=SC1090
  source "$CONF"
fi
# Pilihan kamera dari dashboard mengalahkan /etc/atc/cameras.env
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
# Pilihan mic dari dashboard: kosong = otomatis (mic milik kamera), off = tanpa audio, atau plughw:CARD=..
mic_var="ATC_MIC_${MEJA^^}"
MIC="${!mic_var:-}"
BITRATE="${ATC_CAM_BITRATE:-4000k}"
AUDIO_MODE="${ATC_CAM_AUDIO:-auto}"
AUDIO_BITRATE="${ATC_CAM_AUDIO_BITRATE:-64k}"
if [[ "$MEJA" == *_atas ]]; then
  AUDIO_MODE=off  # kamera atas hanya merekam gambar tangan/keyboard
fi

if [[ -z "$DEVICE" ]]; then
  echo "atc-camera: kamera $MEJA belum dipilih (dashboard: Rekaman → pilihan kamera di kartu meja)" >&2
  sleep 10   # hindari restart beruntun; MediaMTX akan mencoba lagi
  exit 1
fi
# Khusus uji (ATC_REMOTE_CAMERA): "remote:jauh1" = video yang dikirim laptop ke path jauh1 lewat SSH.
# Video disalin tanpa encode ulang; audio (bila ada) diubah ke Opus agar bisa diputar live view.
if [[ "$DEVICE" == remote:* ]]; then
  SRC="rtsp://127.0.0.1:${RTSP_PORT}/${DEVICE#remote:}"
  AUDIO=(-map "0:a:0?" -c:a libopus -b:a "$AUDIO_BITRATE" -ac 1 -ar 48000)
  [[ "$AUDIO_MODE" == "off" || "$MIC" == "off" ]] && AUDIO=(-an)
  # exec: MediaMTX menghentikan FFmpeg ini langsung saat pilihan berubah. Bila laptop belum mengirim,
  # FFmpeg berhenti dan MediaMTX mencobanya lagi setelah jeda.
  exec ffmpeg -hide_banner -loglevel warning -nostdin \
    -fflags nobuffer -flags low_delay -max_delay 100000 \
    -rtsp_transport tcp -i "$SRC" \
    -map 0:v:0 -c:v copy "${AUDIO[@]}" \
    -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:${RTSP_PORT}/${MEJA}"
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

[[ "$MIC" == "off" ]] && AUDIO_MODE=off

# Cara meminta mic mono: -channels (FFmpeg lama) sudah diganti -ch_layout di FFmpeg 9.
MONO=(-channels 1)
alsa_help=$(ffmpeg -hide_banner -h demuxer=alsa 2>/dev/null || true)
if [[ "$alsa_help" == *-ch_layout* && "$alsa_help" != *-channels* ]]; then
  MONO=(-ch_layout mono)
fi

# FFmpeg lama bisa masih memegang mic sesaat setelah restart, jadi dicoba beberapa kali
mic_opens() {
  local attempt
  for attempt in 1 2 3 4 5; do
    if timeout 5 ffmpeg -hide_banner -loglevel error -nostdin -f alsa "${MONO[@]}" -sample_rate 48000 \
        -i "$1" -t 0.2 -f null - 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  return 1
}

# FFmpeg 9 menolak -thread_queue_size sebagai opsi input (kamera gagal dibuka), FFmpeg lama memakainya
# agar paket tidak tertahan di antrean. Dicoba langsung, tidak ditebak dari nomor versi.
VIDEO_QUEUE=()
AUDIO_QUEUE=()
if ffmpeg -hide_banner -loglevel error -nostdin -f lavfi -thread_queue_size 8 -i nullsrc=s=16x16 \
    -frames:v 1 -f null - >/dev/null 2>&1; then
  VIDEO_QUEUE=(-thread_queue_size 512)
  AUDIO_QUEUE=(-thread_queue_size 1024)
fi

AUDIO_IN=()
AUDIO_OUT=()
if [[ "$AUDIO_MODE" != "off" ]]; then
  alsa="$MIC"
  if [[ -z "$alsa" ]]; then
    card=$(camera_mic_card)
    [[ -n "$card" ]] && alsa="plughw:$card"
  fi
  if [[ -n "$alsa" ]] && command -v python3 >/dev/null; then
    # Mic OBSBOT Tiny sunyi (sampel nol) setelah dicolok sampai volumenya ditulis ulang (21/12).
    python3 "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/mic-volume.py" "$alsa" || true
  fi
  if [[ -z "$alsa" ]]; then
    echo "atc-camera: $MEJA tanpa mic (kamera tidak punya perangkat audio; pilih mic di dashboard bila perlu): rekam video saja" >&2
  elif ! mic_opens "$alsa"; then
    echo "atc-camera: mic $MEJA ($alsa) tidak bisa dibuka (user atc di grup audio?): rekam video saja" >&2
  else
    AUDIO_IN=(-f alsa "${AUDIO_QUEUE[@]}" "${MONO[@]}" -sample_rate 48000 -i "$alsa")
    AUDIO_OUT=(-map 0:v -map 1:a -c:a libopus -b:a "$AUDIO_BITRATE" -ac 1 -ar 48000 -af aresample=async=1000)
  fi
fi

# -tune zerolatency/ultrafast => tanpa B-frame (wajib untuk WebRTC); -g 30 => keyframe ±1 dtk.
# -ts mono2abs: timestamp frame dari kamera diubah ke jam yang sama dengan ALSA, agar gambar & suara sinkron.
exec ffmpeg -hide_banner -loglevel warning -nostdin \
  -f v4l2 "${VIDEO_QUEUE[@]}" -ts mono2abs -input_format "$INPUT_FORMAT" -video_size "$CAPTURE_SIZE" \
  -framerate "$FRAMERATE" -i "$DEVICE" \
  "${AUDIO_IN[@]}" \
  "${VF[@]}" \
  -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -g 30 -b:v "$BITRATE" \
  "${AUDIO_OUT[@]}" \
  -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:${RTSP_PORT}/${MEJA}"
