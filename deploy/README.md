# deploy/

Konfigurasi layanan (arsitektur §17.2). Diisi bertahap:

| File | Tahap |
|---|---|
| `mediamtx.dev.yml` — MediaMTX + kamera virtual untuk Windows | C2 ✓ |
| `mediamtx.yml` — produksi Fedora (v4l2, `/dev/v4l/by-path`) | C9 |
| `Caddyfile` — HTTPS satu origin (`tls internal`) | C9 |
| `systemd/` — unit layanan (`Restart=always`) | C9 |
