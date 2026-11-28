#!/usr/bin/env bash
# Uji lapangan (28/11): rekam seperti pengambilan data sungguhan, lalu nilai apakah aman untuk 8 jam.
# Dijalankan di SERVER sebagai admin. Hanya membaca sistem; rekaman tidak diubah.
#
#   uji.sh start              mulai pencatat beban (latar), SEBELUM shift dimulai dari dashboard
#   uji.sh status             cek pencatat masih jalan + baris terakhir
#   uji.sh stop [folder]      hentikan pencatat SETELAH shift dihentikan & selesai (finalized),
#                             lalu analisis rekaman shift itu (bawaan: folder shift terbaru)
#
# Hasil: /var/tmp/atc-uji/<waktu>/ dan arsip /var/tmp/atc-uji/<waktu>.tar.gz untuk dibuat laporannya
# di laptop: python tools/uji_lapangan/report.py <folder hasil>.
set -euo pipefail

BASE=/var/tmp/atc-uji
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REC=/var/lib/atc/recordings
CURRENT="$BASE/CURRENT"

case "${1:-}" in
start)
  mkdir -p "$BASE"
  if [[ -f "$CURRENT" ]] && pgrep -f "uji_lapangan/monitor.py" >/dev/null; then
    echo "Pencatat sudah berjalan: $(cat "$CURRENT")" >&2
    exit 1
  fi
  RUN="$BASE/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$RUN"
  echo "$RUN" > "$CURRENT"
  date -Iseconds > "$RUN/mulai.txt"
  # Mode kamera saat uji (tanpa rahasia: hanya ATC_CAM_*).
  { grep -hE '^ATC_CAM_' /etc/atc/cameras.env 2>/dev/null || true; } > "$RUN/mode_kamera.txt"
  { cat /var/lib/atc/camera-devices.env 2>/dev/null || true; } >> "$RUN/mode_kamera.txt"
  { lsusb -t 2>/dev/null || true; } > "$RUN/lsusb.txt"
  setsid nohup python3 "$HERE/monitor.py" "$RUN/monitor.csv" 5 > "$RUN/monitor.log" 2>&1 < /dev/null &
  sleep 6
  echo "Pencatat berjalan → $RUN"
  tail -1 "$RUN/monitor.csv" | cut -c1-120
  echo "Sekarang mulai shift dari dashboard. Setelah shift dihentikan dan berstatus selesai: uji.sh stop"
  ;;
status)
  RUN="$(cat "$CURRENT" 2>/dev/null)" || { echo "Tidak ada uji berjalan"; exit 1; }
  pgrep -f "uji_lapangan/monitor.py" >/dev/null && echo "Berjalan: $RUN" || echo "Pencatat TIDAK berjalan: $RUN"
  echo "$(($(wc -l < "$RUN/monitor.csv") - 1)) sampel; terakhir:"
  tail -1 "$RUN/monitor.csv" | cut -c1-160
  ;;
stop)
  RUN="$(cat "$CURRENT" 2>/dev/null)" || { echo "Tidak ada uji berjalan" >&2; exit 1; }
  touch "$RUN/STOP"
  sleep 7
  date -Iseconds > "$RUN/selesai.txt"
  SHIFT_DIR="${2:-}"
  if [[ -z "$SHIFT_DIR" ]]; then
    # Folder shift terbaru yang sudah dirapikan (bukan folder ID shift SH-… yang masih merekam).
    SHIFT_DIR=$(find "$REC" -mindepth 1 -maxdepth 1 -type d ! -name 'SH-*' ! -name '_*' -printf '%T@ %p\n' \
      | sort -n | tail -1 | cut -d' ' -f2-)
  fi
  [[ -d "$SHIFT_DIR" ]] || { echo "Folder shift tidak ditemukan: '$SHIFT_DIR'" >&2; exit 1; }
  echo "Menganalisis $SHIFT_DIR (bisa beberapa menit untuk rekaman 1 jam)…"
  echo "$SHIFT_DIR" > "$RUN/shift_dir.txt"
  cp "$SHIFT_DIR/manifest.json" "$RUN/" 2>/dev/null || echo "(manifest.json tidak ada)"
  python3 "$HERE/collect.py" "$SHIFT_DIR" "$RUN"
  # Log kamera & kernel selama uji (masalah USB, kamera tercabut, mic gagal dibuka).
  SINCE="$(cat "$RUN/mulai.txt")"
  sudo -n journalctl -u atc-mediamtx --since "$SINCE" --no-pager -o short-iso \
    | grep -vE 'Invalid data found when processing input|dec:mjpeg' > "$RUN/log_mediamtx.txt" || true
  sudo -n journalctl -k --since "$SINCE" --no-pager -o short-iso > "$RUN/log_kernel.txt" || true
  rm -f "$CURRENT"
  tar -czf "$RUN.tar.gz" -C "$BASE" "$(basename "$RUN")"
  echo "Selesai. Arsip hasil: $RUN.tar.gz"
  ;;
*)
  sed -n '2,12p' "$0"
  exit 2
  ;;
esac
