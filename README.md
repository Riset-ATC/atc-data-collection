# questionnaire — Service Kuesioner KSS / SP-7 (Pilot)

Service lokal untuk mengumpulkan **KSS (1–9, kantuk)** dan **SP-7 Samn-Perelli (1–7, kelelahan subjektif)** dari dua operator ATC anonim per sesi penelitian. Service ini berjalan **berdampingan** dengan perekam video `../pilot/` (Electron + FFmpeg) dan **tidak mengubahnya**.

> **RESEARCH PILOT, bukan produksi.** Kuesioner ini tidak mendiagnosis kondisi operator dan tidak menentukan kelayakan bertugas. **PVT bukan bagian dari sistem ini** (DEC-21): hasil PVT dari sistem terpisah hanya *diimpor* sebagai file.

## Isi

- [1. Yang dikerjakan service ini](#1-yang-dikerjakan-service-ini)
- [2. Struktur folder](#2-struktur-folder)
- [3. Setup dari awal](#3-setup-dari-awal)
- [4. Menjalankan](#4-menjalankan)
- [5. Alur penggunaan singkat](#5-alur-penggunaan-singkat)
- [6. Konfigurasi (`.env`)](#6-konfigurasi-env)
- [7. Tes](#7-tes)
- [8. Docker](#8-docker)
- [9. Aturan jadwal (ringkas)](#9-aturan-jadwal-ringkas)
- [10. Keamanan dan privasi](#10-keamanan-dan-privasi)
- [11. Batasan yang diketahui](#11-batasan-yang-diketahui)
- [12. Dokumen terkait](#12-dokumen-terkait)

## 1. Yang dikerjakan service ini

| Ya (tanggung jawab service ini) | Tidak (di luar service ini) |
|---|---|
| Membuat subjek anonim (`subject_id`), sesi, tablet (jumlah bebas), dan peserta di tiap tablet | Merekam video (tetap di `../pilot/`) |
| Scheduler KSS/SP-7: baseline, periode 15 menit, reminder 2 menit, penundaan, akhir sesi | Menjalankan tes PVT (sistem PVT terpisah, DEC-21) |
| Website peserta (HP/tablet) dan dashboard peneliti | Menyimpan nama asli atau data pribadi |
| Timestamp UTC, audit log, penyimpanan SQLite | Diagnosis fatigue atau keputusan kelayakan bertugas |
| Mengimpor hasil PVT dari file `pvt-result.v1` | Perekaman audio |
| Durasi sesi (default 60 menit) dengan tutup otomatis, kode shift | Menyalakan atau mengatur kamera (tetap dari Electron `pilot/`) |
| Mengekspor JSON/CSV, mendeteksi dan menautkan run rekaman ke sesi (hanya membaca `pilot/`) | |

Service ini **tanpa dependency npm**: HTTP memakai `node:http`, database `node:sqlite`, tes `node:test` (alasan: `.agents/rule.md` R14.5, lihat `../docs/adr/0002-*`). Tidak ada `npm install`.

## 2. Struktur folder

```text
questionnaire/
├── README.md             ← file ini
├── package.json          skrip npm (start, test, e2e, pvt:import, recording:link)
├── .env.example          contoh konfigurasi → salin menjadi .env
├── .gitignore            data/, .env, test-output/, *.sqlite*, node_modules/
├── Dockerfile            image service (node:24-slim)
├── .dockerignore
├── migrations/           skema database SQLite (SQL)             → migrations/README.md
├── src/                  backend: server HTTP, router, config, DB → src/README.md
│   └── services/         logika bisnis (sesi, scheduler, PVT, …)  → src/services/README.md
├── web/                  frontend statis tanpa build              → web/README.md
│   ├── participant/      website peserta (HP/tablet)
│   ├── researcher/       dashboard peneliti (Monitoring, Peserta, Tablet, Shift)
│   ├── pvt/              sistem PVT (DEC-27): nama peserta, PVT sebelum/sesudah shift, simulasi
│   └── shared/           kode dan label bersama
├── scripts/              CLI dan tes end-to-end                   → scripts/README.md
├── tests/                tes otomatis (fake clock)                → tests/README.md
│   └── fixtures/         data contoh untuk tes                    → tests/fixtures/README.md
├── data/                 (dibuat otomatis; DI-GITIGNORE) database SQLite
└── test-output/          (dibuat oleh e2e; DI-GITIGNORE) contoh ekspor
```

Compose ada di root repo (`../docker-compose.yml`), dan dokumentasi desain di `../docs/questionnaire/`.

## 3. Setup dari awal

### Prasyarat

| Kebutuhan | Keterangan |
|---|---|
| **Node.js ≥ 22.13** | Disarankan ≥ 24.15 (`node:sqlite` berstatus *release candidate*). Diuji pada v26.13.1 (Windows 11). Cek: `node --version` |
| Git | Pekerjaan ada di branch `test-questionnaire` |
| Browser modern | Chrome/Edge/Firefox/Safari untuk website peserta dan dashboard |
| Docker (opsional) | Docker Desktop atau Engine + Compose v2.24+ |

### Langkah

```bash
# 1. Masuk ke folder service (dari root repo)
cd questionnaire

# 2. Pastikan branch benar
git branch --show-current          # harus: test-questionnaire

# 3. Buat file konfigurasi
cp .env.example .env               # PowerShell: Copy-Item .env.example .env

# 4. Buat kunci peneliti (acak, ≥ 24 karakter) lalu tempel ke RESEARCHER_API_KEY di .env
node -e "console.log(require('crypto').randomBytes(24).toString('base64url'))"
```

Tidak ada `npm install`. Buka `.env`, isi `RESEARCHER_API_KEY=<kunci tadi>`, dan simpan. **Jangan commit `.env`.**

## 4. Menjalankan

```bash
npm start
```

Server menulis alamat di konsol. Default `http://127.0.0.1:8787`.

| Halaman | Alamat |
|---|---|
| Dashboard peneliti | `http://127.0.0.1:8787/researcher/` (masuk dengan `RESEARCHER_API_KEY`) |
| Website peserta | tautan bertoken `http://127.0.0.1:8787/p/#t=<token>`, dibuat dari dashboard |
| Cek hidup | `http://127.0.0.1:8787/health` |

- Hentikan dengan `Ctrl+C`. Saat dijalankan lagi, scheduler memulihkan status dari database. Slot yang terlewat selama server mati dicatat `MISSED (not_offered_backend_offline)` tanpa menumpuk form.
- Perekaman video dijalankan terpisah (`cd ../pilot && npm start`). Kedua proses tidak saling bergantung.

### MODE UJI (interval dipercepat)

```bash
npm run start:test-mode
```

Mengizinkan interval periode/reminder/grace dipercepat **per sesi**. Sesi seperti itu diberi label **MODE UJI** di UI dan `test_mode=true` di ekspor, sehingga data uji tidak tercampur dengan data protokol. Tanpa mode ini, interval khusus ditolak (HTTP 403).

### Uji dengan dua browser (tanpa tablet)

1. Jalankan `npm run start:test-mode`.
2. Dashboard → buat sesi dengan "Pakai interval uji" dicentang (misalnya periode 60 dtk, reminder 10 dtk, grace 20 dtk).
3. Dashboard → halaman **Tablet**: tambah dua tablet dan taruh satu peserta di tiap tablet (tautan dibuat otomatis). Buka tautan Tablet 1 di satu browser dan tautan Tablet 2 di browser lain atau jendela private. Token disimpan per browser (`localStorage`), jadi dua tab di profil yang sama akan berbagi token.
4. Halaman **Sesi** → buat sesi dan **Mulai**. Isi baseline Tablet 1, tunggu beberapa detik, lalu isi baseline Tablet 2. Jadwal keduanya akan berbeda.

### Tablet sungguhan

- Set `HOST=0.0.0.0` di `.env`.
- Hubungkan laptop dan tablet ke **Wi-Fi pilot yang terisolasi**.
- Buka dashboard lewat `http://<IP-laptop>:8787/researcher/` agar tautan peserta memakai IP tersebut.
- Jangan hubungkan ke jaringan atau perangkat operasional ATC. Belum ada HTTPS (lihat §10).

## 5. Alur penggunaan singkat

1. **Navbar atas** dashboard: **Monitoring** (halaman utama), **Peserta**, **Tablet**, **Shift**.
2. **Peserta:** halaman Peserta → "Buat subject_id". `subject_id` dipakai lagi untuk operator yang sama di sesi lain. Simpan pemetaan nama ↔ `subject_id` **di luar sistem ini**.
3. **Tablet** (alur: tablet kosong → tambahkan peserta → tautan otomatis):
   - halaman Tablet → **+ Tambah tablet**. Jumlahnya bebas (Tablet 1, Tablet 2, …), bisa ditambah dan dihapus;
   - pada tablet yang masih kosong, pilih peserta lalu **Tambahkan ke tablet**: **tautan tablet dibuat otomatis** (ditampilkan sekali). Buka tautan itu di tablet fisiknya, cukup sekali;
   - **Hapus peserta dari tablet** mengosongkannya lagi; **Buat ulang tautan** bila hilang (yang lama dicabut).
4. **Shift:** halaman Shift → isi label, **jadwal mulai** (WIB, hanya penanda), dan **durasi tiap sesi** (default 60 menit) → **Buat shift**. Satu shift otomatis berisi **dua sesi**. Peserta tidak dipilih di sini.
5. **Mulai shift:** tombol **Mulai shift (sesi 1)** membaca semua tablet. **Bila ada tablet kosong, ditolak** dengan pesan "Tablet X belum ada pesertanya…"; bila semua terisi, sesi 1 dimulai dengan peserta = isi tablet. Baseline KSS + SP-7 tersedia; jadwal 15 menit per peserta berjalan setelah baseline-nya tersimpan. Hanya satu shift yang boleh berjalan.
6. **Peserta** mengisi di tablet masing-masing (tautan yang sama untuk semua sesi):
   - **Mulai Mengisi**: memilih satu jawaban per skala, lalu **Simpan jawaban**. Konfirmasi tersimpan datang dari server.
   - **Tunda karena tugas operasional**: menunda pengisian. Setelah 5 menit ditunda muncul **satu** pengingat halus; status tetap `DEFERRED` sampai peserta menekan "Saya siap mengisi sekarang" (atau slot 15 menit berikutnya tiba → `MISSED`).
   - **Pengingat**: banner halus pada due + 2, 4, 6 menit, dst. Tanpa popup dan tanpa suara.
7. **Akhir sesi** (otomatis saat durasi habis, atau **Akhiri** lebih awal): yang belum dimulai menjadi `MISSED`; yang sedang diisi boleh disimpan ≤ 5 menit (`submitted_after_session_end`).
8. **Sesi 2:** setelah sesi 1 berakhir, halaman Tablet → **Tukar peserta antar tablet**, pastikan operator sudah bertukar, lalu halaman Shift → **Mulai sesi 2**. Tablet yang sama langsung melayani orang yang baru, tanpa tautan baru.
9. **Akhir shift:** otomatis saat sesi 2 berakhir, atau lebih awal dengan **Akhiri shift**. **Semua tablet dikosongkan** dari peserta (tautan tablet tetap berlaku).
10. **Monitoring:** halaman utama menampilkan sesi yang sedang berjalan (atau pilih sesi lain), satu panel per tablet, status tablet online/offline, PVT, ekspor, rekaman video, dan audit.
11. **Impor PVT** (bila ada): Monitoring → "Integrasi PVT", atau `npm run pvt:import -- <file>`.
12. **Rekaman:** rekam dari aplikasi Electron seperti biasa. Run di `pilot/results/raw/` yang selesai dan > 50% waktunya di dalam sesi **ditautkan otomatis** setelah sesi ditutup; run lain dapat dipilih dengan tombol **Tautkan** di kartu "Rekaman video". Untuk run dari laptop lain: `npm run recording:link -- --session <S-…> --run-dir <folder run>`.
13. **Ekspor:** Monitoring → JSON lengkap atau CSV per tabel.
14. **Hapus (opsional, permanen):** tombol **Hapus** pada peserta (halaman Peserta) dan sesi (halaman Sesi); konfirmasi dengan mengetik ID. Ekspor dulu bila datanya masih diperlukan (DEC-24).

Waktu disimpan sebagai **UTC ISO 8601** dan ditampilkan dalam **WIB** di UI.

### PVT (DEC-27)

1. Dashboard → halaman **Tablet** → kartu **Akses PVT** → **Buat kode PVT**. Di perangkat APA PUN (tablet anggota peneliti, laptop, HP) buka `http://<IP-laptop>:8787/pvt/` lalu masukkan kode itu. Banyak perangkat boleh dipakai bersamaan; **Ganti kode PVT** mengeluarkan semua perangkat (DEC-28).
2. Di perangkat PVT, halaman awal menampilkan **shift yang terdaftar** (atau "Belum ada shift yang terdaftar"). Pilih shift, lalu operator menekan tombol **nama**-nya (catatan subjek; gunakan alias/inisial). ATC terdaftar untuk shift yang belum dimulai = peserta yang sedang ada di tablet.
3. **PVT sebelum shift dimulai** hanya aktif selama shift **belum dimulai**; **PVT sesudah shift selesai** hanya aktif setelah shift **diakhiri** (DEC-30). Lalu instruksi → tes **PVT-B** 3 menit (ISI 1–4 dtk, lapse ≥ 355 ms; DEC-29).
4. **Simulasi PVT** di dashboard PVT untuk latihan 30 dtk (tidak disimpan).
5. Hasil tersimpan di `pvt_results`/`pvt_trials` (per shift + subjek + fase); status sebelum/sesudah tampil di halaman Shift dan panel Monitoring, dan ikut ekspor `pvt_results`/`pvt_trials` sesi-sesi shift itu.

Rincian protokol dan pengukuran: `web/pvt/README.md` dan `../docs/adr/0003-shift-dan-pvt-di-server-yang-sama.md`.

## 6. Konfigurasi (`.env`)

| Variabel | Default | Fungsi |
|---|---|---|
| `RESEARCHER_API_KEY` | *(wajib)* | Kunci dashboard peneliti, minimal 24 karakter. Server menolak start bila kosong atau pendek |
| `HOST` | `127.0.0.1` | `0.0.0.0` agar bisa diakses tablet |
| `PORT` | `8787` | Port HTTP |
| `DB_PATH` | `data/questionnaire.sqlite` | Lokasi database (relatif ke folder ini) |
| `TOKEN_TTL_HOURS` | `24` | Masa berlaku token peserta |
| `QUESTIONNAIRE_TEST_MODE` | `0` | `1` = MODE UJI (sama dengan flag `--test-mode`) |
| `TICK_MS` | `1000` | Frekuensi scheduler memeriksa jadwal (milidetik); jarang perlu diubah |
| `STATION_TOKEN_TTL_HOURS` | `168` | Masa berlaku tautan tablet (lintas sesi) |
| `PVT_TEST_DURATION_SECONDS` | *(kosong)* | Hanya MODE UJI: durasi tes PVT dipersingkat (5..600 dtk); protokol diberi label `pvt-web-TEST` |
| `PILOT_RESULTS_DIR` | `../pilot/results/raw` | Folder run perekaman yang **hanya dibaca** untuk deteksi/tautan rekaman otomatis |

## 7. Tes

```bash
npm test        # 84 tes unit/integrasi
npm run ui      # tes tampilan dashboard di Chrome/Edge headless (lihat scripts/README.md), fake clock (tidak menunggu 15 menit sungguhan)
npm run e2e     # server sungguhan, interval dipercepat, dua peserta, PVT via CLI, ekspor, restart (~20 dtk)
```

`npm run e2e` memakai database sementara dan menulis contoh ekspor ke `test-output/`. Rincian: `tests/README.md` dan `scripts/README.md`.

## 8. Docker

Dari **root repo**:

```bash
# isi questionnaire/.env (RESEARCHER_API_KEY) dulu
docker compose up --build
```

- Hanya service kuesioner yang di-containerize. **Electron/FFmpeg tetap di host** (DirectShow, PowerShell, `taskkill`).
- Data di named volume `questionnaire-data`. Salin DB keluar: `docker compose cp questionnaire:/data/questionnaire.sqlite ./backup.sqlite`.
- Port default `127.0.0.1:8787`. Untuk tablet, ubah mapping di `docker-compose.yml` menjadi `"8787:8787"`.
- Impor PVT di Docker lewat unggah dashboard, atau `docker compose exec questionnaire node scripts/import-pvt.js /tmp/file.jsonl`.
- **Image belum pernah dibangun/diuji** (Docker daemon mati saat implementasi); hanya `docker compose config` yang tervalidasi.

## 9. Aturan jadwal (ringkas)

| Aturan | Nilai |
|---|---|
| Periode KSS/SP-7 | tiap **15 menit**, fixed terhadap `schedule_anchor_at = max(mulai sesi, submit baseline)` per peserta |
| Reminder terlambat-mulai | `due + 2, +4, +6 menit` … selama belum menekan Mulai |
| Pengingat penundaan (DEC-22) | **satu** pengingat halus pada `deferred_at + 5 menit`; status tetap `DEFERRED` |
| Maksimal assessment aktif | satu per peserta; slot lama → `MISSED (superseded_by_next_slot)`; saat `IN_PROGRESS` slot baru → `MISSED (overlap_with_in_progress)` |
| Durasi sesi (DEC-23) | default 60 menit, diatur per sesi (5–720); **ditutup otomatis** pada `mulai + durasi`; jadwal pada/setelah batas tidak ditawarkan |
| Grace akhir sesi | 5 menit untuk yang sudah `IN_PROGRESS`; setelah itu `INCOMPLETE` |
| Reminder | banner teks di halaman peserta; **tanpa popup dan tanpa suara** |

Sumber lengkap: `../CLAUDE.md` §4 dan `../.agents/decisions.md`. Interval ini aturan protokol; jangan diubah kecuali lewat keputusan baru.

## 10. Keamanan dan privasi

- **Peneliti:** satu kunci bersama (`RESEARCHER_API_KEY`) sebagai `Authorization: Bearer`; disimpan di `sessionStorage` tab dashboard.
- **Peserta:** token acak terikat ke satu `session_participant_id`; hanya hash SHA-256 yang disimpan di DB. Request peserta tidak membawa ID, sehingga peserta A tidak dapat mengakses data B.
- **Tanpa PII:** tidak ada nama atau data pribadi di database; catatan subjek dan label sesi divalidasi sebagai teks pendek.
- **Website peserta** hanya melayani `web/participant` dan `web/shared`; folder rekaman, DB, dan kode tidak terjangkau (diuji, termasuk path traversal).
- **Header dan batas:** CSP `default-src 'self'`, `nosniff`, `no-referrer`, `frame-ancestors 'none'`; rate limit per IP; batas body 64 KB (impor PVT 5 MB).
- **Tidak boleh di-commit:** `.env`, `data/`, `*.sqlite*`, `test-output/`, `recordings/`, `results/raw/`.
- **Belum ada:** HTTPS dan autentikasi per peneliti. Sebelum uji dengan data penelitian di perangkat nyata, tambahkan reverse proxy TLS dan pastikan izin pihak ATC/bandara.

## 11. Batasan yang diketahui

- Label KSS/SP-7 bahasa Indonesia (`web/shared/instruments.js`) adalah **terjemahan kerja** dan wajib diverifikasi peneliti.
- Skema `pvt-result.v1` masih **draft** dan perlu ditinjau tim PVT.
- `submitted_at_utc` adalah waktu server menyimpan, bukan waktu layar disentuh. Jam perangkat (`client_*`) hanya metadata dan tidak tepercaya.
- `displayed_ack_at_utc` hanya membuktikan banner dirender, bukan dibaca. Tablet yang tidur atau offline tidak menerima apa pun.
- Status *online* dari heartbeat polling (permintaan terakhir dalam 30 detik).
- Tutup otomatis terjadi pada tick scheduler berikutnya (±1 detik setelah batas). Bila server mati melewati batas waktu, sesi ditutup saat server hidup lagi (`ended_at_utc` = waktu penutupan sebenarnya, `planned_end_at_utc` tetap tercatat).
- Deteksi rekaman hanya untuk folder `pilot/` di laptop yang sama dengan server. `clock_note=local_results_dir` mengasumsikan jam sama; bila folder disalin dari laptop lain, jam bisa berbeda.
- Belum diuji: UI di browser sungguhan, Linux, image Docker, deteksi rekaman pada run pilot nyata (Electron belum bisa dijalankan di laptop pengembang).

## 12. Dokumen terkait

- `../README-questionnaire.md`: README ringkas di root repo
- `../docs/questionnaire/implementation-plan.md`: rancangan, status tahap, hasil tes, hal terbuka
- `../docs/questionnaire/pvt-integration-contract.md` dan `../docs/questionnaire/schemas/pvt-result.v1.schema.json`: kontrak impor PVT
- `../docs/adr/0001-*`, `../docs/adr/0002-*`: keputusan arsitektur
- `../.agents/decisions.md`: DEC-19 sampai DEC-27; ADR-0003 (shift dan PVT)
- `../CLAUDE.md`: aturan dan spesifikasi proyek
