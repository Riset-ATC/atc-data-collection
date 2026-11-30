# ATC Video Collection

Platform pengumpulan **dataset video** untuk riset deteksi *fatigue* petugas ATC. Kamera USB dicolok langsung ke server; FFmpeg → MediaMTX merekam ke disk server, dan peneliti mengendalikan sesi serta memantau live view dari web admin. PC operator ATC tidak disentuh.

Dokumen acuan:

- [`docs/arsitektur_video_collection.md`](docs/arsitektur_video_collection.md) — arsitektur & keputusan (sumber kebenaran)
- [`docs/implementation_plan_video_collection.md`](docs/implementation_plan_video_collection.md) — tahapan C1–C11
- [`docs/testing_checklist_video_collection.md`](docs/testing_checklist_video_collection.md) — checklist pengujian

> Status: C1–C4 selesai. **C5 (subjek & shift prepared) siap review.** Desain direvisi 2026-11-19 ke **model shift** (1 shift = 2 sesi × 60 menit, subjek ditukar otomatis di menit 60, rekaman menerus per meja); mulai C5 kode memakai model ini (migrasi `0002`).
>
> **Rev. 2026-11-24 — sesi fleksibel (migrasi `0005`):** sesi berganti hanya saat peneliti menekan **Ganti sesi** (kedua operator bertukar meja), jumlah sesi tidak dibatasi, dan shift berhenti otomatis setelah `ATC_SHIFT_MAX_HOURS` (8 jam). Tidak ada lagi pergantian otomatis di menit 60. Lihat arsitektur, catatan revisi 24/11.
>
> FastAPI menjadi backend induk (satu DB, satu login, satu dashboard admin). Halaman tablet (KSS/SP7) dan PVT diambil dari branch `test-questionnaire` tanpa mengubah tampilannya, dan backend-nya dipindah ke FastAPI (K1–K3); lihat arsitektur §18.

## Struktur

