# ATC Video Collection

Platform pengumpulan **dataset video** untuk riset deteksi *fatigue* petugas ATC. Kamera USB dicolok langsung ke server; FFmpeg → MediaMTX merekam ke disk server, dan peneliti mengendalikan sesi serta memantau live view dari web admin. PC operator ATC tidak disentuh.

Dokumen acuan:

- [`docs/arsitektur_video_collection.md`](docs/arsitektur_video_collection.md) — arsitektur & keputusan (sumber kebenaran)
- [`docs/implementation_plan_video_collection.md`](docs/implementation_plan_video_collection.md) — tahapan C1–C11
- [`docs/testing_checklist_video_collection.md`](docs/testing_checklist_video_collection.md) — checklist pengujian

> Status: **C1 — kerangka repo**. Belum ada MediaMTX, database, login, atau perekaman.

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
| FFmpeg, MediaMTX v1.21.3 | dibutuhkan mulai C2 |

## Menjalankan (pengembangan)

### 1. Konfigurasi

```bash
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
```

Default menyimpan data di `./var` (di-ignore git).

### 2. Backend

```bash
cd server
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Fedora:   source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Cek: <http://127.0.0.1:8000/api/health>
- Dokumentasi API: <http://127.0.0.1:8000/api/docs>

### 3. Frontend

Di terminal lain:

```bash
cd web
npm install
npm run dev
```

Buka <http://127.0.0.1:5173/admin>. Halaman menampilkan status koneksi ke server dan jam server. Vite mem-proxy `/api` ke FastAPI, dan `/live` ke MediaMTX (dipakai mulai C2).

### 4. Pengujian & build

```bash
cd server && pytest            # test backend
cd web && npm run build        # typecheck + build produksi ke web/dist (di-ignore git)
```

## Aturan repo

- Jangan commit `.env`, sandi, token, video, database, atau data riset apa pun (dijaga `.gitignore`).
- Tidak ada penghapusan otomatis rekaman, baik di aplikasi maupun MediaMTX.
- Satu tahap (C1, C2, …) = satu commit/PR yang direview sebelum lanjut.
