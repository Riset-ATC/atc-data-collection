# tools/

| File | Fungsi |
|---|---|
| `fetch_mediamtx.py` | Unduh MediaMTX v1.21.3 ke `bin/` dan cek SHA-256 |
| `ux/screens.mjs` | Screenshot semua layar admin, tablet, dan PVT dengan cek tanpa-scroll dan target sentuh |
| `ux/proto-shots.mjs` | Screenshot prototipe UI di `docs/ux-redesign/prototipe/` (folder lokal, tidak di git) |
| `uji_lapangan/` | Uji rekaman sungguhan di server: FPS, CPU, suhu, RAM, disk, USB, audio |

## Uji lapangan

Menilai apakah sistem aman merekam 8 jam. Hanya membaca sistem; file rekaman tidak diubah.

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
