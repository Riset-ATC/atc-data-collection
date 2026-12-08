# Arsitektur

Platform ini merekam video operator ATC dan mengumpulkan kuesioner serta PVT dalam satu server. Semua waktu memakai jam server. Aturan kuesioner dan PVT ada di [`arsitektur_kuesioner.md`](arsitektur_kuesioner.md).

## 1. Komponen

```mermaid
flowchart LR
  subgraph Meja[Meja operator]
    CW[Kamera wajah + mic]
    CA[Kamera atas]
    TB[Tablet]
  end

  subgraph SRV[Server Fedora]
    FF[FFmpeg per kamera]
    MTX[MediaMTX v1.21.3]
    REC[(Rekaman fMP4)]
    API[FastAPI]
    DB[(SQLite)]
    RP[Caddy]
  end

  CW -->|USB / v4l2| FF
  CA -->|USB / v4l2| FF
  FF -->|RTSP 127.0.0.1| MTX
  MTX --> REC
  MTX -->|auth + hook| API
  API -->|Control API| MTX
  API --> DB

  Admin[Laptop admin] -->|HTTPS| RP
  TB -->|HTTP| RP
  RP -->|/api, /p/, /pvt/| API
  RP -->|/live WHEP| MTX
  Admin -.->|WebRTC UDP 8189| MTX
```

| Komponen | Tugas |
|---|---|
| FFmpeg (`deploy/atc-camera.sh`) | Membaca kamera, encode H.264 (dan Opus untuk mic kamera wajah), publish RTSP ke MediaMTX. Dijalankan dan di-restart MediaMTX (`runOnInit`) |
| MediaMTX | Merekam fMP4 bersegmen, menyajikan WHEP untuk live view, memanggil auth dan hook FastAPI |
| FastAPI + SQLite | Akun admin, partisipan, shift, lifecycle rekaman, kuesioner, PVT, event log, ekspor. Satu worker |
| Caddy | Satu origin: `/admin`, `/api`, `/p/`, `/pvt/`, `/live` |
| chrony | Menjaga jam server |
| `atc-labeler` (opsional) | Membaca RTSP kamera wajah, menghitung PERCLOS, dan memasangkannya dengan SP-7. Terpisah dari jalur rekaman: [`pelabelan_mata.md`](pelabelan_mata.md) |
| Dashboard admin (React) | Kendali shift, live view, pemantauan, ekspor |
| Halaman tablet dan PVT | HTML/JS statis yang memanggil `/api/participant/*` dan `/api/pvt/*` |

Rekaman tidak bergantung pada WiFi. WiFi hanya dipakai live view, tablet, dan PVT.

## 2. Kamera

- Tiap meja punya dua path MediaMTX:
  - `meja1` (kamera wajah, wajib, dengan mic);
  - `meja1_atas` (kamera atas, opsional, tanpa audio).
- `ATC_TOP_CAMERAS=false` mematikan kamera atas.
- Perangkat dipilih di dashboard (halaman Rekaman) dari daftar `/dev/v4l/by-path`. Port USB menentukan identitas kamera, jadi beri label pada port fisiknya.
- Mode di `/etc/atc/cameras.env`: MJPEG 1280×720 30 fps, H.264 4000k, `-g 30`, tanpa B-frame (WebRTC tidak menerima B-frame).
- Mic kamera wajah direkam ke file video yang sama (Opus mono 48 kHz 64k). Bila mic tidak ada atau gagal dibuka, kamera merekam video saja. Live view tetap bisu; dashboard hanya menampilkan level mic.
- Maksimal dua kamera per controller USB 2.0.
- FPS bergantung pada cahaya: auto-exposure di ruang redup menurunkan FPS. Cek di kondisi cahaya lokasi.

Hasil benchmark dua kamera, 720p30:
- FPS terekam 30,00;
- CPU server rata-rata 6,6%, atau ±43% satu core per kamera.

## 3. Lifecycle shift

```mermaid
stateDiagram-v2
  [*] --> prepared: buat shift
  prepared --> recording: Mulai shift
  recording --> recording: Ganti sesi
  recording --> stopping: Hentikan / auto-stop
  stopping --> finalized: segmen terakhir masuk + manifest ditulis
  prepared --> cancelled: Batalkan
  stopping --> error: segmen terakhir tidak tuntas
```

**Mulai shift**
1. Cek: semua kamera wajah tersedia, sisa disk ≥ `ATC_MIN_FREE_DISK_GB`, dan tidak ada shift lain yang merekam.
2. PATCH tiap kamera: `record: true`, `recordPath = <recordings>/<shift_id>/%path_%Y-%m-%d_%H-%M-%S-%f_%z`.
3. Bila satu kamera wajah gagal, semua dihentikan dan shift kembali `prepared` dengan pesan error. Kamera atas yang gagal hanya dicatat.
4. Hook segmen pertama kamera wajah menetapkan awal sesi 1 dan `auto_stop_at` (segmen pertama + `ATC_SHIFT_MAX_HOURS`). Bila hook tidak datang dalam 30 detik, jadwal diambil dari segmen paling awal di database atau dari waktu Start.

