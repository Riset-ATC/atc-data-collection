#!/usr/bin/env bash
# Update aplikasi di server dari repo (C9). Jalankan sebagai admin (bukan root):
#   /opt/atc-data-collection/deploy/update.sh            # tarik branch deploy terbaru lalu pasang
#   /opt/atc-data-collection/deploy/update.sh --no-pull  # pasang ulang commit yang sedang ada
#
# PENGAMAN: menolak jalan bila ada shift yang sedang merekam/menghentikan, karena update
# me-restart layanan (rekaman & jadwal kuesioner akan terganggu). Tidak ada opsi untuk melewatinya:
# hentikan shift dulu dari dashboard.
#
# Seluruh isi ada di dalam main(): bash membaca fungsi utuh sebelum menjalankannya, jadi skrip ini
# aman walau `git checkout` di bawah mengganti file ini di tengah jalan. Bila update.sh ikut berubah,
# versi barunya dijalankan ulang (--no-pull) agar satu kali update selalu memakai logika terbaru.
set -euo pipefail

main() {
APP=/opt/atc-data-collection
BRANCH="${ATC_DEPLOY_BRANCH:-video-collection}"
PULL=1
[[ "${1:-}" == "--no-pull" ]] && PULL=0

cd "$APP"
step() { printf '\n== %s\n' "$*"; }

# Jalankan perintah sebagai user layanan dengan environment produksi.
as_atc() { sudo -u atc bash -c "set -a; . /etc/atc/atc.env; set +a; cd $APP/server; $*"; }

step "Pengaman: cek shift yang sedang merekam"
if [[ -x server/.venv/bin/python ]] && sudo test -f /etc/atc/atc.env; then
  if ! as_atc ".venv/bin/python -m app.cli recording-status"; then
    echo "DIBATALKAN: ada shift yang sedang merekam. Hentikan shift dari dashboard, lalu ulangi." >&2
    exit 3
  fi
else
  echo "(venv belum ada: instalasi pertama, tidak ada shift)"
fi

if (( PULL )); then
  step "Ambil kode terbaru: origin/$BRANCH"
  before=$(git rev-parse --short HEAD)
  git fetch --quiet origin "$BRANCH"
  git checkout --quiet --detach "origin/$BRANCH"
  echo "$before -> $(git rev-parse --short HEAD)  $(git log -1 --format=%s)"
  if ! git diff --quiet "$before" HEAD -- deploy/update.sh; then
    echo "update.sh ikut berubah: menjalankan versi baru"
    exec "$APP/deploy/update.sh" --no-pull
  fi
fi

step "Dependency Python (server/.venv)"
[[ -x server/.venv/bin/python ]] || python3 -m venv server/.venv
server/.venv/bin/pip install --quiet --disable-pip-version-check -r server/requirements.txt

step "MediaMTX (versi dipin, SHA-256 diverifikasi)"
python3 tools/fetch_mediamtx.py

step "Build dashboard admin (web/dist)"
(cd web && npm ci --no-audit --no-fund --loglevel=error && npm run build --silent)

step "Hentikan layanan, cadangkan & migrasi database"
sudo systemctl stop atc-mediamtx.service atc-api.service 2>/dev/null || true
# Cadangan konsisten (sqlite3 .backup) SEBELUM migrasi, agar bisa kembali bila migrasi bermasalah.
# Tidak dihapus otomatis (data riset); ukurannya kecil. Pulihkan dengan menyalin balik saat layanan mati.
DB=/var/lib/atc/data/atc.sqlite3
if sudo test -f "$DB"; then
  backup="/var/lib/atc/backups/atc-$(date +%Y%m%d-%H%M%S)-$(git rev-parse --short HEAD).sqlite3"
  sudo -u atc mkdir -p /var/lib/atc/backups
  sudo -u atc sqlite3 "$DB" ".backup '$backup'"
  echo "Cadangan: $backup"
fi
as_atc ".venv/bin/alembic upgrade head"

step "Pasang konfigurasi layanan"
sudo install -m 644 deploy/systemd/atc-api.service deploy/systemd/atc-mediamtx.service /etc/systemd/system/
# Caddyfile utama (menggantikan bawaan Fedora; aslinya dicadangkan sekali).
sudo test -e /etc/caddy/Caddyfile.fedora-orig || sudo cp -p /etc/caddy/Caddyfile /etc/caddy/Caddyfile.fedora-orig
sudo install -m 644 deploy/Caddyfile /etc/caddy/Caddyfile
# Sisa konfigurasi lama (daftar IP per situs, sebelum 21/11): tidak dipakai lagi.
sudo rm -f /etc/caddy/Caddyfile.d/atc.caddyfile /etc/systemd/system/caddy.service.d/atc.conf /etc/atc/caddy.env
sudo rmdir --ignore-fail-on-non-empty /etc/systemd/system/caddy.service.d 2>/dev/null || true
sudo systemctl daemon-reload

step "Nyalakan layanan"
sudo systemctl enable --now atc-api.service
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 1
done
health=$(curl -fsS http://127.0.0.1:8000/api/health) || { echo "API tidak merespons. Lihat: journalctl -u atc-api -n 50" >&2; exit 1; }
echo "$health"
sudo systemctl enable --now atc-mediamtx.service
# restart (bukan reload): menerapkan Caddyfile baru sepenuhnya, termasuk opsi global.
sudo systemctl restart caddy.service

step "Selesai"
systemctl --no-pager --lines=0 status atc-api.service atc-mediamtx.service caddy.service | grep -E "●|Active:"
}

main "$@"
exit $?
