# ATC Data Collection

Platform pengumpulan dataset video dan kuesioner untuk riset deteksi *fatigue* petugas ATC.

- Kamera USB dicolok ke server. FFmpeg mengirim video ke MediaMTX, yang merekamnya ke disk server.
- Peneliti mengendalikan shift dan memantau live view dari dashboard admin.
- Operator mengisi SP-7 (dan KSS bila diaktifkan) di tablet tiap meja. PVT dikerjakan sebelum dan sesudah shift.
- PC operator ATC tidak disentuh.

## Struktur

```
server/   FastAPI: API, lifecycle shift, integrasi MediaMTX, kuesioner, PVT
web/      Dashboard admin (React + Vite + Tailwind, /admin); halaman tablet (/p/) dan PVT (/pvt/) JS murni
deploy/   Konfigurasi MediaMTX, Caddy, systemd, dan skrip server
tools/    Pengunduh MediaMTX, uji lapangan, screenshot UI
docs/     Arsitektur, deploy, checklist pengujian
```

Dokumen:

| Dokumen | Isi |
|---|---|
| [`docs/arsitektur_video_collection.md`](docs/arsitektur_video_collection.md) | Komponen, lifecycle shift, rekaman, waktu, data |
| [`docs/arsitektur_kuesioner.md`](docs/arsitektur_kuesioner.md) | Aturan jadwal SP-7/KSS, PVT, ekspor |
| [`docs/deploy_fedora.md`](docs/deploy_fedora.md) | Pemasangan dan update di server |
| [`docs/panduan_uji_coba_tailscale.md`](docs/panduan_uji_coba_tailscale.md) | Mencoba sistem di server lewat Tailscale |
| [`docs/testing_checklist_video_collection.md`](docs/testing_checklist_video_collection.md) | Checklist pengujian sebelum pengambilan data |

## Prasyarat

| Komponen | Versi |
|---|---|
| Python | ≥ 3.12 |
| Node.js | ≥ 20.19 |
| FFmpeg | dengan `libx264` |
| MediaMTX | v1.21.3 (diunduh skrip) |

## Menjalankan di laptop (pengembangan)

### 1. Konfigurasi

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # isi ke ATC_SECRET_KEY
```

Data disimpan di `./var` (di-ignore git).

### 2. MediaMTX dengan kamera virtual

```bash
python tools/fetch_mediamtx.py                                  # unduh ke bin/, SHA-256 dicek
bin/mediamtx/v1.21.3/mediamtx.exe deploy/mediamtx.dev.yml       # jalankan dari akar repo
```

- Tiap meja mendapat kamera virtual FFmpeg (`testsrc2` dengan nama meja, jam, dan nomor frame).
- MediaMTX menanyakan izin dan mengirim hook ke FastAPI di `127.0.0.1:8000`. Bila FastAPI belum menyala, publish dicoba ulang otomatis.
- Live view memakai UDP 8189. Izinkan `mediamtx.exe` hanya di jaringan privat.

### 3. Backend

```bash
cd server
python -m venv .venv
.venv\Scripts\activate                 # Fedora: source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
python -m app.cli set-admin-password   # akun admin bersama (default: admin)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Migrasi tidak berjalan otomatis. Jalankan `alembic upgrade head` setiap ada migrasi baru.
- `set-admin-password` juga dipakai untuk mengganti sandi; semua login lama ikut tidak berlaku.
- Dokumentasi API: <http://127.0.0.1:8000/api/docs>.

### 4. Frontend

```bash
cd web
npm install
npm run dev
```

Buka <http://127.0.0.1:5173/admin>. Vite meneruskan `/api` ke FastAPI dan `/live` ke MediaMTX.

Halaman tablet (`/p/`) dan PVT (`/pvt/`) dilayani FastAPI. Di laptop, buka keduanya di browser yang sama karena server hanya terikat ke `127.0.0.1`.

## Alur kerja

1. **Partisipan:** buat ID partisipan. Catatan dipakai sebagai nama tampilan; jangan isi nama asli.
2. **Atur Shift:** buat shift dan pilih operator sesi 1 untuk tiap meja.
3. **Kuisioner dan PVT:**
   - **Buat tautan** per meja, lalu pindai QR dengan tablet meja itu. Setelahnya tablet cukup membuka `…/p/`.
   - **Buat kode PVT**, buka `…/pvt/` di perangkat mana pun, lalu masukkan kodenya.
4. **PVT awal:** dikerjakan selama shift belum dimulai.
5. **Mulai shift** (halaman Rekaman): semua kamera merekam. Sesi 1 dimulai saat segmen pertama tiba, lalu tablet menampilkan kuesioner baseline.
6. **Ganti ke sesi N:** tekan saat kedua operator bertukar meja. Subjek ditukar dan rekaman dipotong di titik itu. Jumlah sesi tidak dibatasi.
7. **Hentikan shift:** manual, atau otomatis setelah `ATC_SHIFT_MAX_HOURS` jam (default 8) sejak segmen pertama.
8. **PVT akhir:** dikerjakan setelah shift selesai.
9. **Ekspor:** Atur Shift → detail shift → JSON lengkap, CSV per tabel, atau ringkasan CSV berwaktu WIB.

Rekaman setelah shift selesai:

```
recordings/<tanggal>_<label>/
├── manifest.json
├── Sesi1/Meja1/Wajah/meja1_<tanggal>_segmen1.mp4
├── Sesi1/Meja1/Atas/meja1_atas_<tanggal>_segmen1.mp4
└── Sesi2/…
```

Timer shift berjalan di server, jadi browser admin boleh ditutup.

## Dashboard admin

| Halaman | Isi |
|---|---|
| **Rekaman** (`/admin`) | Ringkasan shift dan tombol aksi; per meja: pilihan kamera, live view, meter mic, bitrate, resolusi, dan FPS |
| **Aktivitas** | Status tablet, kuesioner per operator, PVT shift 24 jam terakhir, event log |
| **Sistem** | Status API dan database, jam server, mode, penyimpanan, grafik FPS/CPU/RAM 1 jam, status MediaMTX |
| **Atur Shift** | Buat shift, daftar dan detail shift, ekspor |
| **Partisipan** | Buat dan lihat ID partisipan |
| **Kuisioner dan PVT** | Tautan tablet per meja dan kode akses PVT |

## Mode uji

`ATC_TEST_MODE=true` di `.env` membuka opsi durasi singkat. Data dari shift seperti ini diberi label MODE UJI.

- Form buat shift menampilkan durasi sesi acuan dan batas shift.
- Interval kuesioner bisa dipercepat lewat API, mis. `"questionnaire_intervals": {"period_seconds": 20, "reminder_interval_seconds": 5, "close_grace_seconds": 10}`.
- `ATC_PVT_TEST_DURATION_S=15` mempersingkat PVT.

## Pengujian dan build

```bash
cd server && python -m pytest
cd web && npm run build          # typecheck + build ke web/dist
```

Screenshot semua layar dengan cek tanpa-scroll dan target sentuh (dev server lengkap harus berjalan dengan `ATC_TEST_MODE=true`):

```bash
ATC_ADMIN_TOKEN=<cookie admin> node tools/ux/screens.mjs <folder>
```

## Aturan repo

- Jangan commit `.env`, sandi, token, video, database, atau data riset (dijaga `.gitignore`).
- Rekaman tidak pernah dihapus otomatis, baik oleh aplikasi maupun MediaMTX.