**Ganti sesi** (`POST /api/admin/shifts/{id}/next-session`, body `{expected_seq}`)
- Penugasan sesi `k` ditutup dan sesi `k+1` dibuka dengan subjek bertukar meja, pada waktu klik.
- Rekaman semua kamera dipotong (`record: false` lalu `true`), sehingga file sesi baru mulai dari segmen1. Jedanya ±0,3 detik.
- Klik ganda aman: bila sesi sudah `expected_seq + 1`, permintaan dianggap selesai. Nilai lain ditolak 409.
- Tablet melayani operator baru pada polling berikutnya. Form yang sedang diisi operator lama menjadi `INCOMPLETE` setelah 5 menit.
- Setelah `ATC_SESSION_MIN` menit, dashboard hanya memberi tanda; tidak ada pergantian otomatis.

**Hentikan**
1. PATCH `record: false` untuk semua kamera, lalu status menjadi `stopping`.
2. Tunggu hook segmen terakhir, paling lama 60 detik. Segmen yang hook-nya tidak datang ditutup dari data disk.
3. Tulis `manifest.json`, rapikan folder, lalu status menjadi `finalized`. Bila file hilang atau MediaMTX tidak bisa dipastikan berhenti, status menjadi `error`.

Stop manual dan auto-stop memakai prosedur yang sama. `stop_reason` mencatat `manual`, `auto_duration`, atau `error`.

**Pemulihan**
- Loop server berjalan tiap detik dan membaca jadwal dari database, jadi timer tetap jalan setelah FastAPI restart.
- Aksi yang terlewat dijalankan segera dengan waktu efektif = waktu terjadwal.
- Tiap 5 detik server mengecek MediaMTX masih merekam. Bila `record` kembali `false` (MediaMTX restart), PATCH diulang dan dicatat sebagai `recording_resumed`.

## 4. Rekaman di disk

Selama merekam, file ditulis ke `<recordings>/<shift_id>/`. Nama folder ini dipakai hook untuk mengenali shift. Setelah `finalized`, file dipindah (rename, isi tidak berubah) ke:

```
<recordings>/<tanggal>_<label>/
├── manifest.json
├── Sesi1/
│   ├── Meja1/Wajah/meja1_<tanggal>_segmen1.mp4
│   ├── Meja1/Atas/meja1_atas_<tanggal>_segmen1.mp4
│   └── Meja2/…
└── Sesi2/…
```

- Segmen 15 menit (`recordSegmentDuration`), part 1 detik. Saat listrik mati, paling banyak ±1 detik hilang.
- Segmen masuk ke folder sesi tempat ia mulai, dengan toleransi 5 detik.
- Nama folder diambil dari tanggal mulai (WIB) dan label shift. Bila sudah dipakai, ditambah `_2`.
- File yang gagal dipindah tetap di folder ID shift dan dicatat di event `recording_organized`.
- `python -m app.cli organize-recordings` merapikan ulang shift lama (idempoten).
- `recordDeleteAfter: 0s`: rekaman tidak pernah dihapus otomatis.

`manifest.json` berisi shift, penugasan subjek per meja per sesi beserta waktunya, daftar segmen dengan `file_start_at`, dan event. Dataset bisa dipahami tanpa database.

## 5. Waktu

- Jam server (chrony) menjadi acuan video, kuesioner, PVT, dan event. Database menyimpan UTC; tampilan memakai `ATC_DISPLAY_TZ`.
- Waktu mulai segmen dibaca dari nama file. `%z` wajib ada di `recordPath`, karena tanpa zona waktu `file_start_at` tidak disimpan.
- Waktu frame = waktu mulai segmen + PTS frame. Selisih capture–encode (τ) belum diukur.
- Kuesioner memakai waktu server saat jawaban disimpan. Jam tablet hanya metadata.
- PVT mengukur RT dengan jam perangkat. Server menghitung ulang klasifikasinya.

## 6. Data

| Tabel | Isi |
|---|---|
| `admin_account` | Satu akun bersama (hash Argon2id) |
| `subjects` | `SUB-XXXXXX` dan catatan non-PII |
| `stations` | Daftar meja dari `ATC_STATIONS` |
| `shifts` | Status, waktu start/segmen pertama/stop, `auto_stop_at`, `sessions_per_shift`, mode uji |
| `shift_assignments` | Subjek per meja per sesi (`seq`, `starts_at`, `ends_at`) |
| `recording_segments` | File per kamera: path, waktu mulai, durasi, ukuran, status |
| `session_events` | Event log: waktu server, sumber, meja, payload |
| Tabel kuesioner dan PVT | Lihat [`arsitektur_kuesioner.md`](arsitektur_kuesioner.md) |
| Tabel pelabelan mata | Konfigurasi berversi, kalibrasi EAR, window PERCLOS. Lihat [`pelabelan_mata.md`](pelabelan_mata.md) |

