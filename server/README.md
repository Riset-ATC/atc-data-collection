# server/

Backend FastAPI: akun admin, partisipan, shift dan sesi, integrasi MediaMTX, kuesioner tablet, PVT, metrik, dan ekspor. Berjalan sebagai satu worker Uvicorn dengan database SQLite.

```bash
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Konfigurasi dibaca dari `.env` di akar repo (contoh: [`.env.example`](../.env.example)). Dokumentasi API: `/api/docs`.

## Struktur

| Path | Isi |
|---|---|
| `app/main.py` | Entry point: router, halaman statis `/p/` dan `/pvt/`, task latar (timer shift, FPS, metrik) |
| `app/config.py` | Semua variabel `ATC_*` beserta nilai bawaannya |
| `app/models*.py` | Tabel rekaman dan shift, kuesioner, PVT. Video tidak disimpan di database, hanya path relatifnya |
| `app/routers/` | Endpoint HTTP per area |
| `app/services/` | Logika bisnis, dipanggil router dan task latar |
| `app/cli.py` | Perintah administrasi |
| `app/labeling/` | Pelabelan mata PERCLOS + SP-7, proses terpisah `python -m app.labeling` ([`docs/pelabelan_mata.md`](../docs/pelabelan_mata.md)) |
| `alembic/versions/` | Migrasi skema (`0001` … `0007`) |
| `tests/` | pytest |

### Router

| File | Prefix | Akses |
|---|---|---|
| `auth.py` | `/api/auth` | Login dan logout admin |
| `admin.py`, `shifts.py`, `cameras.py`, `tablets.py`, `reporting.py`, `labeling.py` | `/api/admin` | Admin (cookie sesi) |
| `participant.py` | `/api/participant` | Token tablet |
| `pvt.py` | `/api/pvt` | Token perangkat PVT |
| `system.py` | `/api/health`, `/api/ui-config`, `/api/time` | Publik |
| `internal.py` | `/internal/mediamtx`, `/internal/caddy` | Hanya loopback tanpa header proxy: auth dan hook MediaMTX, izin sertifikat Caddy |

### Service

| File | Tugas |
|---|---|
| `lifecycle.py` | Start, Ganti sesi, auto-stop, finalisasi, rekonsiliasi saat server menyala |
| `hooks.py` | Hook MediaMTX → segmen dan event |
| `organize.py` | Menata file ke `<tanggal>_<label>/SesiN/MejaN/Wajah|Atas/` setelah shift selesai |
| `mediamtx.py` | Klien Control API MediaMTX |
| `cameras.py`, `stations.py` | Pilihan kamera per meja dan sinkronisasi `ATC_STATIONS` |
| `shifts.py`, `subjects.py` | Shift, penugasan meja, subjek anonim `SUB-XXXXXX` |
| `questionnaire.py` | Jadwal SP-7/KSS, pengingat, tunda, simpan idempoten |
| `pvt.py` | Kode akses, daftar shift dan ATC, validasi dan hitung ulang hasil PVT |
| `reporting.py`, `xlsx.py` | Status kuesioner/PVT per shift dan ekspor `.xlsx` |
| `fps.py`, `metrics.py` | FPS nyata lewat ffprobe, riwayat CPU/RAM/FPS 1 jam |
| `events.py` | Penulisan event log |
| `admin_account.py` | Akun admin bersama |

Aturan jadwal dan PVT: [`docs/arsitektur_kuesioner.md`](../docs/arsitektur_kuesioner.md). Lifecycle shift: [`docs/arsitektur_data_collection.md`](../docs/arsitektur_data_collection.md).

## CLI

Dijalankan dari folder `server/`:

| Perintah | Fungsi |
|---|---|
| `python -m app.cli set-admin-password [--username U] [--password-stdin]` | Buat atau ganti sandi admin. Seluruh sesi login sebelumnya menjadi tidak berlaku |
| `python -m app.cli recording-status` | Exit 3 bila ada shift yang sedang merekam atau berhenti (dipakai `update.sh`) |
| `python -m app.cli organize-recordings` | Menata rekaman shift lama yang belum tertata |
| `python -m app.cli reset-data [--yes]` | Kosongkan data uji. Tanpa `--yes` hanya menampilkan isinya |

## Migrasi

```bash
alembic upgrade head                          # wajib setiap ada migrasi baru
alembic revision --autogenerate -m "pesan"    # migrasi baru setelah mengubah models*.py
```

Migrasi tidak berjalan otomatis saat server menyala. Di server, `deploy/update.sh` mencadangkan database lalu menjalankannya.

## Tes

```bash
python -m pytest            # semua tes, ±5 menit
python -m pytest -k pvt     # sebagian
```

Tes memakai folder data sementara, sehingga data pengembangan di `var/` tidak tersentuh. Beberapa tes yang butuh `/proc` atau symlink dilewati di Windows.