```
server/   FastAPI (Python)  — API, subjek/shift, integrasi MediaMTX
web/      React + Vite + TypeScript — dashboard admin (/admin); halaman tablet/PVT menyusul (K1–K2)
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

Default menyimpan data di `./var` (di-ignore git). Isi `ATC_SECRET_KEY` di `.env` dengan nilai acak (wajib untuk login):

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 2. MediaMTX + kamera virtual

Unduh MediaMTX v1.21.3 (SHA-256 diverifikasi otomatis) ke `bin/` (di-ignore git):

```bash
python tools/fetch_mediamtx.py
```

Mulai C6, MediaMTX menanyakan izin publish/baca ke FastAPI dan mengirim hook ke FastAPI, jadi **backend (langkah 3) harus berjalan di `127.0.0.1:8000`**. Urutan menyalakan bebas: bila FastAPI belum siap, publish kamera virtual ditolak lalu dicoba ulang otomatis.

Jalankan **dari akar repo** (`recordPath` relatif terhadap direktori kerja):

```bash
bin/mediamtx/v1.21.3/mediamtx.exe deploy/mediamtx.dev.yml      # Windows
```

Dua meja (`meja1`, `meja2`) langsung publish dari kamera virtual FFmpeg (`testsrc2` 848×480@30 + overlay nama meja, jam, dan nomor frame). Rekaman **mati** sampai dinyalakan per shift (C7). Live view di web admin memakai token berumur pendek dari `/api/admin/live-token` (C6). Pada run pertama Windows mungkin menampilkan prompt firewall untuk `mediamtx.exe` (UDP 8189 untuk media WebRTC); izinkan untuk jaringan privat.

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
python -m app.cli set-admin-password   # sekali: buat akun admin bersama (username default: admin)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Akun admin.** Hanya ada satu akun bersama, dan sandinya disimpan sebagai hash Argon2id. Perintah `python -m app.cli set-admin-password` juga dipakai untuk mengganti sandi atau username (`--username`). Setiap kali sandi diganti, semua sesi login lama otomatis tidak berlaku. Login berlaku `ATC_SESSION_HOURS` jam (default 12) lewat cookie `HttpOnly`. Setelah 10 kali gagal login dari IP yang sama, login diblokir selama 15 menit.

Database **tidak** dimigrasikan otomatis oleh aplikasi. Setelah menarik perubahan yang berisi migrasi baru, jalankan lagi `alembic upgrade head`. Status skema terlihat di `/api/health` (`database.status`) dan di halaman admin. Setelah mengubah `app/models.py`, buat migrasi dengan `alembic revision --autogenerate -m "..."`, tinjau hasilnya, lalu pastikan `alembic check` bersih.

Migrasi `0002` (model shift) **menolak berjalan** bila tabel model lama (`participants`, `sessions`, `session_events`, `recording_segments`) masih berisi data, karena datanya tidak bisa dipetakan otomatis ke subjek/shift. Begitu pula downgrade-nya.

- Cek: <http://127.0.0.1:8000/api/health>
- Dokumentasi API: <http://127.0.0.1:8000/api/docs>. Di sana Anda bisa mencoba `POST /api/auth/login`; cookie tersimpan otomatis, lalu `GET /api/admin/system` bisa dipanggil.

**Merekam (C7; sesi fleksibel 24/11).** Di web admin: buat subjek → buat shift (subjek sesi 1 per meja) → **Mulai shift**. Kedua meja merekam sekaligus, dan sesi 1 dimulai saat segmen pertama tiba. Saat kedua operator bertukar meja, tekan **Ganti sesi** di Monitor: sesi berjalan ditutup dan sesi berikutnya dimulai pada waktu klik (jam server), subjek kedua meja otomatis ditukar, dan rekaman semua kamera dipotong di titik itu (jeda ±0,3 dtk) supaya file sesi baru mulai dari segmen1. Jumlah sesi tidak dibatasi; tidak ada pergantian otomatis. Setelah `ATC_SESSION_MIN` menit (default 60), Monitor hanya memberi tanda. Shift berhenti lewat **Hentikan shift**, atau otomatis `ATC_SHIFT_MAX_HOURS` jam (default 8) setelah segmen pertama. Timer berjalan di server, jadi browser boleh ditutup. Untuk mencoba cepat, set `ATC_TEST_MODE=true` di `.env`; form buat shift lalu menampilkan durasi sesi acuan dan batas shift (API: `"session_duration_min"`, `"max_duration_min"`), dan shift seperti itu diberi label MODE UJI. Selama merekam, file ada di `var/recordings/<shift_id>/`. Setelah shift selesai, file dirapikan ke `var/recordings/<tanggal>_<label>/Sesi1/Meja1/Wajah/meja1_<tanggal>_segmen1.mp4` (kamera atas: `Sesi1/Meja1/Atas/meja1_atas_…`) beserta `manifest.json`. Tiap meja punya kamera wajah (wajib) dan kamera atas (`<meja>_atas`, opsional, tanpa audio; `ATC_TOP_CAMERAS`).

### 4. Frontend

Di terminal lain:

```bash
cd web
npm install
npm run dev
```

Buka <http://127.0.0.1:5173/admin> lalu login. Vite mem-proxy `/api` ke FastAPI dan `/live` ke MediaMTX.

| Halaman | Isi |
|---|---|
| **Monitor** (`/admin`) | Jam server, indikator REC, sisa disk, status MediaMTX; kepala shift (Mulai/**Ganti sesi**/Hentikan, durasi sesi berjalan, hitung mundur batas shift); dua kartu meja (live view, status kamera/rekaman, subjek saat ini, durasi, segmen, bitrate); panel event terbaru |
| **Shift** | Buat shift (pilih subjek per meja; durasi sesi bisa diubah hanya di mode uji), daftar & detail shift, segmen, timeline, unduh manifest |
| **Subjek** | Buat & lihat `subject_id` |
| **Sistem** | Status API/database, selisih jam laptop vs server, disk, status path MediaMTX |

### 4b. Tablet kuesioner KSS/SP-7 (K1)

Halaman tablet (`web/participant`, `web/shared`) milik branch kuesioner dan disajikan FastAPI di `/p/` dan `/shared/`. Isinya tidak diubah.

1. Buka **Tablet & PVT** → **Buat tautan** untuk tiap meja. Pindai **QR code** yang muncul dengan kamera tablet; bila gagal, buka tautan `…/p/#s=<token>` di bawahnya. QR dan tautan hanya ditampilkan sekali. Setelah dibuka, tablet cukup memakai alamat `…/p/` (bisa di-bookmark).
2. Buka tautan itu **sekali** di tablet fisik meja tersebut. Tablet tetap di meja, dan server menentukan sendiri siapa yang dilayani dari penugasan shift. Saat pergantian operator, tablet otomatis berganti ke subjek sesi 2.
3. Saat **Mulai shift**, baseline muncul begitu rekaman benar-benar berjalan, lalu periodik tiap 15 menit sejak baseline disimpan.
   **KSS diarsipkan (30/11):** responden hanya mengisi SP-7. `ATC_QUESTIONNAIRE_KSS=true` menyalakan KSS lagi (KSS lalu SP-7). Kolom KSS di ringkasan muncul bila KSS aktif atau shift itu punya data KSS; data lama tidak hilang.