Aturan yang ditegakkan database atau service:
- maksimal satu shift `recording`/`stopping` (kolom `recording_lock` unik);
- satu subjek tidak boleh di dua meja pada sesi yang sama;
- satu subjek tidak boleh terdaftar di dua shift yang belum selesai;
- penugasan terkunci setelah shift merekam.

Skema diubah lewat Alembic (`server/alembic/versions`). Test memastikan hanya ada satu head.

## 7. API

| Kelompok | Endpoint |
|---|---|
| Publik | `GET /api/health`, `/api/time`, `/api/ui-config` |
| Login | `POST /api/auth/login`, `/logout`; `GET /api/auth/me` |
| Partisipan dan shift | `/api/admin/subjects`, `/api/admin/shifts`, `/shifts/{id}/start` · `/stop` · `/cancel` · `/next-session` · `/events` · `/segments` · `/manifest` |
| Pemantauan | `/api/admin/stations`, `/system`, `/metrics`, `/events`, `/live-token`, `/api/admin/cameras` |
| Pelabelan mata | `/api/admin/labeling/*`, `/shifts/{id}/labeling/refine` |
| Kuesioner dan PVT (admin) | `/api/admin/tablets`, `/stations/{meja}/tablet-link`, `/pvt-access`, `/shifts/{id}/questionnaire` · `/export.xlsx` |
| Tablet | `/api/participant/*` (token tablet per meja) |
| PVT | `/api/pvt/*` (token perangkat dari kode PVT) |
| Internal (loopback) | `/internal/mediamtx/auth`, `/internal/mediamtx/hooks/*`, `/internal/caddy/ask` |

Detail request dan respons: `/api/docs` di server yang berjalan.

## 8. MediaMTX

| Pengaturan | Nilai | Alasan |
|---|---|---|
| RTSP, API, WHEP | Hanya `127.0.0.1` | Diakses lewat FastAPI dan Caddy |
| `webrtcLocalUDPAddress` | `:8189` | Media live view ke laptop admin |
| `authMethod: http` | `/internal/mediamtx/auth` | Publish hanya dari loopback; baca (WHEP) dengan token admin berumur pendek |
| `record` | `no` | Dinyalakan per shift lewat PATCH |
| `recordFormat` | `fmp4` | Potongan yang sudah tertulis tetap bisa diputar walau listrik mati |
| `recordDeleteAfter` | `0s` | Bawaan MediaMTX menghapus rekaman setelah 1 hari |
| `moq`, `hls`, `rtmp`, `srt` | `no` | Tidak dipakai |

Perilaku Control API yang dipakai lifecycle:
- PATCH `record`/`recordPath` tidak me-restart path maupun FFmpeg, dan live view tidak terputus.
- PATCH tidak disimpan ke file konfigurasi. Setelah MediaMTX restart, `record` kembali `no`.
- `recordPath` wajib memuat `%path`.
- Mengubah field `runOn*` me-restart path, jadi lifecycle hanya mengubah `record` dan `recordPath`.
- File baru mulai di keyframe berikutnya (≤ 1 detik).
- `MTX_SEGMENT_DURATION` dikirim dalam detik desimal.

## 9. Keandalan

| Kejadian | Penanganan | Data hilang |
|---|---|---|
| FFmpeg berhenti / kamera tercabut | MediaMTX menyalakan ulang; jeda dicatat (`stream_unavailable`/`stream_available`) | Selama jeda |
| MediaMTX restart | systemd; PATCH ulang dalam 5 detik | ±1 part + waktu restart |
| FastAPI restart | systemd; jadwal dari database; rekaman tetap berjalan | Tidak ada pada video |
| WiFi putus | Rekaman tidak terpengaruh; tablet melanjutkan dari status server | Slot yang lewat tercatat `MISSED` |
| Disk hampir penuh | Start ditolak di bawah ambang | — |
| Listrik padam | Tidak ditangani (UPS disarankan) | Sejak padam |

## 10. Jaringan

- HTTPS (Caddy `tls internal`) untuk dashboard admin, login, API admin, dan live view. Root CA hanya dipasang di laptop admin.
- Tablet dan PVT lewat HTTP biasa (`/p/`, `/pvt/`, `/shared/`, `/api/participant/*`, `/api/pvt/*`), supaya tablet dan HP tidak perlu memasang CA.
- Caddy melayani alamat apa pun. Sertifikat dibuat saat alamat pertama kali dipakai, setelah FastAPI mengizinkannya.
- Port terbuka: 443/tcp, 80/tcp, 8189/udp.
- Yang perlu dicek di lokasi:
  - *client isolation* WiFi;
  - pemblokiran UDP;
  - IP tetap untuk server (tablet menyimpan akses per alamat).
