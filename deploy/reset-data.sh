#!/usr/bin/env bash
# Kosongkan SEMUA data uji coba di server, sebelum pengambilan data sungguhan (23/11).
# Jalankan sebagai admin (bukan root):
#   /opt/atc-data-collection/deploy/reset-data.sh
#
# Yang DIHAPUS:
#   - database: semua shift, subjek, event, segmen rekaman, kuesioner KSS/SP-7, PVT, tautan tablet/QR;
#   - semua file video di folder rekaman (ATC_RECORDINGS_DIR, bawaan /var/lib/atc/recordings).
# Yang DIPERTAHANKAN:
#   - akun login admin, daftar meja, pilihan kamera (/var/lib/atc/camera-devices.env), konfigurasi /etc/atc;
#   - cadangan database lama di /var/lib/atc/backups (ditambah satu cadangan "pra-reset" dari skrip ini).
#
# PENGAMAN: menolak jalan bila ada shift yang merekam; menampilkan isi yang akan dihapus; meminta
# konfirmasi dengan mengetik HAPUS. Video yang sudah dihapus TIDAK bisa dikembalikan.
set -euo pipefail

main() {
# Uji 25/11: `sudo -u atc find` gagal "restore initial working directory" bila dijalankan dari
# /home/admin (user atc tidak boleh masuk ke sana), lalu skrip berhenti sebelum layanan dinyalakan.
cd /
APP=/opt/atc-data-collection
ENV_FILE=/etc/atc/atc.env
step() { printf '\n== %s\n' "$*"; }
as_atc() { sudo -u atc bash -c "set -a; . $ENV_FILE; set +a; cd $APP/server; $*"; }

[[ "$(id -un)" != root ]] || { echo "Jalankan sebagai admin (bukan root); sudo dipakai bila perlu." >&2; exit 1; }
REC=$(sudo bash -c "set -a; . $ENV_FILE; set +a; echo \"\${ATC_RECORDINGS_DIR:-\${ATC_DATA_DIR:-/var/lib/atc}/recordings}\"")
DB=$(sudo bash -c "set -a; . $ENV_FILE; set +a; echo \"\${ATC_DB_PATH:-\${ATC_DATA_DIR:-/var/lib/atc}/data/atc.sqlite3}\"")
# Jangan pernah menghapus isi folder yang tidak jelas (kosong, /, atau di luar /var/lib/atc).
case "$REC" in
  /var/lib/atc/?*) ;;
  *) echo "Folder rekaman tidak wajar: '$REC'. Dibatalkan." >&2; exit 1 ;;
esac

step "Pengaman: cek shift yang sedang merekam"
if ! as_atc ".venv/bin/python -m app.cli recording-status"; then
  echo "DIBATALKAN: ada shift yang sedang merekam. Hentikan shift dari dashboard, lalu ulangi." >&2
  exit 3
fi

step "Yang akan dihapus"
echo "Database ($DB):"
as_atc ".venv/bin/python -m app.cli reset-data"
echo
echo "Folder rekaman ($REC):"
sudo du -sh "$REC" 2>/dev/null || true
sudo find "$REC" -mindepth 1 -maxdepth 1 -printf '  %f\n' 2>/dev/null | sort || true
echo "  ($(sudo find "$REC" -type f 2>/dev/null | wc -l) file)"

echo
read -r -p "Ketik HAPUS (huruf besar) untuk mengosongkan semuanya, atau Enter untuk batal: " answer </dev/tty
[[ "$answer" == "HAPUS" ]] || { echo "Dibatalkan. Tidak ada yang dihapus."; exit 1; }

step "Hentikan layanan (agar tidak ada yang menulis selama dihapus)"
sudo systemctl stop atc-mediamtx.service atc-api.service

step "Cadangan database terakhir (pra-reset)"
backup="/var/lib/atc/backups/atc-$(date +%Y%m%d-%H%M%S)-pra-reset.sqlite3"
sudo -u atc mkdir -p /var/lib/atc/backups
sudo -u atc sqlite3 "$DB" ".backup '$backup'"
echo "Cadangan: $backup"

step "Kosongkan database"
as_atc ".venv/bin/python -m app.cli reset-data --yes"

step "Hapus semua file rekaman"
sudo -u atc find "$REC" -mindepth 1 -delete
echo "Sisa isi $REC: $(sudo find "$REC" -mindepth 1 | wc -l) item"

step "Nyalakan layanan"
sudo systemctl start atc-api.service
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS http://127.0.0.1:8000/api/health || { echo "API tidak merespons. Lihat: journalctl -u atc-api -n 50" >&2; exit 1; }
echo
sudo systemctl start atc-mediamtx.service

step "Selesai"
echo "Data uji coba sudah kosong. Login admin tetap sama; buat subjek & shift baru dari dashboard."
echo "Tautan/QR tablet lama tidak berlaku lagi: tampilkan QR baru dari halaman Tablet & PVT."
}

main "$@"
exit $?
