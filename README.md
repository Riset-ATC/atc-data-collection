# ATC Video Collection

Platform pengumpulan **dataset video** untuk riset deteksi *fatigue* petugas ATC. Kamera USB dicolok langsung ke server; FFmpeg → MediaMTX merekam ke disk server, dan peneliti mengendalikan sesi serta memantau live view dari web admin. PC operator ATC tidak disentuh.

Dokumen acuan:

- [`docs/arsitektur_video_collection.md`](docs/arsitektur_video_collection.md) — arsitektur & keputusan (sumber kebenaran)
- [`docs/implementation_plan_video_collection.md`](docs/implementation_plan_video_collection.md) — tahapan C1–C11
- [`docs/testing_checklist_video_collection.md`](docs/testing_checklist_video_collection.md) — checklist pengujian

> Status: **C3 — database, model, migrasi**. Belum ada login atau kontrol rekaman dari UI.

## Struktur

```
server/   FastAPI (Python)  — API, sesi, integrasi MediaMTX
web/      React + Vite + TypeScript — UI admin (/admin) & tablet (/tablet, disiapkan)
deploy/   konfigurasi MediaMTX, Caddy, systemd (diisi mulai C2/C9)
tools/    alat bantu, mis. pemeriksa rekaman (C10)
docs/     dokumen arsitektur, rencana, checklist
```

## Prasyarat

| Komponen | Versi yang dipakai saat C1 |
|---|---|
| Python | ≥ 3.12 (diuji 3.13) |
| Node.js | ≥ 20.19 (diuji 26) |
| FFmpeg (dengan `libx264`) | diuji build 2025-03 (gyan.dev, Windows) |
| MediaMTX | **v1.21.3** (diunduh skrip, lihat langkah 2) |

## Menjalankan (pengembangan)

### 1. Konfigurasi

```bash
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
```

Default menyimpan data di `./var` (di-ignore git).

### 2. MediaMTX + kamera virtual

Unduh MediaMTX v1.21.3 (SHA-256 diverifikasi otomatis) ke `bin/` (di-ignore git):

```bash
python tools/fetch_mediamtx.py
```

Jalankan **dari akar repo** (`recordPath` relatif terhadap direktori kerja):

```bash
bin/mediamtx/v1.21.3/mediamtx.exe deploy/mediamtx.dev.yml      # Windows
```

Dua meja (`meja1`, `meja2`) langsung publish dari kamera virtual FFmpeg (`testsrc2` 848×480@30 + overlay nama meja, jam, dan nomor frame). Rekaman **mati** sampai dinyalakan per sesi (C7). Pada run pertama Windows mungkin menampilkan prompt firewall untuk `mediamtx.exe` (UDP 8189 untuk media WebRTC); izinkan untuk jaringan privat.

Port (dev): RTSP `127.0.0.1:8554`, WHEP `127.0.0.1:8889`, Control API `127.0.0.1:9997`, ICE UDP `:8189`.

Media WebRTC memakai UDP 8189 dan listener dev mengikat semua interface (:8189), karena alamat loopback saja membuat live view gagal. Izinkan port ini hanya pada profil jaringan privat yang digunakan untuk pengembangan; jangan izinkan pada jaringan publik. Pada deploy Fedora, batasi aturan firewalld ke jaringan/interface admin yang diperlukan. Recovery rekaman setelah MediaMTX restart akan diuji pada tahap pengujian ketahanan sebelum uji lapangan.

### 3. Backend

```bash
cd server
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Fedora:   source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head          # buat/perbarui skema database (SQLite di var/data/)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Database **tidak** dimigrasikan otomatis oleh aplikasi. Setelah menarik perubahan yang berisi migrasi baru, jalankan lagi `alembic upgrade head`. Status skema terlihat di `/api/health` (`database.status`) dan di halaman admin. Setelah mengubah `app/models.py`, buat migrasi dengan `alembic revision --autogenerate -m "..."`, tinjau hasilnya, lalu pastikan `alembic check` bersih.

- Cek: <http://127.0.0.1:8000/api/health>
- Dokumentasi API: <http://127.0.0.1:8000/api/docs>

### 4. Frontend

Di terminal lain:

```bash
cd web
npm install
npm run dev
```

Buka <http://127.0.0.1:5173/admin>. Halaman menampilkan status server, jam server, dan **live view tiap meja** (WHEP). Vite mem-proxy `/api` ke FastAPI dan `/live` ke MediaMTX.

### 5. Pengujian & build

```bash
cd server && pytest            # test backend
cd web && npm run build        # typecheck + build produksi ke web/dist (di-ignore git)
```

## Aturan repo

- Jangan commit `.env`, sandi, token, video, database, atau data riset apa pun (dijaga `.gitignore`).
- Tidak ada penghapusan otomatis rekaman, baik di aplikasi maupun MediaMTX.
- Satu tahap (C1, C2, …) = satu commit/PR yang direview sebelum lanjut.

