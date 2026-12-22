#!/usr/bin/env bash
set -euo pipefail

main() {
APP=/opt/atc-data-collection
BRANCH="${ATC_DEPLOY_BRANCH:-main}"
PULL=1
[[ "${1:-}" == "--no-pull" ]] && PULL=0

cd "$APP"
step() { printf '\n== %s\n' "$*"; }

# Jalankan perintah sebagai user layanan dengan environment produksi.
as_atc() { sudo -u atc bash -c "set -a; . /etc/atc/atc.env; set +a; cd $APP/server; $*"; }

# Pelabelan mata (opsional). Dirangkai dengan && agar satu langkah gagal menghentikan sisanya
# tanpa menggagalkan update layanan utama. Pustaka sistem dipasang menurut nama soname.
install_labeling() {
  sudo dnf install -y --quiet \
      'libEGL.so.1()(64bit)' 'libGLESv2.so.2()(64bit)' 'libGL.so.1()(64bit)' 'libportaudio.so.2()(64bit)' \
      'libglib-2.0.so.0()(64bit)' 'libgthread-2.0.so.0()(64bit)' 'libSM.so.6()(64bit)' 'libICE.so.6()(64bit)' \
      'libX11.so.6()(64bit)' 'libXext.so.6()(64bit)' 'libxcb.so.1()(64bit)' \
    && { [[ -x server/.venv-labeling/bin/python ]] || python3 -m venv server/.venv-labeling; } \
    && server/.venv-labeling/bin/pip install --quiet --disable-pip-version-check -r server/requirements-labeling.txt \
    && python3 tools/fetch_face_landmarker.py \
    && server/.venv-labeling/bin/python -c "import mediapipe, av" \
    && sudo install -m 644 deploy/systemd/atc-labeler.service /etc/systemd/system/ \
    && sudo systemctl daemon-reload \
    && sudo systemctl enable atc-labeler.service \
    && sudo systemctl restart atc-labeler.service
}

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
sudo systemctl stop atc-labeler.service 2>/dev/null || true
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
# Hapus sisa konfigurasi Caddy lama (daftar IP per situs)
sudo rm -f /etc/caddy/Caddyfile.d/atc.caddyfile /etc/systemd/system/caddy.service.d/atc.conf /etc/atc/caddy.env
sudo rmdir --ignore-fail-on-non-empty /etc/systemd/system/caddy.service.d 2>/dev/null || true
# Sesi desktop (PipeWire/WirePlumber) tidak boleh memegang mic kamera OBSBOT (21/12); berlaku setelah reboot.
sudo install -d -m 755 /etc/wireplumber/wireplumber.conf.d
sudo install -m 644 deploy/wireplumber/50-atc-camera-mics.conf /etc/wireplumber/wireplumber.conf.d/
# Log kondisi server (22/12) menggantikan pencatat diagnosis manual atc-power-watch (21/12);
# log lamanya (/var/log/atc-power-watch.log) dibiarkan sebagai arsip.
sudo install -m 644 deploy/systemd/atc-condition-log.service /etc/systemd/system/
if sudo test -e /etc/systemd/system/atc-power-watch.service; then
  sudo systemctl disable --now atc-power-watch.service 2>/dev/null || true
  sudo rm -f /etc/systemd/system/atc-power-watch.service /usr/local/sbin/atc-power-watch
fi
sudo systemctl daemon-reload

# Unggah ke Google Drive (22/12): hanya bila ATC_DRIVE_FOLDER_ID diisi. Token Google disimpan rclone di
# /var/lib/atc/rclone/rclone.conf (milik atc, karena rclone memperbarui tokennya sendiri).
if sudo grep -Eq '^ATC_DRIVE_FOLDER_ID=.+' /etc/atc/atc.env; then
  command -v rclone >/dev/null || sudo dnf install -y rclone
  sudo install -d -m 700 -o atc -g atc /var/lib/atc/rclone
fi

step "Nyalakan layanan"
sudo systemctl enable --now atc-api.service
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 1
done
health=$(curl -fsS http://127.0.0.1:8000/api/health) || { echo "API tidak merespons. Lihat: journalctl -u atc-api -n 50" >&2; exit 1; }
echo "$health"
sudo systemctl enable --now atc-mediamtx.service
sudo systemctl enable atc-condition-log.service && sudo systemctl restart atc-condition-log.service
# restart (bukan reload): menerapkan Caddyfile baru sepenuhnya, termasuk opsi global.
sudo systemctl restart caddy.service

if sudo grep -Eq '^ATC_LABELING_ENABLED=true' /etc/atc/atc.env; then
  step "Pelabelan mata (atc-labeler)"
  if ! install_labeling; then
    echo "PERINGATAN: pelabelan mata gagal dipasang. Rekaman dan dashboard tetap berjalan." >&2
    echo "Lihat pesan di atas, lalu: journalctl -u atc-labeler -n 50" >&2
  fi
else
  sudo systemctl disable --now atc-labeler.service 2>/dev/null || true
fi

step "Selesai"
systemctl --no-pager --lines=0 status atc-api.service atc-mediamtx.service caddy.service | grep -E "●|Active:"
}

main "$@"
exit $?