Mode uji: dengan `ATC_TEST_MODE=true`, shift bisa dibuat lewat API dengan `"questionnaire_intervals": {"period_seconds": 20, "reminder_interval_seconds": 5, "close_grace_seconds": 10}`.

Catatan dev: Vite dan FastAPI hanya terikat ke `127.0.0.1`, jadi tablet sungguhan di WiFi belum bisa menjangkaunya. Untuk mencoba, buka tautan di browser laptop yang sama. Akses dari tablet lewat HTTPS Caddy diatur di C9.

Aturan lengkap dan daftar penyesuaian sisi admin: [`docs/arsitektur_kuesioner.md`](docs/arsitektur_kuesioner.md).

### 4c. PVT-B (K2)

Halaman PVT (`web/pvt`) milik branch kuesioner dan disajikan FastAPI di `/pvt/`. Isinya tidak diubah. PVT tidak ikut Mulai shift.

1. Buka **Tablet & PVT** → kartu **Akses PVT** → **Buat kode PVT**.
2. Buka `…/pvt/` di perangkat apa pun (tablet peneliti, laptop, HP) dan masukkan kode 6 karakter tadi. Beberapa perangkat boleh dipakai bersamaan.
3. Pilih shift → nama ATC (catatan subjek) → **PVT sebelum shift** (hanya selama shift `prepared`) atau **PVT sesudah shift** (hanya setelah shift selesai).

Mode uji: `ATC_TEST_MODE=true` dan `ATC_PVT_TEST_DURATION_S=15` mempersingkat tes. Rinciannya di [`docs/arsitektur_kuesioner.md`](docs/arsitektur_kuesioner.md) §6.

### 4d. Pemantauan & ekspor kuesioner/PVT (K3)

- **Monitor:** kartu tiap meja menampilkan status tablet dan KSS/SP-7 subjek yang sedang duduk di meja itu (form aktif atau jadwal berikutnya).
- **Shift → detail:** kartu Kuesioner KSS/SP-7 (per sesi × meja), PVT sebelum/sesudah per subjek, dan **Ekspor**: JSON lengkap atau CSV per tabel (`participants`, `assessments`, `reminders`, `pvt_results`, `pvt_trials`, `events`). Semua waktu `*_utc` = jam server.

Rinciannya di [`docs/arsitektur_kuesioner.md`](docs/arsitektur_kuesioner.md) §7.

### 5. Pengujian & build

```bash
cd server && pytest            # test backend (venv aktif; jangan `python -m pytest`, karena folder server/alembic menutupi paket alembic)
cd web && npm run build        # typecheck + build produksi ke web/dist (di-ignore git)
```

## Aturan repo

- Jangan commit `.env`, sandi, token, video, database, atau data riset apa pun (dijaga `.gitignore`).
- Tidak ada penghapusan otomatis rekaman, baik di aplikasi maupun MediaMTX.
- Satu tahap (C1, C2, …) = satu commit/PR yang direview sebelum lanjut.

