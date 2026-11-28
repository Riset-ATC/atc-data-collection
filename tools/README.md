# tools/

Alat bantu operasional (arsitektur §17.2):

| File | Tahap |
|---|---|
| `fetch_mediamtx.py` — unduh MediaMTX v1.21.3 + verifikasi SHA-256 | C2 ✓ |
| `check_recording.py` — ffprobe per segmen: resolusi, FPS, durasi, jumlah frame, jeda antar-frame, ukuran (tanpa mengubah file asli) | C10 |

## Uji lapangan (`uji_lapangan/`, 28/11)

Menilai apakah rekaman sungguhan aman untuk **8 jam**: FPS tiap kamera, CPU, suhu, RAM (tren kebocoran),
penyimpanan (proyeksi), kamera/USB, dan bukti suara terekam (level per detik + spektrogram).
Hanya membaca sistem; file rekaman tidak diubah.

Di server (sebagai `admin`):
```
/opt/atc-data-collection/tools/uji_lapangan/uji.sh start    # sebelum shift dimulai dari dashboard
/opt/atc-data-collection/tools/uji_lapangan/uji.sh status   # kapan saja selama uji
/opt/atc-data-collection/tools/uji_lapangan/uji.sh stop     # setelah shift dihentikan & selesai
```
Hasil: `/var/tmp/atc-uji/<waktu>.tar.gz` (di luar folder rekaman, tidak ikut `reset-data.sh`).
Di laptop (butuh matplotlib): ekstrak arsipnya, lalu
`python tools/uji_lapangan/report.py <folder hasil> [jam_target=8]` → `laporan.md` + grafik.
