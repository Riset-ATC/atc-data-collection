<div align="center">

  # ATC Data Collection

  **Platform pengumpulan data multimodal berbasis web untuk penelitian kelelahan (*fatigue*) Air Traffic Controller (ATC).**

  [![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
  [![FastAPI](https://img.shields.io/badge/FastAPI-0.163-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
  [![SQLite](https://img.shields.io/badge/SQLite-SQLAlchemy_2.1-003B57?style=flat-square&logo=sqlite&logoColor=white)](https://www.sqlalchemy.org/)
  [![React](https://img.shields.io/badge/React-19-149ECA?style=flat-square&logo=react&logoColor=white)](https://react.dev/)
  [![TypeScript](https://img.shields.io/badge/TypeScript-7-3178C6?style=flat-square&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
  [![Vite](https://img.shields.io/badge/Vite-8-646CFF?style=flat-square&logo=vite&logoColor=white)](https://vite.dev/)
  [![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-4-06B6D4?style=flat-square&logo=tailwindcss&logoColor=white)](https://tailwindcss.com/)
  [![MediaMTX](https://img.shields.io/badge/MediaMTX-v1.21.3-2D3748?style=flat-square)](https://github.com/bluenviron/mediamtx)
  [![FFmpeg](https://img.shields.io/badge/FFmpeg-H.264-007808?style=flat-square&logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
  [![Fedora](https://img.shields.io/badge/Server-Fedora-51A2DA?style=flat-square&logo=fedora&logoColor=white)](https://fedoraproject.org/)

  [✨ Fitur](#-fitur-utama) • [🚀 Setup](#-setup-guide) • [📸 Tampilan](#-tampilan) • [📁 Struktur](#-struktur-folder) • [📚 Dokumentasi](#-dokumentasi)
</div>

---

**ATC Data Collection** merekam video operator ATC dari dua kamera per meja (wajah dan atas), menjadwalkan kuesioner SP-7 (dan KSS bila diaktifkan) di tablet tiap meja, serta menjalankan PVT sebelum dan sesudah shift. Semua data memakai jam server yang sama, sehingga video, jawaban kuesioner, dan hasil PVT dapat langsung dicocokkan melalui ID subjek dan waktu. Seluruh proses pengambilan data tidak melibatkan PC operator.

---

## 🎯 Overview

- Kamera USB dihubungkan langsung ke server. Rekaman ditulis ke disk server dan tidak bergantung pada WiFi.
- Tiap shift memiliki jadwal sesi, penugasan subjek per meja, dan event log di satu database.
- Kuesioner dan PVT terikat ke shift dan subjek yang sama dengan videonya.
- Satu tombol ekspor menghasilkan file Excel berwaktu WIB dengan milidetik.

---

## 🧭 Cara Kerja

```
+---------- Meja operator ----------+          +------------------------ Server Fedora ------------------------+
|                                   |   USB    |                                                               |
|  Kamera wajah + mic  -------------+--------->|  FFmpeg --RTSP--> MediaMTX ----> Rekaman fMP4 (disk server)   |
|  Kamera atas  --------------------+--------->|                      |    ^                                   |
|                                   |          |          auth + hook v    | Control API                       |
|  Tablet SP-7 / KSS  ----- WiFi ---+---+      |                    FastAPI ----> SQLite                       |
+-----------------------------------+   |      |                      ^                                        |
                                        +----->|                    Caddy  (/admin, /api, /p/, /pvt/, /live)   |
  Perangkat PVT  ------------ WiFi -----+      +---------------------------------------------------------------+
  Laptop peneliti (dashboard + live) ---+
```

1. **FFmpeg** membaca tiap kamera, meng-encode H.264, lalu mengirimnya ke **MediaMTX** di server yang sama.
2. **MediaMTX** merekam ke disk dan menyajikan live view WebRTC (WHEP) ke dashboard.
3. **FastAPI** mengatur shift, sesi, kuesioner, PVT, dan event log. Setelah shift selesai, file video ditata per sesi dan meja.
4. **Caddy** menyajikan seluruh layanan melalui satu alamat.

Detail: [`docs/arsitektur_data_collection.md`](docs/arsitektur_data_collection.md).

---

## ✨ Fitur Utama

| Fitur | Fungsi | Manfaat |
|---|---|---|
| 🎥 **Rekaman multi-kamera** | Kamera wajah (dengan mic) dan kamera atas per meja, direkam di server | Rekaman tetap utuh meskipun koneksi WiFi terputus |
| 🔁 **Ganti sesi** | Saat operator bertukar meja, subjek ditukar dan rekaman dipotong tepat di titik itu | Setiap file video hanya berisi satu operator |
| 📺 **Live view dan monitoring** | Live view WebRTC, meter mic, bitrate, resolusi, dan FPS nyata per kamera | Gangguan kamera dapat diketahui saat itu juga, tidak menunggu shift selesai |
| 📝 **Kuesioner SP-7 / KSS** | Baseline di awal sesi, lalu berkala tiap 15 menit dengan pengingat dan getar di tablet | Label kelelahan terkumpul sesuai jadwal |
| ⏱️ **PVT-B** | Tes kewaspadaan 3 menit sebelum dan sesudah shift, di perangkat apa pun lewat kode akses | Ukuran performa objektif sebagai pembanding SP-7 |
| 👁️ **Pelabelan awal (opsional)** | PERCLOS dari kamera wajah (MediaPipe) digabung SP-7, di proses terpisah dari rekaman | Label provisional untuk dataset; bukan diagnosis |
| 📊 **Aktivitas dan Sistem** | Status tablet, kuesioner, riwayat PVT, event log, grafik FPS/CPU/RAM 1 jam | Kelengkapan data dapat dipantau dari satu layar |
| 📦 **Ekspor Excel** | Satu `.xlsx` per shift: Video, Sesi, Kuesioner, PVT, PVT_Stimulus | Data dapat langsung digunakan oleh tim model |
| 🗂️ **Folder tertata otomatis** | `Sesi/Meja/Kamera` + `manifest.json` per shift | Dataset dapat dipahami tanpa membuka database |
| ⏰ **Auto-stop** | Shift berhenti otomatis setelah batas waktu (default 8 jam) | Mencegah disk penuh apabila shift lupa dihentikan |

<details>
<summary><b>📖 Detail fitur</b></summary>

### 🎥 Rekaman
- Kamera dibaca MJPEG 1280×720 30 fps, di-encode H.264 4000k tanpa B-frame. Mic kamera wajah direkam sebagai Opus mono 48 kHz.
- File fMP4 bersegmen 15 menit, dan juga dipotong di setiap Ganti sesi.
- Kamera (bawaan laptop atau USB) dan mikrofon dipilih dari dashboard: `/dev/v4l/by-path` di Linux, DirectShow di Windows.
- Rekaman tidak pernah dihapus otomatis, baik oleh aplikasi maupun MediaMTX.

### 📝 Kuesioner
- Jadwal dihitung server: baseline saat sesi dimulai, lalu berkala tiap 15 menit sejak baseline tersimpan.
- Pengingat tiap 2 menit selama form belum diisi. Form yang belum diisi saat jadwal berikutnya tiba ditandai terlewat.
- Operator dapat menunda pengisian ketika sedang bertugas. Setiap penyimpanan memakai `Idempotency-Key`, sehingga ketukan ganda tidak menggandakan jawaban.

### ⏱️ PVT
- PVT-B 3 menit, ISI acak 1–4 detik, lapse ≥ 355 ms, false start < 100 ms.
- Klasifikasi dan ringkasan dihitung ulang server dari data per stimulus.
- Hasil yang gagal terkirim disimpan di perangkat dan dikirim ulang otomatis.

Aturan lengkap: [`docs/arsitektur_kuesioner.md`](docs/arsitektur_kuesioner.md).

</details>

---

## 📸 Tampilan

<div align="center">
  <img src="./docs/images/rekaman.png" alt="Halaman Rekaman: ringkasan shift, live view, dan monitoring video per meja" width="800"/>
</div>

<div align="center">
  <img src="./docs/images/aktivitas.png" alt="Halaman Aktivitas: status tablet, kuesioner, dan PVT per meja" width="800"/>
</div>

<div align="center">
  <img src="./docs/images/detail-shift.png" alt="Detail shift dengan tombol Ekspor Excel dan Manifest JSON" width="800"/>
</div>

<div align="center">
<table>
  <tr>
    <td align="center" width="50%">
      <img src="./docs/images/tablet-sp7.png" alt="Tablet meja: form SP-7" width="400"/><br/>
      <b>Tablet meja</b> · form SP-7
    </td>
    <td align="center" width="50%">
      <img src="./docs/images/pvt-tes.png" alt="PVT: stimulus angka" width="400"/><br/>
      <b>PVT-B</b> · stimulus tes
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="./docs/images/login.png" alt="Halaman login admin" width="400"/><br/>
      <b>Login admin</b>
    </td>
  </tr>
</table>
</div>

| Halaman admin | Isi |
|---|---|
| **Rekaman** (`/admin`) | Ringkasan shift dan tombol aksi; per meja: pilihan kamera, live view, meter mic, bitrate, resolusi, dan FPS |
| **Aktivitas** | Status tablet, kuesioner per operator, PVT shift 24 jam terakhir, event log |
| **Pelabelan Mata** | Status proses, kalibrasi mata, PERCLOS dan label (tersembunyi secara bawaan) |
| **Sistem** | Status API dan database, jam server, mode, penyimpanan, grafik FPS/CPU/RAM 1 jam, status MediaMTX |
| **Atur Shift** | Buat shift, daftar dan detail shift, ekspor |
| **Partisipan** | Buat dan lihat ID partisipan |
| **Kuisioner dan PVT** | Tautan tablet per meja (QR) dan kode akses PVT |

---

## 🧰 Tech Stack

<div align="center">
<table>
  <tr>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/python" width="44" alt="Python"/><br/><sub><b>Python</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/fastapi" width="44" alt="FastAPI"/><br/><sub><b>FastAPI</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/sqlalchemy" width="44" alt="SQLAlchemy"/><br/><sub><b>SQLAlchemy</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/sqlite" width="44" alt="SQLite"/><br/><sub><b>SQLite</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/pytest" width="44" alt="pytest"/><br/><sub><b>pytest</b></sub></td>
  </tr>
  <tr>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/react" width="44" alt="React"/><br/><sub><b>React</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/typescript" width="44" alt="TypeScript"/><br/><sub><b>TypeScript</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/vite" width="44" alt="Vite"/><br/><sub><b>Vite</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/tailwindcss" width="44" alt="Tailwind CSS"/><br/><sub><b>Tailwind CSS</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/javascript" width="44" alt="JavaScript"/><br/><sub><b>JavaScript</b></sub></td>
  </tr>
  <tr>
    <td align="center" width="110"><img src="https://github.com/bluenviron.png?size=88" width="44" alt="MediaMTX"/><br/><sub><b>MediaMTX</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/ffmpeg" width="44" alt="FFmpeg"/><br/><sub><b>FFmpeg</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/webrtc" width="44" alt="WebRTC"/><br/><sub><b>WebRTC</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/caddy" width="44" alt="Caddy"/><br/><sub><b>Caddy</b></sub></td>
    <td align="center" width="110"><img src="https://cdn.simpleicons.org/fedora" width="44" alt="Fedora"/><br/><sub><b>Fedora</b></sub></td>
  </tr>
</table>
</div>

| Lapisan | Teknologi | Peran |
|---|---|---|
| Backend | FastAPI, Pydantic, SQLAlchemy 2.1, Alembic, SQLite | API, lifecycle shift, jadwal kuesioner, PVT, ekspor |
| Keamanan | Argon2id, itsdangerous | Sandi admin dan cookie sesi bertanda tangan |
| Video | FFmpeg, MediaMTX v1.21.3 | Encode H.264/Opus, rekaman fMP4, live view WHEP |
| Dashboard admin | React 19, TypeScript, Vite, Tailwind CSS 4, Radix Dialog, lucide | Kendali shift, live view, pemantauan |
| Tablet dan PVT | HTML, CSS, JavaScript murni | Ringan dan tanpa build |
| Server | Fedora, systemd, Caddy, chrony | Layanan, HTTPS, satu origin, jam akurat |
| Pengujian | pytest, Playwright | Tes backend dan screenshot semua layar |

---

## 🚀 Setup Guide

Prasyarat: **Python ≥ 3.12**, **Node.js ≥ 20.19**, dan **FFmpeg** dengan `libx264`. MediaMTX diunduh lewat skrip.

**1. Konfigurasi**

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # isi ke ATC_SECRET_KEY
```

Data disimpan di `./var` (diabaikan oleh git).

**2. MediaMTX dengan kamera virtual**

```bash
python tools/fetch_mediamtx.py                                  # unduh ke bin/, SHA-256 dicek
bin/mediamtx/v1.21.3/mediamtx.exe deploy/mediamtx.dev.yml       # jalankan dari akar repo
```

- Tiap meja mendapat kamera virtual FFmpeg (`testsrc2` dengan nama meja, jam, dan nomor frame).
- MediaMTX menanyakan izin dan mengirim hook ke FastAPI di `127.0.0.1:8000`. Apabila FastAPI belum berjalan, publish dicoba ulang secara otomatis.
- Live view memakai UDP 8189. Izinkan `mediamtx.exe` hanya di jaringan privat.

**Kamera sungguhan (bawaan laptop atau USB) di Windows**, sebagai pengganti kamera virtual:

1. Pasang FFmpeg (`winget install Gyan.FFmpeg`), atau isi `ATC_FFMPEG_BIN` di `.env` dengan lokasinya.
2. Jalankan MediaMTX dengan `deploy/mediamtx.windows.yml` (dari akar repo, setelah `server/.venv` dibuat).
3. Dashboard → **Rekaman**: pilih kamera dan mikrofon tiap meja, lalu **Simpan**. Perlu izin kamera dan mikrofon untuk aplikasi desktop di *Settings → Privacy & security* Windows.

Satu kamera hanya bisa dipakai satu meja; dengan satu kamera, Mulai shift ditolak karena kedua meja wajib punya kamera wajah.

**3. Backend**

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
- `set-admin-password` juga dipakai untuk mengganti sandi; seluruh sesi login sebelumnya menjadi tidak berlaku.
- Dokumentasi API: <http://127.0.0.1:8000/api/docs>.

**4. Frontend**

```bash
cd web
npm install
npm run dev
```

Dashboard tersedia di <http://127.0.0.1:5173/admin>. Vite meneruskan `/api` ke FastAPI dan `/live` ke MediaMTX.

Halaman tablet (`/p/`) dan PVT (`/pvt/`) dilayani FastAPI. Di laptop, buka keduanya di browser yang sama karena server hanya terikat ke `127.0.0.1`.

Pemasangan di server: [`docs/deploy_fedora.md`](docs/deploy_fedora.md).

---

## 🗓️ Alur Kerja Pengambilan Data

1. **Partisipan:** buat ID partisipan. Catatan dipakai sebagai nama tampilan; jangan gunakan nama asli.
2. **Atur Shift:** buat shift dan pilih operator sesi 1 untuk tiap meja.
3. **Kuisioner dan PVT:**
   - **Buat tautan** per meja, lalu pindai QR dengan tablet meja itu. Setelah itu, tablet cukup membuka `…/p/`.
   - **Buat kode PVT**, buka `…/pvt/` di perangkat mana pun, lalu masukkan kodenya.
4. **PVT awal:** dikerjakan selama shift belum dimulai.
5. **Mulai shift** (halaman Rekaman): semua kamera merekam. Sesi 1 dimulai saat segmen pertama tiba, lalu tablet menampilkan kuesioner baseline.
6. **Ganti ke sesi N:** tekan saat kedua operator bertukar meja. Subjek ditukar dan rekaman dipotong di titik itu. Jumlah sesi tidak dibatasi.
7. **Hentikan shift:** manual, atau otomatis setelah `ATC_SHIFT_MAX_HOURS` jam (default 8) sejak segmen pertama.
8. **PVT akhir:** dikerjakan setelah shift selesai.
9. **Ekspor:** Atur Shift → detail shift → **Ekspor Excel**. Simpan file .xlsx di folder rekaman shift agar kolom File membuka videonya.

Timer shift berjalan di server, sehingga browser admin dapat ditutup.

---

## 📦 Data yang Dihasilkan

Folder rekaman setelah shift selesai:

```
recordings/<tanggal>_<label>/
├── manifest.json                                   shift, penugasan per sesi, semua segmen, event log
├── <tanggal>_<label>.xlsx                          hasil Ekspor Excel (disimpan manual di sini)
├── Sesi1/Meja1/Wajah/meja1_<tanggal>_segmen1.mp4
├── Sesi1/Meja1/Atas/meja1_atas_<tanggal>_segmen1.mp4
└── Sesi2/…
```

Isi Ekspor Excel (satu sheet per tabel, waktu WIB dengan milidetik):

| Sheet | Satu baris per | Kolom |
|---|---|---|
| Video | file video | Sesi, Meja, Kamera, ID Subjek, Nama, Mulai, Selesai, Durasi (s), File |
| Sesi | operator per sesi | Sesi, Meja, ID Subjek, Nama, Mulai, Selesai, Durasi (s) |
| Kuesioner | form | Sesi, Meja, ID Subjek, Nama, Jenis, Jadwal, Tersimpan, SP-7, (KSS), Status |
| PVT | percobaan | ID Subjek, Nama, Fase, Mulai, Selesai, Median RT (ms), Lapse, False Start, Skor (%), Status |
| PVT_Stimulus | stimulus tes yang diterima | ID Subjek, Fase, No, Onset (ms), RT (ms), Hasil |

---

## 📁 Struktur Folder

```
atc-data-collection/
├── server/                  FastAPI: API, lifecycle shift, integrasi MediaMTX, kuesioner, PVT, ekspor
│   ├── app/
│   │   ├── routers/         Endpoint HTTP per area
│   │   └── services/        Logika: lifecycle, penataan folder, jadwal kuesioner, PVT, metrik, ekspor
│   ├── alembic/             Migrasi skema database
│   └── tests/               pytest
├── web/
│   ├── src/                 Dashboard admin (React + Vite + Tailwind), dilayani di /admin
│   ├── participant/         Halaman tablet SP-7/KSS, dilayani di /p/
│   ├── pvt/                 Halaman PVT-B, dilayani di /pvt/
│   └── shared/              Kode, gaya, dan font bersama tablet dan PVT
├── deploy/                  MediaMTX, Caddy, systemd, dan skrip pemasangan/update server
├── tools/                   Pengunduh MediaMTX, uji lapangan, screenshot UI
└── docs/                    Arsitektur, deploy, checklist pengujian, gambar README
```

README per folder: [`server/`](server/README.md) · [`web/`](web/README.md) · [`web/participant/`](web/participant/README.md) · [`web/pvt/`](web/pvt/README.md) · [`web/shared/`](web/shared/README.md) · [`web/shared/fonts/`](web/shared/fonts/README.md) · [`deploy/`](deploy/README.md) · [`tools/`](tools/README.md)

---

## 🧪 Mode Uji dan Pengujian

`ATC_TEST_MODE=true` di `.env` mengaktifkan opsi durasi singkat. Data dari shift seperti ini diberi label **MODE UJI**.

- Form buat shift menampilkan durasi sesi acuan dan batas shift.
- Interval kuesioner dapat dipercepat melalui API, mis. `"questionnaire_intervals": {"period_seconds": 20, "reminder_interval_seconds": 5, "close_grace_seconds": 10}`.
- `ATC_PVT_TEST_DURATION_S=15` mempersingkat PVT.

```bash
cd server && python -m pytest
cd web && npm run build          # typecheck + build ke web/dist
```

Screenshot semua layar dengan cek tanpa-scroll dan target sentuh (dev server lengkap harus berjalan dengan `ATC_TEST_MODE=true`):

```bash
ATC_ADMIN_TOKEN=<cookie admin> node tools/ux/screens.mjs <folder>
```

---

## 📚 Dokumentasi

| Dokumen | Isi |
|---|---|
| [`docs/menjalankan_end_to_end.md`](docs/menjalankan_end_to_end.md) | Menjalankan di laptop Windows: pemasangan, 4 terminal, alur pengambilan data, masalah umum |
| [`docs/arsitektur_data_collection.md`](docs/arsitektur_data_collection.md) | Komponen, lifecycle shift, rekaman, waktu, data |
| [`docs/arsitektur_kuesioner.md`](docs/arsitektur_kuesioner.md) | Aturan jadwal SP-7/KSS, PVT, ekspor |
| [`docs/pelabelan_mata.md`](docs/pelabelan_mata.md) | Pelabelan PERCLOS + SP-7: pemasangan, kalibrasi, parameter, hitung ulang, uji, keterbatasan |
| [`docs/deploy_fedora.md`](docs/deploy_fedora.md) | Pemasangan dan update di server |
| [`docs/testing_checklist_video_collection.md`](docs/testing_checklist_video_collection.md) | Checklist pengujian sebelum pengambilan data |

---
