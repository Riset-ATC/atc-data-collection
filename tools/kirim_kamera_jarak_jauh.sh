#!/usr/bin/env bash
# KHUSUS UJI: kirim kamera laptop Windows ke NUC sebagai "Kamera jarak jauh 1" (path jauh1).
#
# Video dikompres di laptop (H.264, ±4 Mbps), dialirkan di dalam sesi SSH (lewat Tailscale), lalu
# FFmpeg di NUC meneruskannya ke MediaMTX lokal. Firewall, SELinux, dan port RTSP NUC tidak dibuka.
# Di NUC harus ATC_REMOTE_CAMERA=true; lalu pilih "Kamera jarak jauh 1" di kartu meja (halaman Rekaman).
#
# Pakai (Git Bash, FFmpeg di PATH):
#   bash tools/kirim_kamera_jarak_jauh.sh                      # kamera pertama, tanpa suara
#   bash tools/kirim_kamera_jarak_jauh.sh "VGA WebCam"         # kamera tertentu
#   bash tools/kirim_kamera_jarak_jauh.sh OBSBOT OBSBOT        # + mic; cukup sebagian nama
# Nama kamera/mic: ffmpeg -hide_banner -list_devices true -f dshow -i dummy
# Tujuan lain: NUC=admin@nuc-riset.local bash tools/kirim_kamera_jarak_jauh.sh
# Bitrate lain: BITRATE=2000 bash tools/kirim_kamera_jarak_jauh.sh OBSBOT OBSBOT
# Latensi rendah (uji): LOW_LATENCY=true BITRATE=2000 bash tools/kirim_kamera_jarak_jauh.sh OBSBOT OBSBOT
set -u

NUC="${NUC:-admin@100.94.202.60}"
TARGET="${TARGET:-jauh1}"
BITRATE="${BITRATE:-4000}"  # kbps; turunkan (mis. BITRATE=2000) bila lewat relay Tailscale tersendat
LOW_LATENCY="${LOW_LATENCY:-false}"
RTBUF_SIZE=100M
VBV_BUFFER_K=$((BITRATE * 2))
GOP=30
MPEGTS_OPTIONS=()
RECEIVER_OPTIONS=""
if [[ "${LOW_LATENCY,,}" == "true" || "$LOW_LATENCY" == "1" ]]; then
  # 0.5 s VBV, 0.5 s GOP; retain enough probing to detect H.264 in MPEG-TS.
  RTBUF_SIZE=16M
  VBV_BUFFER_K=$((BITRATE / 2))
  (( VBV_BUFFER_K < 1 )) && VBV_BUFFER_K=1
  GOP=15
  MPEGTS_OPTIONS=(-muxdelay 0 -muxpreload 0 -flush_packets 1)
  RECEIVER_OPTIONS="-fflags nobuffer -probesize 1048576 -analyzeduration 1500000"
fi
CAM="${1:-}"
MIC="${2:-}"

CAM_ARG="$CAM"
MIC_ARG="$MIC"
trap 'echo; echo "Dihentikan."; exit 0' INT TERM

# Cari perangkat yang namanya MEMUAT teks yang diberikan (Windows kadang menambah "2- " setelah colok ulang)
cari() {  # cari <video|audio> <teks>
  local line name
  while IFS= read -r line; do
    [[ "$line" =~ \"(.+)\"\ \($1\) ]] || continue
    name="${BASH_REMATCH[1]}"
    if [[ "${name,,}" == *"${2,,}"* ]]; then printf '%s\n' "$name"; return; fi
  done <<< "$DEVICES"
}

# Kamera USB bisa putus sesaat; pengiriman diulang otomatis sampai Ctrl+C.
PERTAMA=1
while true; do
  DEVICES=$(ffmpeg -hide_banner -list_devices true -f dshow -i dummy 2>&1)
  CAM=$(cari video "$CAM_ARG")
  MIC=""
  [[ -n "$MIC_ARG" ]] && MIC=$(cari audio "$MIC_ARG")
  if [[ -z "$CAM" || ( -n "$MIC_ARG" && -z "$MIC" ) ]]; then
    if [[ -n "$PERTAMA" ]]; then
      echo "Kamera/mic tidak ditemukan. Daftar: ffmpeg -hide_banner -list_devices true -f dshow -i dummy" >&2
      exit 1
    fi
    echo "$(date +%T) Kamera/mic belum terdeteksi, coba lagi 3 dtk..."
    sleep 3
    continue
  fi
  PERTAMA=""

  INPUT="video=${CAM}"
  AUDIO=(-an)
  if [[ -n "$MIC" ]]; then
    INPUT="${INPUT}:audio=${MIC}"
    # Opus, bukan AAC: AAC dari MPEG-TS tidak bisa diteruskan apa adanya ke RTSP (tanpa global header)
    AUDIO=(-c:a libopus -b:a 64k -ac 1 -ar 48000)
  fi

  echo "$(date +%T) Mengirim \"$CAM\"${MIC:+ + \"$MIC\"} ke $NUC ($TARGET). Ctrl+C untuk berhenti."
  ffmpeg -hide_banner -loglevel warning -nostdin \
    -f dshow -rtbufsize "$RTBUF_SIZE" -video_size 1280x720 -framerate 30 -i "$INPUT" \
    -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -bf 0 -g "$GOP" \
    -b:v "${BITRATE}k" -maxrate "${BITRATE}k" -bufsize "${VBV_BUFFER_K}k" \
    "${AUDIO[@]}" "${MPEGTS_OPTIONS[@]}" -f mpegts - \
  | ssh -o BatchMode=yes -o ServerAliveInterval=15 "$NUC" \
    "exec ffmpeg -hide_banner -loglevel warning ${RECEIVER_OPTIONS} -f mpegts -i - -c copy -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/${TARGET}"
  echo "$(date +%T) Pengiriman terputus, menyambung ulang 3 dtk lagi..."
  sleep 3
done
