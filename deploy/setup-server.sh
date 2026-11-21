#!/usr/bin/env bash
# Persiapan server Fedora SEKALI SAJA (C9). Jalankan sebagai admin (bukan root), dari clone mana pun:
#   bash deploy/setup-server.sh "https://192.168.1.2, https://100.94.202.60, https://nuc-riset"
# Argumen = alamat situs Caddy (dipisah koma). Bisa diubah nanti di /etc/atc/caddy.env.
#
# Yang dilakukan (idempoten, aman diulang):
#   paket (caddy, v4l-utils, sqlite), user layanan `atc`, /var/lib/atc, /etc/atc/*.env,
#   clone /opt/atc-data-collection, lalu deploy/update.sh (venv, MediaMTX, build, migrasi, layanan).
# Yang TIDAK dilakukan (pengaturan keamanan, dijalankan pemilik server sendiri; lihat docs/deploy_fedora.md):
#   membuka port firewalld, boolean SELinux, set-local-rtc, memasang root CA di laptop admin.
set -euo pipefail

SITES="${1:-}"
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

step "Direktori data & konfigurasi"
sudo install -d -m 750 -o atc -g atc /var/lib/atc /var/lib/atc/data /var/lib/atc/recordings
sudo install -d -m 750 -o root -g atc /etc/atc

step "Kode di $APP (milik $ME; layanan hanya membaca)"
if [[ ! -d "$APP/.git" ]]; then
  src="$(git -C "$(dirname "$0")/.." remote get-url origin)"
  sudo install -d -m 755 -o "$ME" -g "$ME" "$APP"
  git clone --quiet --branch "${ATC_DEPLOY_BRANCH:-video-collection}" "$src" "$APP"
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
if [[ -n "$SITES" ]] || ! sudo test -f /etc/atc/caddy.env; then
  [[ -n "$SITES" ]] || SITES="https://$(hostname)"
  # Alamat HTTP (tablet & PVT saja, keputusan 21/11) = alamat yang sama dengan skema http://.
  HTTP_SITES="${SITES//https:\/\//http://}"
  printf 'ATC_SITE_ADDRESSES="%s"\nATC_HTTP_SITE_ADDRESSES="%s"\n' "$SITES" "$HTTP_SITES" \
    | put_file 644 root:root /etc/atc/caddy.env
  echo "Alamat situs: $SITES (tablet & PVT juga: $HTTP_SITES)"
fi
sudo install -d -m 755 /etc/systemd/system/caddy.service.d
printf '[Service]\nEnvironmentFile=/etc/atc/caddy.env\n' | put_file 644 root:root /etc/systemd/system/caddy.service.d/atc.conf
sudo install -d -m 755 /etc/caddy/Caddyfile.d
sudo systemctl daemon-reload
sudo systemctl enable caddy.service

step "Pasang aplikasi (deploy/update.sh)"
"$APP/deploy/update.sh"

cat <<'NEXT'

== Langkah berikutnya (dijalankan pemilik server sendiri; lihat docs/deploy_fedora.md):
  1. Firewall:  sudo firewall-cmd --permanent --add-service=http --add-service=https --add-port=8189/udp && sudo firewall-cmd --reload
  2. Akun admin: sudo -u atc bash -c 'set -a; . /etc/atc/atc.env; cd /opt/atc-data-collection/server; .venv/bin/python -m app.cli set-admin-password'
  3. Kamera: isi /etc/atc/cameras.env lalu  sudo systemctl restart atc-mediamtx
  4. Root CA Caddy untuk laptop admin saja (tablet/PVT lewat HTTP): /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt
NEXT
