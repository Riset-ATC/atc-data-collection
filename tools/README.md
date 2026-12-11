# tools/

| File | Fungsi |
|---|---|
| `fetch_mediamtx.py` | Unduh MediaMTX v1.21.3 ke `bin/` dan cek SHA-256 |
| `fetch_face_landmarker.py` | Unduh model MediaPipe Face Landmarker ke `bin/models/` (SHA-256 dicek) |
| `kirim_kamera_jarak_jauh.sh` | Khusus uji: kirim kamera laptop Windows ke NUC lewat SSH sebagai "Kamera jarak jauh 1" (butuh `ATC_REMOTE_CAMERA=true` di server) |
| `ux/screens.mjs` | Screenshot semua layar admin, tablet, dan PVT dengan cek tanpa-scroll dan target sentuh |
| `uji_lapangan/` | Uji rekaman sungguhan di server: FPS, CPU, suhu, RAM, disk, USB, audio |

## Uji lapangan

Menilai apakah sistem aman merekam 8 jam. Hanya membaca sistem; file rekaman tidak diubah.

| File | Fungsi |
|---|---|
| `uji.sh` | Pintu masuk di server: `start`, `status`, `stop [folder]` |
| `monitor.py` | Pencatat beban tiap beberapa detik: CPU per proses, suhu, RAM, disk, status kamera dari MediaMTX |
| `collect.py` | Analisis file rekaman satu shift: FPS nyata per detik, jeda antar-frame, level audio, spektrogram |
| `report.py` | Laporan di laptop: `laporan.md` dan grafik FPS, CPU, RAM, disk, audio |

Di server, sebagai `admin`:
```
/opt/atc-data-collection/tools/uji_lapangan/uji.sh start    # sebelum Mulai shift
/opt/atc-data-collection/tools/uji_lapangan/uji.sh status   # selama uji
/opt/atc-data-collection/tools/uji_lapangan/uji.sh stop     # setelah shift selesai
```

Hasilnya `/var/tmp/atc-uji/<waktu>.tar.gz`. Di laptop (butuh matplotlib), ekstrak lalu:
```
python tools/uji_lapangan/report.py <folder hasil> [jam_target=8]
```
Keluarannya `laporan.md` dan grafik.
