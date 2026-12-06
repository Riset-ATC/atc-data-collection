#!/usr/bin/env bash
set -euo pipefail

APP=/opt/atc-data-collection
ME="$(id -un)"
[[ "$ME" != root ]] || { echo "Jalankan sebagai admin (bukan root); sudo dipakai bila perlu." >&2; exit 1; }
step() { printf '\n== %s\n' "$*"; }
# put_file <mode> <owner:group> <tujuan> — isi dari stdin; izin sudah benar sejak file dibuat (rahasia aman).
put_file() { sudo sh -c "umask 077; cat > '$3.tmp' && chown '$2' '$3.tmp' && chmod '$1' '$3.tmp' && mv '$3.tmp' '$3'"; }

step "Cek FFmpeg dengan libx264 (RPM Fusion)"
if ! ffmpeg -hide_banner -encoders 2>/dev/null | grep libx264 >/dev/null; then
  echo "FFmpeg tanpa libx264. Pasang dulu (lihat docs/deploy_fedora.md §2): RPM Fusion free + dnf swap ffmpeg-free ffmpeg" >&2
  exit 1
fi

step "Paket"
sudo dnf install -y --quiet caddy v4l-utils sqlite git curl nodejs npm python3

step "User layanan 'atc' (tanpa login, tanpa sudo)"
if ! id atc >/dev/null 2>&1; then
  sudo useradd --system --home-dir /var/lib/atc --shell /usr/sbin/nologin atc
fi
sudo usermod -aG video atc
# Mic bawaan kamera: /dev/snd/* milik grup audio
sudo usermod -aG audio atc

step "Direktori data & konfigurasi"
sudo install -d -m 750 -o atc -g atc /var/lib/atc /var/lib/atc/data /var/lib/atc/recordings
sudo install -d -m 750 -o root -g atc /etc/atc

step "Kode di $APP (milik $ME; layanan hanya membaca)"
if [[ ! -d "$APP/.git" ]]; then
  src="$(git -C "$(dirname "$0")/.." remote get-url origin)"
  sudo install -d -m 755 -o "$ME" -g "$ME" "$APP"
  git clone --quiet --branch "${ATC_DEPLOY_BRANCH:-main}" "$src" "$APP"
fi

step "Environment produksi"
if ! sudo test -f /etc/atc/atc.env; then
  secret="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  sed "s|^ATC_SECRET_KEY=.*|ATC_SECRET_KEY=$secret|" "$APP/deploy/atc.env.example" \
    | put_file 640 root:atc /etc/atc/atc.env
  echo "Dibuat /etc/atc/atc.env (ATC_SECRET_KEY dibuat acak, tidak ditampilkan)."
fi
if ! sudo test -f /etc/atc/cameras.env; then
  sudo install -m 640 -o root -g atc "$APP/deploy/cameras.env.example" /etc/atc/cameras.env
  echo "Dibuat /etc/atc/cameras.env — isi ATC_CAM_MEJA1/2 setelah kamera dipasang."
fi
sudo systemctl daemon-reload
sudo systemctl enable caddy.service

step "Pasang aplikasi (deploy/update.sh)"
"$APP/deploy/update.sh"
