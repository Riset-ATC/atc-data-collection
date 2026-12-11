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
#   bash tools/kirim_kamera_jarak_jauh.sh "VGA WebCam" "Microphone Array (Realtek(R) Audio)"   # + mic
# Nama kamera/mic: ffmpeg -hide_banner -list_devices true -f dshow -i dummy
# Tujuan lain: NUC=admin@nuc-riset.local bash tools/kirim_kamera_jarak_jauh.sh
set -u

NUC="${NUC:-admin@100.94.202.60}"
TARGET="${TARGET:-jauh1}"
CAM="${1:-}"
MIC="${2:-}"

if [[ -z "$CAM" ]]; then
  CAM=$(ffmpeg -hide_banner -list_devices true -f dshow -i dummy 2>&1 | grep -m1 '(video)' | sed -E 's/.*"(.+)" \(video\).*/\1/')
  [[ -n "$CAM" ]] || { echo "Tidak ada kamera DirectShow." >&2; exit 1; }
fi

INPUT="video=${CAM}"
AUDIO=(-an)
if [[ -n "$MIC" ]]; then
  INPUT="${INPUT}:audio=${MIC}"
  AUDIO=(-c:a aac -b:a 96k -ac 1 -ar 48000)
fi

echo "Mengirim \"$CAM\"${MIC:+ + \"$MIC\"} ke $NUC ($TARGET). Ctrl+C untuk berhenti."
ffmpeg -hide_banner -loglevel warning -nostdin \
  -f dshow -rtbufsize 100M -video_size 1280x720 -framerate 30 -i "$INPUT" \
  -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -g 30 -b:v 4000k -maxrate 4000k -bufsize 8000k \
  "${AUDIO[@]}" -f mpegts - \
| ssh -o BatchMode=yes -o ServerAliveInterval=15 "$NUC" \
  "exec ffmpeg -hide_banner -loglevel warning -f mpegts -i - -c copy -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/${TARGET}"
