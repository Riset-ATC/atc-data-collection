# deploy/

Konfigurasi dan skrip server. Panduan lengkap: [`docs/deploy_fedora.md`](../docs/deploy_fedora.md).

| File | Fungsi |
|---|---|
| `setup-server.sh` | Pemasangan pertama: paket, user `atc`, direktori, `/etc/atc/*.env`, clone, lalu `update.sh` |
| `update.sh` | Tarik `main`, pasang dependensi, cadangkan database, migrasi, restart layanan |
| `reset-data.sh` | Hapus semua data uji termasuk video (konfirmasi `HAPUS`) |
| `atc-camera.sh` | FFmpeg per kamera, dijalankan MediaMTX |
| `mediamtx.yml` | MediaMTX produksi |
| `mediamtx.dev.yml` | MediaMTX pengembangan dengan kamera virtual |
| `Caddyfile` | HTTPS admin, HTTP tablet dan PVT |
| `systemd/` | `atc-api.service`, `atc-mediamtx.service`, `atc-labeler.service` (opsional, `ATC_LABELING_ENABLED=true`) |
| `atc.env.example` | Contoh `/etc/atc/atc.env` |
| `cameras.env.example` | Contoh `/etc/atc/cameras.env` |
