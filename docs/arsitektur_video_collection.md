# Arsitektur Platform ATC Data Collection

Label yang dipakai:

- **[Fakta]** — diverifikasi dari source code repo referensi (path:line) atau dokumentasi/konfigurasi resmi MediaMTX v1.21.3.
- **[Keputusan]** — ditetapkan oleh pemilik proyek.
- **[Usulan]** — rekomendasi analisis yang masih perlu disetujui atau diuji.

> **Revisi 2026-11-19 — model shift.** Berdasarkan diskusi tim 17/11 (`kejelasan kuisioner.md`) dan keputusan pemilik proyek 19/11, unit kerja berubah dari "1 sesi = 1 peserta × 1 meja" menjadi **shift**: **1 shift = 2 sesi × 60 menit**. Di menit 60, dua operator bertukar meja, dan server menukar subjek di kamera serta tablet secara otomatis tanpa menghentikan rekaman. Kode peserta `P01` diganti `subject_id`. Semua kendali dipusatkan di satu dashboard admin (FastAPI). Bagian yang terdampak: §1, §3, §5, §7, §8, §9, §13, §14, §16, §17, §18. Kode C1–C3 masih memakai model lama; penyesuaiannya dilakukan di C5 (migrasi `0002`).

> **Revisi 2026-11-24 — sesi fleksibel (menggantikan pergantian otomatis di menit 60).** **[Fakta]** Rekaman suara asli TWR1 (folder data ATC "TWR1 MD") menunjukkan pembicara berganti di detik **3440** (± menit 57) dan **6562** (± 52 menit kemudian): pergantian tidak tepat di menit 60, dan satu shift bisa lebih dari 2 sesi. **[Keputusan 24/11]**
> - Sesi berganti **hanya** saat peneliti menekan **Ganti sesi** di Monitor (satu klik, konfirmasi). Sesi `k` ditutup dan sesi `k+1` dimulai pada waktu server yang sama; **kedua operator bertukar meja** otomatis; rekaman tidak berhenti.
> - **Jumlah sesi tidak dibatasi.** Satu shift = dua operator yang sama (tidak ada ATC pengganti; skenario pengganti ditunda sampai dibahas dengan stakeholder).
> - **Setiap sesi** mulai dengan baseline KSS/SP-7 baru, lalu jadwal 15 menit dari baseline itu.
> - Tidak ada lagi masa pergantian otomatis, `swap_at`, maupun `ATC_HANDOVER_TIMEOUT_S`. `ATC_SESSION_MIN` hanya menjadi **ambang tanda** di Monitor ("sesi sudah ≥ N menit").
> - **Batas pengaman shift 8 jam** (`ATC_SHIFT_MAX_HOURS`): auto-stop = segmen pertama + batas; Stop manual tetap ada.
> - Migrasi `0005`. Bagian yang terdampak: §1, §5, §8, §14, §16, §17.3, §17.5, §17.6. Bila teks lain di dokumen ini menyebut "menit 60", "Pergantian selesai", atau "2 sesi", **catatan ini yang berlaku** (teks lama dibiarkan sebagai riwayat keputusan 19/11).

## 0. Konteks proyek

- **Riset:** deteksi *fatigue* (kelelahan) petugas Air Traffic Controller (ATC) dari indikator visual, seperti kedipan mata dan kantuk.
- **Tanggung jawab platform ini:** hanya pengambilan, pengiriman, dan penyimpanan video secara real-time sebagai **dataset**, dengan timestamp akurat untuk labeling. Model ML dikerjakan pihak lain.
- **Batas riset:** Technology Readiness Level (TRL) 5.
- **Prinsip penulisan:** jangan mengarang implementasi; bedakan fakta, keputusan, dan asumsi; setiap rekomendasi teknologi disertai alasan teknis.

---

## 1. Ruang lingkup dan keputusan

**[Keputusan]**

| Aspek | Nilai |
|---|---|
| Peserta | 2 operator ATC bersamaan; PC operator **tidak disentuh sama sekali** |
| Kamera | 2 × Obsbot Tiny 2, **dicolok USB langsung ke server** yang diletakkan dekat meja operator |
| Video | 480p **16:9**, ≥ 20 FPS, satu shift ±2 jam |
| Model kerja (rev. 19/11) | **1 shift = 2 sesi × 60 menit.** Sesi 1: operator A di meja 1, B di meja 2. Sesi 2: posisi ditukar (B di meja 1, A di meja 2). Shift berikutnya memakai operator lain |
| Perekaman | **FFmpeg membaca kamera langsung → MediaMTX** (rekam ke disk + live view) |
| Live view | Diperlukan: peneliti memantau kedua kamera dari laptop admin (WebRTC/WHEP) |
| Kontrol shift | **Satu dashboard admin** (rev. 19/11): buat subjek, buat shift (subjek A/B dan meja awalnya), **Start shift**. Start shift = kedua meja mulai merekam. Rekaman **berhenti otomatis 60 menit setelah sesi 2 dimulai** (kedua sesi 60 menit penuh; keputusan 19/11); peneliti tetap bisa menghentikan lebih awal kapan saja (§17.5) |
| Pergantian sesi (rev. 19/11) | Di menit 60 sesi 1 berakhir otomatis dan dimulai **masa pergantian operator** (serah terima). Sesi 2 dimulai saat peneliti menekan **"Pergantian selesai"**, atau otomatis setelah `ATC_HANDOVER_TIMEOUT_S` (default 2 menit). **Rekaman tidak pernah berhenti**; tiap meja tetap satu rekaman menerus selama shift. DB mencatat siapa duduk di meja mana dan kapan, termasuk lama pergantian (§5, §8). Auto-stop = awal sesi 2 + 60 menit, sehingga kedua sesi sama-sama 60 menit penuh dan total shift = 120 menit + lama pergantian |
| Peserta | Hanya memakai **tablet** (1 per meja, via browser) untuk kuesioner. **Tanpa login** (rev. 19/11): tablet dibuka sekali lewat tautan bertoken dari dashboard |
| Tablet (rev. 19/11) | **Tetap di meja**, tidak ikut operator pindah. Tablet melayani subjek yang sedang ditugaskan ke meja itu |
| ID subjek (rev. 19/11) | `subject_id` anonim (format `SUB-XXXXXX`, mengikuti branch kuesioner). Kode `P01` ditinggalkan. Pemetaan nama ↔ `subject_id` disimpan di luar sistem |
| Alur | Peneliti start shift dari dashboard admin → video kedua meja direkam + **KSS & SP7 tiap 15 menit** di tablet → menit 60 sesi 1 berakhir, masa pergantian operator, sesi 2 mulai saat peneliti klik "Pergantian selesai" (atau otomatis setelah 2 menit) → 60 menit setelah sesi 2 dimulai, stop otomatis (atau stop manual). Video **hanya** direkam selama shift |
| KSS | **[Fakta]** Kode branch kuesioner memakai skala **1–9** (KSS standar). Dokumen lama menulis 1–5; skala final perlu dikonfirmasi tim (§14) |
| SP7 | Samn-Perelli 7 poin, bersama KSS |
| PVT | Halaman web dalam repo ini, dikerjakan **di luar jam rekaman**: sebelum shift dimulai dan sesudah shift selesai. PVT akhir shift boleh memakai perangkat peneliti (mis. HP) karena tablet dipakai shift berikutnya. PVT tidak menentukan start/stop. Hasilnya terhubung ke video lewat `subject_id` + shift |
| Kepemilikan (rev. 19/11) | **Backend induk = FastAPI** (satu DB, satu login, satu deploy). **Seluruh sistem dikembangkan pemilik proyek di branch ini:** pipeline video, subjek, shift, dashboard admin, serta logika kuesioner/PVT yang dipindah dari Node. Kode branch `test-questionnaire` (dibuat anggota tim yang nantinya memegang model & labeling) menjadi **referensi**. Tujuannya agar kedua branch cocok saat di-merge ke `main`. **Yang disesuaikan ke video collection hanya sisi admin** (subjek, shift, pengelolaan tablet, start/stop, login, dashboard, tautan rekaman). **Semua yang berhubungan dengan tablet/PVT tetap mengikuti branch kuesioner**, baik tampilan maupun perilakunya (jadwal KSS/SP7, reminder, tunda, alur PVT). Arah utama tetap mengikuti dokumen ini serta referensi PLTU & multimodal (§18) |
| AI tracking Obsbot | **ON**, agar kamera mengikuti wajah operator |
| Audio | **Kemungkinan batal, belum final (19/11).** Bila jadi: dikerjakan anggota tim lain di branch terpisah (§13) |
| Repo | **Satu repo (monorepo, repo ini)**: server + web admin + web tablet |
| Jaringan | Laptop admin & tablet memakai **WiFi lokasi** |
| Stack | FastAPI + SQLite + React/Vite, **MediaMTX v1.21.3**, Caddy (HTTPS) |
| Backup lokal klien | Tidak ada; semua dimaksimalkan di server |
| Server | GEEKOM A5 (Ryzen 7 5825U, 16 GB, SSD 512 GB), Fedora |
| UI | **Ada** (dijalankan oleh tim peneliti), **Bahasa Indonesia** |
| Akun admin | **Satu akun bersama** untuk seluruh tim peneliti |
| Lingkungan pengembangan | Coding & uji di **Windows** dengan **kamera virtual**; deploy ke **Fedora** dengan kamera asli |
| Uji kamera | Pipeline sudah diuji user dengan kamera lain (berhasil). Hal khusus Obsbot Tiny 2 (§4) masih harus dicek |

Di luar scope (TRL 5): model ML, training, inferensi, dashboard prediksi.

### Fase pengerjaan **[Keputusan]**

| Fase | Isi | Status |
|---|---|---|
| **Fase 1 — fokus sekarang** | Pipeline video lengkap: capture kamera, rekam, live view admin, sesi & start/stop, event log, timestamp | Dikerjakan |
| Kuesioner & PVT | Halaman tablet (KSS, SP7) dan halaman PVT | Tampilan diambil dari branch `test-questionnaire`; backend dipindah ke FastAPI di branch ini (K1–K3, §18) |
| Modul terpisah | Audio collection | Kemungkinan batal, belum final (§13) |

### Mengapa tidak meniru pola PLTU apa adanya

**[Fakta]** PLTU merekam lewat browser: `getUserMedia` → `MediaRecorder` → WebSocket → FastAPI → `.webm` → FFmpeg saat stop. Backend default `http://localhost:8000`, jadi browser dan backend berada di mesin yang sama dengan kamera ([`README.md`](../repo-reference/pltu-data-collection/README.md)). Posisi kamera di PLTU sama dengan proyek ini, tetapi **cara merekamnya** punya masalah berikut:

| # | Masalah di source PLTU | Bukti |
|---|---|---|
| P1 | Route WS frontend `/ws/record/{camera_id}/{session_id}` ≠ `main.py` `/ws/record/{session_id}`; route dua parameter hanya ada di `main4.py` | [`useStreamRecorder.ts:73`](../repo-reference/pltu-data-collection/frontend/src/hooks/useStreamRecorder.ts#L73), [`main.py:709`](../repo-reference/pltu-data-collection/backend/main.py#L709), [`main4.py:892`](../repo-reference/pltu-data-collection/backend/main4.py#L892) |
| P2 | `main.py` hanya menulis chunk setelah pesan `camera_select`; frontend mengirim `frame_info` → chunk tidak pernah ditulis | [`main.py:742-743`](../repo-reference/pltu-data-collection/backend/main.py#L742-L743), [`main.py:760-764`](../repo-reference/pltu-data-collection/backend/main.py#L760-L764), [`useStreamRecorder.ts:124-127`](../repo-reference/pltu-data-collection/frontend/src/hooks/useStreamRecorder.ts#L124-L127) |
| P3 | Fallback HTTP `/record/chunk` tidak ada di backend | [`useStreamRecorder.ts:171`](../repo-reference/pltu-data-collection/frontend/src/hooks/useStreamRecorder.ts#L171) |
| P4 | Tanpa ack, nomor urut, backpressure, retry | [`useStreamRecorder.ts:119-135`](../repo-reference/pltu-data-collection/frontend/src/hooks/useStreamRecorder.ts#L119-L135) |
| P5 | FFmpeg `-r fps` (memaksa CFR, timestamp asli hilang) + `timeout=120` → rekaman 2 jam praktis gagal dikonversi | [`main.py:159-171`](../repo-reference/pltu-data-collection/backend/main.py#L159-L171) |
| P6 | Tidak ada timestamp per frame; hanya `datetime.now()` saat file dibuka | [`main.py:122`](../repo-reference/pltu-data-collection/backend/main.py#L122) |
| P7 | State sesi hanya di memori proses | [`main.py:351`](../repo-reference/pltu-data-collection/backend/main.py#L351) |
| P8 | Stop menunggu tetap 500 ms tanpa konfirmasi chunk terakhir | [`useStreamRecorder.ts:285-294`](../repo-reference/pltu-data-collection/frontend/src/hooks/useStreamRecorder.ts#L285-L294) |

| P9 | Stop memanggil `finalize()` → `writer.close()` → `subprocess.run(ffmpeg …, timeout=120)` **secara sinkron di dalam handler async**. Event loop FastAPI terblokir hingga 2 menit, sehingga WebSocket kamera lain dan semua request ikut tertahan | [`main4.py:574-592`](../repo-reference/pltu-data-collection/backend/main4.py#L574-L592), [`main4.py:376-386`](../repo-reference/pltu-data-collection/backend/main4.py#L376-L386), [`main4.py:159-190`](../repo-reference/pltu-data-collection/backend/main4.py#L159-L190) |
| P10 | Database bersifat opsional dan error-nya hanya di-`print` ("non-fatal"), sehingga data sesi bisa diam-diam tidak tercatat | [`main4.py:551-552`](../repo-reference/pltu-data-collection/backend/main4.py#L551-L552), [`main.py:335-336`](../repo-reference/pltu-data-collection/backend/main.py#L335-L336) |
| P11 | Nama operator bebas dipakai sebagai nama folder dengan sanitasi minimal (hanya spasi & `/`) | [`main4.py:137-138`](../repo-reference/pltu-data-collection/backend/main4.py#L137-L138) |
| P12 | `CameraManager` (capture OpenCV di server) ada, tetapi tidak pernah menambahkan kamera di backend mana pun; `main3.py` hanya memakai `is_camera_active`, sehingga status kamera di `/health` selalu `false` | [`camera_manager.py:136-243`](../repo-reference/pltu-data-collection/backend/camera_manager.py#L136-L243), [`main3.py:69`](../repo-reference/pltu-data-collection/backend/main3.py#L69), [`main3.py:94`](../repo-reference/pltu-data-collection/backend/main3.py#L94) |
| P13 | Ada fungsi penghapusan otomatis sesi > 30 hari (saat ini tidak dipanggil) — pola berbahaya untuk data riset | [`storage_service.py:338-368`](../repo-reference/pltu-data-collection/backend/storage_service.py#L338-L368), [`config.py:58`](../repo-reference/pltu-data-collection/backend/config.py#L58) |
| P14 | Kredensial database default ditulis di kode, dan `.env` ikut ter-commit (README handover memperingatkan agar repo tidak dibuat publik) | [`config.py:24`](../repo-reference/pltu-data-collection/backend/config.py#L24), [`README.md`](../repo-reference/pltu-data-collection/README.md) "Catatan handover" |

**[Usulan]** Karena kamera ada di server, browser tidak dibutuhkan di jalur rekaman. FFmpeg membaca kamera langsung dan MediaMTX menulis file tersegmentasi selama rekaman.

- **P1–P5, P8, P9 hilang:** tidak ada protokol chunk buatan sendiri, tidak ada konversi akhir, dan FastAPI tidak pernah menjalankan proses berat di event loop.
- **P6–P7:** ditangani lewat event log bertimestamp server dan SQLite.
- **P10:** database wajib; kegagalan tulis dianggap error dan ditampilkan di admin.
- **P11:** folder memakai ID tervalidasi (rev. 19/11: `shift_id` + nama meja; `subject_id` di metadata), bukan nama bebas.
- **P13:** tidak ada penghapusan otomatis di level aplikasi maupun MediaMTX.
- **P14:** semua rahasia lewat environment; `.env` di-`.gitignore`; disediakan `.env.example`.

Pelajaran UI dan ISA (kuesioner) dari PLTU ada di §15.

### Referensi lain

- **[Fakta]** Resolusi kamera di repo referensi:
  - multimodal 640×480 (4:3) ([`PostureDetection.js:187-189`](../repo-reference/multimodal-data-collection/frontend/src/PostureDetection.js#L187-L189), [`camera-capture.html:155-156`](../repo-reference/multimodal-data-collection/frontend/public/camera-capture.html#L155-L156));
  - PLTU 1920×1080 (16:9) ([`useCamera.ts:238-240`](../repo-reference/pltu-data-collection/frontend/src/hooks/useCamera.ts#L238-L240));
  - eye-tracker 1280×720 (16:9) ([`useCamera.ts:49`](../repo-reference/pltu-eye-tracker-desktop/src/hooks/useCamera.ts#L49)).
  - Proyek ini memakai 16:9 karena Obsbot Tiny 2.
- **[Fakta]** Pola UI kamera di multimodal (status per kamera, pesan error, tombol Retry — [`PostureDetection.js:320-353`](../repo-reference/multimodal-data-collection/frontend/src/PostureDetection.js#L320-L353)) relevan untuk **panel status kamera di web admin**.
- `multimodal-admin` dan `pltu-eye-tracker-desktop` tidak punya jalur ingest video; hanya pola dashboard/sesi (lihat `docs-reference/`).

---

## 2. Kesesuaian dengan Video Stream Reference

| Lapisan di referensi (Castro-Castaño et al., 2026) | Di proyek ini |
|---|---|
| Producers: kamera IP/drone publish RTSP | Obsbot USB → FFmpeg publish **RTSP ke localhost** |
| Video Capture Service (normalisasi resolusi/FPS, reconnect) | **FFmpeg per kamera** (resolusi/FPS dipaksa, auto-restart via `runOnInitRestart`) |
| MediaMTX sebagai media server pusat | MediaMTX v1.21.3 (rekam + distribusi) |
| Frontend web via WHEP | **Web admin** menonton via WHEP |

**Lab Streaming Layer (Kothe et al., 2025)** dipakai sebagai kerangka error timestamp `t_obs = t_actual + τ + OFS + ε`:

- **Video:** kamera, encoder, dan jam acuan berada di **mesin yang sama**, sehingga OFS = 0 dan ε (jaringan) praktis hilang. Error yang tersisa adalah τ (sensor + driver + encode).
- **Tablet:** jamnya berbeda dari server, jadi dipakai protokol estimasi offset ala NTP (§3.2 referensi): pertukaran t0–t3, sampel RTT minimum (§7).

---

## 3. Arsitektur komponen

```mermaid
flowchart LR
  subgraph Meja[Meja operator]
    C1[Obsbot Tiny 2 - meja 1]
    C2[Obsbot Tiny 2 - meja 2]
  end

  subgraph SRV[Server GEEKOM - Fedora]
    F1[FFmpeg meja1]
    F2[FFmpeg meja2]
    MTX[MediaMTX v1.21.3]
    REC[(recordings fMP4)]
    API[FastAPI]
    DB[(SQLite)]
    RP[Caddy HTTPS :443]
    NTP[chrony]
  end

  C1 -->|USB / v4l2| F1
  C2 -->|USB / v4l2| F2
  F1 -->|RTSP 127.0.0.1| MTX
  F2 -->|RTSP 127.0.0.1| MTX
  MTX --> REC
  MTX -->|hooks + auth| API
  API -->|Control API :9997| MTX
  API --> DB

  Admin[Laptop admin - browser] -->|HTTPS via WiFi| RP
  Tab1[Tablet peserta 1] -->|HTTPS via WiFi| RP
  Tab2[Tablet peserta 2] -->|HTTPS via WiFi| RP
  RP -->|/api| API
  RP -->|/live WHEP signaling| MTX
  Admin -.->|WebRTC media UDP 8189| MTX
```

| Komponen | Tanggung jawab |
|---|---|
| **FFmpeg (1 proses per kamera)** | Membaca kamera via v4l2, memaksa 480p 16:9 + FPS, encode H264, publish RTSP ke MediaMTX di localhost. Dijalankan dan di-restart otomatis oleh MediaMTX (`runOnInit` + `runOnInitRestart`). |
| **MediaMTX** | Menerima stream, merekam fMP4 tersegmentasi saat sesi aktif, menyajikan WHEP untuk admin, memanggil hook ke FastAPI. |
| **FastAPI + SQLite** | Backend induk (rev. 19/11): akun admin, subjek, shift & penugasan meja, tablet, start/stop (lewat Control API MediaMTX), tukar subjek otomatis, event log bertimestamp server, otorisasi WHEP. Logika kuesioner (scheduler KSS/SP7, PVT) ditambahkan ke FastAPI yang sama (§18). |
| **Caddy** | HTTPS satu origin: `/admin` (build React), `/p/` dan `/pvt/` (halaman statis kuesioner), `/api` → FastAPI, `/live` → MediaMTX (WHEP). |
| **chrony** | Menjaga jam server akurat; jam server menjadi acuan tunggal. |
| **Web admin (React)** | Satu dashboard: subjek, shift, tablet, Start/Stop shift, live view 2 kamera, status kamera & rekaman, monitoring kuesioner dan PVT (fitur dashboard peneliti branch kuesioner dilebur ke sini). |
| **Halaman tablet & PVT** *(tampilan dari branch kuesioner)* | HTML/JS statis: layar tunggu, KSS & SP7 tiap 15 menit, reminder/tunda, PVT di luar jam rekaman. Memanggil `/api` FastAPI. |

Rekaman video **tidak bergantung pada WiFi**. Yang memakai WiFi hanya live view admin dan tablet.

### Struktur monorepo **[Usulan]**

```
atc-data-collection/
├── server/        # FastAPI app (backend induk), model SQLite, CLI akun, endpoint hook/auth
├── web/           # React + Vite: dashboard admin /admin
│                  # + halaman statis kuesioner /p/ dan /pvt/ (branch kuesioner; lokasi folder final disepakati, §18)
├── deploy/        # mediamtx.yml, Caddyfile, unit systemd, catatan chrony & udev
└── docs/
```

**[Usulan] Satu repo, satu deploy.** Semua komponen berjalan di server GEEKOM yang sama dan disajikan Caddy dari satu origin. Hasilnya satu jam acuan, satu database, dan satu login, tanpa sinkronisasi antar-service.

Struktur rinci ada di §17.2.

---

## 4. Capture kamera di server

**[Fakta]** Panduan resmi MediaMTX untuk webcam USB di Linux (mediamtx.org/docs/publish/generic-webcams):

```yaml
paths:
  cam:
    runOnInit: ffmpeg -f v4l2 -i /dev/video0 -c:v libx264 -pix_fmt yuv420p -preset ultrafast -b:v 600k -f rtsp rtsp://localhost:$RTSP_PORT/$MTX_PATH
    runOnInitRestart: yes
```

**[Usulan]** Adaptasi:

- **Path per meja:** `meja1`, `meja2` (tanpa `/`, supaya aman). Subjek dihubungkan ke meja lewat data penugasan shift (§8), bukan nama path.
- **Device stabil:** pakai `/dev/v4l/by-path/...` (berdasarkan port USB fisik), bukan `/dev/video0`. Dua kamera identik bisa bertukar nomor `/dev/videoN` setelah reboot. Port USB diberi label "Meja 1" dan "Meja 2".
- **Contoh perintah** (nilai final ditentukan setelah verifikasi kamera):

  ```
  ffmpeg -f v4l2 -input_format mjpeg -video_size 1280x720 -framerate 30 \
         -i /dev/v4l/by-path/<port-meja1>-video-index0 \
         -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p \
         -g 30 -b:v 4000k \
         -f rtsp rtsp://localhost:$RTSP_PORT/$MTX_PATH
  ```

  - `-tune zerolatency`/`ultrafast` → tanpa B-frame (**[Fakta]** H264 dengan B-frame tidak didukung browser via WebRTC).
  - `-g 30` → keyframe tiap ±1 detik, supaya live view cepat tampil dan segmen terpotong rapi.
  - Bitrate 4000k untuk 720p30 (28/11; sebelumnya 1500k untuk 480p). 600k di panduan resmi hanya contoh.
  - Input MJPEG dipilih untuk mengurangi bandwidth USB (dua kamera di satu controller). Ini harus diverifikasi.
- **Verifikasi wajib di Fedora sebelum implementasi:**
  1. `v4l2-ctl --list-devices` dan `v4l2-ctl -d <dev> --list-formats-ext`: format (MJPEG/YUYV/H264) dan mode 16:9 yang tersedia (848×480? 854×480? atau harus 1280×720 lalu di-scale).
  2. Kedua kamera berjalan bersamaan tanpa error bandwidth USB.
  3. Kontrol eksposur (`v4l2-ctl --list-ctrls`): pastikan FPS tidak turun di ruangan redup (eksposur otomatis bisa memperpanjang waktu frame).
  4. **AI tracking harus ON [Keputusan].** Aplikasi OBSBOT Center tidak dipasang di server, jadi perlu dicek apakah tracking aktif di Linux dengan setting yang tersimpan di perangkat. Jika tidak, setting diatur sekali lewat laptop tim (Windows/macOS) sebelum kamera dipasang ke server, lalu dicek ulang setelah kamera dicolok ulang/listrik padam.
- **Resolusi:** **1280×720 @ 30 fps, 4000k [Keputusan 28/11]** (sebelumnya 848×480 @ 1500k).
  - **[Fakta — benchmark lewat platform, 27/11]** 2 kamera (DV20, Rexus SW-10), auto-exposure, 10 menit per resolusi. FPS dihitung dari timestamp tiap frame di file rekaman:

    | | 720p30 (8000k) | 1080p30 (16000k) |
    |---|---|---|
    | FPS terekam (kedua kamera) | 30,00 (100% detik ≥ 29) | 30,00 (100% detik ≥ 29) |
    | CPU total server (16 thread) | rata-rata 6,6%, maks 7,3% | rata-rata 11,9%, maks 17,2% |
    | Encode per kamera | ±43% satu core | ±91% satu core |
    | MediaMTX + API + Caddy | 0,8% | 0,7% |
    | Suhu CPU maks | 50 °C | 68 °C |

  - **FPS bergantung cahaya, bukan CPU:** uji singkat di cahaya lebih redup hanya 10–21 fps (auto-exposure memperpanjang waktu frame). Cek di kondisi cahaya ATC.
  - Uji 1080p menemukan bug pool koneksi database di API (bukan beban CPU); diperbaiki 28/11.
- **Suara [Keputusan 28/11]:** mic bawaan kamera ikut terekam **di file video yang sama**, tanpa file atau socket terpisah.
  - FFmpeg `atc-camera.sh` menambah input ALSA dari perangkat USB yang sama dengan kamera terpilih (dicari lewat sysfs), lalu meng-encode ke **Opus mono 48 kHz 64k**. MediaMTX merekam semua track ke fMP4.
  - Opus dipilih karena WebRTC hanya menerima Opus.
  - Sinkronisasi: `-ts mono2abs` (timestamp frame kamera disamakan dengan jam ALSA) dan `aresample=async`.
  - Bila mic tidak ada atau gagal dibuka, kamera merekam video saja (`ATC_CAM_AUDIO=auto|off`).
  - Live view tetap bisu; Monitor hanya menampilkan **level mic** (WebAudio, tanpa diputar), supaya suara speaker tidak masuk ke mic kamera.
  - **[Fakta, uji server 28/11]** DV20 dan Rexus punya mic mono 48 kHz. Hasilnya satu file berisi h264 + opus, dan FPS dengan maupun tanpa audio identik (256 frame per 12 dtk pada cahaya saat itu).
  - MP4+Opus diputar dengan VLC, Chrome, atau FFmpeg/Python. Pemutar bawaan Windows bisa jadi tidak mendukung.
  - **[Fakta, uji server 28/11]** Saat kamera di-restart, FFmpeg lama bisa masih memegang mic sebentar sehingga mic gagal dibuka dan meja itu terekam tanpa suara. `atc-camera.sh` kini mencoba membuka mic sampai 5 kali (jeda 1 dtk) sebelum jatuh ke video saja.
- **Kamera atas [Keputusan 28/11]:** tiap meja punya kamera kedua yang menyorot mouse dan keyboard.
  - Path MediaMTX `meja1_atas` / `meja2_atas`, skrip yang sama (`atc-camera.sh`), mode 720p30 yang sama, **selalu tanpa audio**.
  - **Opsional:** start shift hanya mewajibkan dua kamera wajah. Kamera atas dinyalakan `record:true` sejak start; bila streamnya baru muncul belakangan, MediaMTX langsung merekamnya. Putus atau gagal hanya dicatat (event `optional_camera_record_failed`, `stream_unavailable` dengan `camera: atas`) dan ditampilkan sebagai peringatan di Monitor.
  - Kamera atas ikut meja, jadi otomatis ikut subjek yang duduk di meja itu; saat Ganti sesi ia ikut berpindah subjek.
  - Segmen dicatat per kamera (`recording_segments.camera` = `wajah`/`atas`, migrasi 0006). Patokan sesi 1 dan auto-stop hanya dari segmen pertama kamera **wajah**.
  - Bandwidth USB 2.0: maksimal 2 kamera per controller USB (server: Bus 001 dan Bus 003). Perkiraan beban 4 kamera ±14% CPU total; diukur ulang setelah kamera terpasang.
- **Konsekuensi AI tracking ON [Usulan — dicatat untuk tim ML]:**
  - posisi dan ukuran wajah dalam frame berubah-ubah (kamera bergerak), dan ini menjadi karakteristik dataset;
  - gerakan gimbal bisa menimbulkan motion blur sesaat, yang dinilai saat uji kualitas.

---

## 5. Alur shift (rev. 24/11: sesi fleksibel)

**[Keputusan 24/11]** Start shift menyalakan rekaman **kedua meja sekaligus**; sesi 1 dimulai saat segmen pertama tiba. Sesi berganti **hanya** saat peneliti menekan **Ganti sesi**: kedua operator bertukar meja, sesi berikutnya dimulai pada waktu klik (jam server), dan rekaman **tidak berhenti**. Jumlah sesi tidak dibatasi. Shift berakhir lewat Stop manual, atau otomatis pada batas pengaman (segmen pertama + `ATC_SHIFT_MAX_HOURS`, bawaan 8 jam).

```mermaid
sequenceDiagram
  autonumber
  participant R as Peneliti (dashboard admin)
  participant A as FastAPI
  participant M as MediaMTX
  participant T as Tablet meja 1 & 2
  participant D as SQLite

  Note over T: PVT PRE dikerjakan sebelum shift dimulai (di luar alur rekaman)
  R->>A: buat shift (subjek A → meja1, subjek B → meja2)
  A->>D: shift status=prepared + penugasan seq 1 (A@meja1, B@meja2)
  R->>A: START shift
  A->>M: PATCH meja1 & meja2 {record: true, recordPath: .../<shift_id>/%path_...}
  M->>A: hook runOnRecordSegmentCreate (tiap meja)
  A->>D: first_segment_at + sesi 1 mulai + auto_stop_at (segmen pertama + 8 jam)
  loop setiap sesi
    T->>A: baseline KSS + SP7, lalu tiap 15 menit dari baseline
    Note over R: operator bertukar meja (kapan saja, mis. detik 3440)
    R->>A: POST /shifts/{id}/next-session {expected_seq: k}
    A->>D: tutup penugasan seq k, buka seq k+1 (meja ditukar) + event session_changed
    Note over M: TIDAK ada PATCH: rekaman meja berjalan terus
    Note over T: tablet tiap meja langsung melayani operator barunya (baseline baru)
  end
  alt peneliti menghentikan
    R->>A: STOP shift
  else batas shift (8 jam) tercapai
    A->>A: auto-stop (timer server)
  end
  A->>M: PATCH meja1 & meja2 {record: false}
  A->>D: manifest ditulis, status=finalized
  Note over T: PVT POST dikerjakan sesudah shift selesai
```

**Alur lama (keputusan 19/11, digantikan 24/11)**, disimpan sebagai riwayat: 1 shift = 2 sesi × 60 menit penuh. Di menit 60 sesi 1 berakhir dan masa pergantian operator dimulai **tanpa menghentikan rekaman**. Sesi 2 berjalan 60 menit sejak pergantian selesai, lalu rekaman berhenti otomatis.

```mermaid
sequenceDiagram
  autonumber
  participant R as Peneliti (dashboard admin)
  participant A as FastAPI
  participant M as MediaMTX
  participant T as Tablet meja 1 & 2
  participant D as SQLite

  Note over T: PVT PRE dikerjakan sebelum shift dimulai (di luar alur rekaman)
  R->>A: buat shift (subjek A → meja1, subjek B → meja2)
  A->>D: shift status=prepared + penugasan seq 1 (A@meja1, B@meja2) & seq 2 (B@meja1, A@meja2)
  T->>A: polling status meja + sinkronisasi jam
  Note over R,T: live view meja sudah bisa dicek (framing kamera) sebelum rekam
  R->>A: START shift
  A->>M: PATCH meja1 & meja2 {record: true, recordPath: .../<shift_id>/%path_...}
  A->>D: event shift_start_requested
  M->>A: hook runOnRecordSegmentCreate (tiap meja)
  A->>D: segmen + first_segment_at shift + jadwal tukar & stop
  loop setiap 15 menit (aturan jadwal: branch kuesioner)
    T->>T: tampilkan KSS + SP7 untuk subjek yang sedang di meja itu
    T->>A: kirim jawaban
    A->>D: tabel jawaban kuesioner
  end
  Note over A: menit 60 (timer server)
  A->>D: tutup penugasan seq 1 + event handover_started
  Note over M: TIDAK ada PATCH: rekaman meja berjalan terus
  Note over T: masa pergantian: tablet menampilkan layar tunggu
  alt peneliti menekan "Pergantian selesai"
    R->>A: POST /shifts/{id}/handover-done
  else batas ATC_HANDOVER_TIMEOUT_S (default 2 menit) habis
    A->>A: sesi 2 dimulai otomatis (waktu = batas)
  end
  A->>D: buka penugasan seq 2 + event handover_completed (lama pergantian)
  Note over T: tablet meja1 kini melayani subjek B, tablet meja2 subjek A
  alt 60 menit setelah sesi 2 dimulai
    A->>A: auto-stop (timer server)
  else peneliti menghentikan lebih awal
    R->>A: STOP shift
  end
  A->>M: PATCH meja1 & meja2 {record: false}
  M->>A: hook runOnRecordSegmentComplete (segmen terakhir tiap meja)
  A->>D: manifest ditulis, status=finalized
  Note over T: PVT POST dikerjakan sesudah shift selesai
```

**[Keputusan 19/11, digantikan 24/11] Masa pergantian operator.** Pergantian operator di ATC berupa serah terima: operator baru datang dan diberi briefing, sementara operator lama tetap memegang posisi. **[Fakta]** Ekspor voice recorder dua posisi TWR (9 Nov 2026, 02:00–04:00, dua jam penuh) tidak menunjukkan jeda radio di sekitar menit 60, tetapi data itu tidak memuat identitas operator, sehingga tidak bisa mengukur lama pergantian. Karena itu lama pergantian **diukur di lapangan**: sistem mencatat akhir sesi 1 (menit 60) dan awal sesi 2 (klik peneliti, atau otomatis setelah batas waktu). Video tetap utuh; bagian di antara keduanya ditandai sebagai masa pergantian di manifest.

**[Usulan] Rekaman menerus per meja.** Satu shift menghasilkan satu rekaman menerus per meja di folder `<shift_id>/`. Rekaman itu dipecah MediaMTX menjadi segmen fMP4 (`recordSegmentDuration`) tanpa jeda. Siapa yang terlihat di video pada waktu tertentu dibaca dari tabel penugasan (§8) dan manifest, dengan waktu server. Alasannya: mengganti `recordPath` di menit 60 lewat `record:false → true` menimbulkan jeda ≤ 1 detik (hasil spike di bawah), sedangkan mengganti `recordPath` saat sedang merekam belum pernah diuji.

**[Usulan] Jangkar waktu.** (Rev. 24/11: sesi 1 dan auto-stop dihitung dari `first_segment_at`; akhir sesi lain = waktu Ganti sesi.) Model lama: akhir sesi 1 (menit 60) dihitung dari `first_segment_at` shift, dan auto-stop dari awal sesi 2 (§17.5). `first_segment_at` adalah yaitu rekaman yang terbukti aktif (hook `segment-create` pertama dari meja mana pun), bukan dari klik Start. Bila kedua meja selisih beberapa detik, selisih itu tercatat di segmen masing-masing.

**[Fakta]** Control API MediaMTX v1.21.3 (`api/openapi.yaml`) memiliki `PATCH /v3/config/paths/patch/{name}`, `POST /v3/config/paths/add/{name}`, `POST /v3/config/paths/replace/{name}`, dan `DELETE /v3/config/paths/delete/{name}`. Objek Path memuat antara lain `available`, `availableTime`, `online`, `tracks2`, `readers`, `inboundBytes`, `inboundFramesInError`. Data ini bisa dipakai panel status admin.

**[Fakta — hasil spike C2]** Pengujian PATCH pada path yang sedang aktif (MediaMTX v1.21.3, Windows, kamera virtual 848×480@30, GOP 1 detik, 2026-11-15):

| Hal yang diuji | Hasil |
|---|---|
| PATCH `record: true` + `recordPath` | Hanya *reload* konfigurasi. Path **tidak** restart: `availableTime` dan ID publisher tetap, PID FFmpeg tetap, pembaca RTSP tidak putus |
| Pembaca WHEP saat PATCH `record: true` / `false` | Tidak terputus. Ada satu jeda tampilan ±200 ms saat `record: true`; rekaman tidak terpengaruh |
| Awal file | Menunggu keyframe berikutnya: file mulai ±0,9 detik setelah PATCH (≤ 1 GOP). Frame pertama selalu keyframe |
| PATCH `record: false` | File langsung tuntas dan bisa dibaca ffprobe |
| Isi file | 30 fps, interval antar-frame konstan 33,3 ms, tanpa gap — termasuk saat live view tersambung/terputus |
| Sesi berikutnya dengan `recordPath` baru | File baru di folder baru, tanpa restart stream |
| Validasi `recordPath` | **Wajib mengandung `%path`**; tanpa itu API menolak (HTTP 400 `'recordPath' must contain %path`) |
| Persistensi PATCH | **Tidak** ditulis ke file konfigurasi. Bila MediaMTX restart, `record` kembali ke nilai file (`no`). Implikasi untuk C7: sesi yang sedang `recording` harus di-PATCH ulang saat MediaMTX pulih (bagian dari rekonsiliasi) |
| Nama file | Pecahan detik nama file sama untuk semua segmen satu stream (mis. `.439705`). Artinya waktu di nama file dihitung dari **timeline stream** (waktu mulai stream + PTS), bukan waktu PATCH. Harus dicek di uji timestamp G2 |
| `GET /v3/paths/get/{name}` | Ada; memuat `tracks2[].codecProps` (mis. `width`, `height`, `profile`), `readers`, `inboundBytes` |

Kesimpulan: **desain PATCH per shift dipakai** (semula "per sesi"; alternatif "path rekaman terpisah" tidak diperlukan). Satu PATCH `record:true` saat Start shift dan satu PATCH `record:false` saat stop. Tidak ada PATCH di menit 60.

**KSS, SP7, dan PVT terhadap shift:**

- **[Keputusan]** KSS dan SP7 berjalan selama shift yang di-start peneliti dari dashboard admin (timer 2 jam). Di menit 60 tablet otomatis melayani subjek baru di meja itu.
- **[Fakta]** Di branch kuesioner, jadwal KSS/SP7 = baseline, lalu tiap 15 menit dari `max(mulai sesi, submit baseline)` per peserta. Ada reminder dan opsi tunda (`origin/test-questionnaire:README.md` §9, `src/services/scheduler.js`).
- **[Keputusan 19/11]** Aturan jadwal mengikuti kode branch kuesioner apa adanya (sisi tablet tidak diubah). Syarat dari sisi video: semua waktu memakai **jam server**, dan setiap prompt/jawaban dicatat dengan waktu server, sehingga posisi KSS/SP7 di timeline video bisa dihitung. Perilaku baseline dan slot menit 60 ada di §14.
- **[Keputusan]** PVT dikerjakan **di luar jam rekaman**, sebelum dan sesudah shift. PVT tidak memengaruhi start/stop. Hasil PVT disimpan per `subject_id` + shift.
- **[Keputusan]** Auto-stop dan tukar subjek **tidak bergantung** pada KSS, SP7, maupun PVT (§17.5). Gangguan tablet tidak memengaruhi rekaman, dan sebaliknya.
- **[Usulan] Catatan untuk tim:** PVT mengukur waktu reaksi dalam milidetik. Latensi layar sentuh dan browser di tablet bervariasi, sehingga PVT berbasis web perlu divalidasi, misalnya dibandingkan dengan PVT standar, sebelum dipakai untuk data riset.

---

## 6. Konfigurasi MediaMTX v1.21.3

**[Fakta]** dari `mediamtx.yml` tag v1.21.3 (nilai default di file tersebut):

| Kunci | Default | Catatan |
|---|---|---|
| `authMethod` | `internal` | Pilihan: internal, http, jwt |
| `authHTTPAddress` / `authHTTPExclude` | kosong / `[]` | |
| `api` / `apiAddress` | `false` / `:9997` | Control API |
| `rtsp` / `rtspAddress` / `rtspTransports` | `true` / `:8554` / `[udp, multicast, tcp]` | |
| `rtmp`, `hls`, `srt`, `webrtc` | `true` | |
| `webrtcAddress` | `:8889` | Signaling WHEP/WHIP |
| `webrtcEncryption` | `false` | HTTPS hanya untuk handshake; media WebRTC selalu terenkripsi |
| `webrtcAllowOrigins` | `["*"]` | (bentuk jamak; `webrtcAllowOrigin` tidak ada) |
| `webrtcTrustedProxies` | `[]` | IP proxy di depan WebRTC server |
| `webrtcLocalUDPAddress` | `:8189` | |
| `webrtcLocalTCPAddress` | `""` | Nonaktif |
| `webrtcIPsFromInterfaces` / `webrtcAdditionalHosts` | `true` / `[]` | |
| `record` | `false` | |
| `recordPath` | `./recordings/%path/%Y-%m-%d_%H-%M-%S-%f_%z` | |
| `recordFormat` | `fmp4` | |
| `recordPartDuration` | `1s` | Durasi part = RPO |
| `recordMaxPartSize` | `50M` | |
| `recordSegmentDuration` | `1h` | Durasi minimum segmen |
| `recordDeleteAfter` | **`1d`** | **Rekaman dihapus otomatis setelah 1 hari bila tidak diubah** |
| `useAbsoluteTimestamp` | `false` | Timestamp frame diganti waktu saat ini (kedatangan) |
| `overridePublisher` | `true` | Klien lain boleh mengambil alih publisher |
| Hook | `runOnInit`, `runOnInitRestart`, `runOnAvailable/Unavailable`, `runOnOnline/Offline`, `runOnRecordSegmentCreate/Complete` | `runOnReady`/`runOnNotReady` **tidak ada** di versi ini |
| `moq` | **`true`** | Protokol MoQ aktif secara default (`:8892` TCP/UDP, `:8893` UDP; membuat `auto.key`/`auto.crt` di direktori kerja). **Dimatikan** (tidak dipakai) |
| `playback`, `metrics`, `pprof` | `false` | Dibiarkan mati |

Catatan C2:
- API menampilkan `recordDeleteAfter: 0s` sebagai `""` (durasi nol), sedangkan `24h` ditampilkan sebagai `1d`.
- **Mode dev:** `webrtcLocalUDPAddress` tidak bisa dibatasi ke `127.0.0.1`, karena browser/klien WebRTC tidak menawarkan kandidat loopback sehingga ICE gagal (terbukti saat uji). Listener UDP 8189 dibuka di semua interface, sedangkan signaling WHEP tetap hanya loopback.

**[Usulan]** draf `deploy/mediamtx.yml`:

```yaml
rtmp: no
hls: no
srt: no
moq: no                          # aktif secara default di v1.21.3

rtsp: yes
rtspAddress: 127.0.0.1:8554      # hanya FFmpeg lokal
rtspTransports: [tcp]

api: yes
apiAddress: 127.0.0.1:9997       # hanya FastAPI lokal

webrtc: yes
webrtcAddress: 127.0.0.1:8889    # diakses lewat Caddy
webrtcTrustedProxies: [127.0.0.1]
webrtcLocalUDPAddress: :8189     # media ke laptop admin (buka di firewalld)

authMethod: http
authHTTPAddress: http://127.0.0.1:8000/internal/mediamtx/auth
authHTTPExclude:
  - action: api
  - action: metrics
  - action: pprof

pathDefaults:
  record: no                     # dinyalakan per shift oleh FastAPI (C7)
  recordFormat: fmp4
  recordPartDuration: 1s
  recordSegmentDuration: 15m     # selaras siklus KSS
  recordDeleteAfter: 0s          # WAJIB: matikan penghapusan otomatis
  useAbsoluteTimestamp: no       # waktu server sebagai acuan
  overridePublisher: no
  runOnAvailable: curl -s -X POST "http://127.0.0.1:8000/internal/mediamtx/hooks/available?path=$MTX_PATH"
  runOnUnavailable: curl -s -X POST "http://127.0.0.1:8000/internal/mediamtx/hooks/unavailable?path=$MTX_PATH"
  # Path segmen di-URL-encode oleh curl (--data-urlencode); berisi ':' dan '/' (Windows) atau spasi.
  runOnRecordSegmentCreate: curl -s -X POST -G "http://127.0.0.1:8000/internal/mediamtx/hooks/segment-create" --data-urlencode "path=$MTX_PATH" --data-urlencode "segment=$MTX_SEGMENT_PATH"
  runOnRecordSegmentComplete: curl -s -X POST -G "http://127.0.0.1:8000/internal/mediamtx/hooks/segment-complete" --data-urlencode "path=$MTX_PATH" --data-urlencode "segment=$MTX_SEGMENT_PATH" --data-urlencode "duration=$MTX_SEGMENT_DURATION"

paths:
  meja1:
    runOnInit: ffmpeg ... /dev/v4l/by-path/<port-meja1> ... rtsp://localhost:$RTSP_PORT/$MTX_PATH
    runOnInitRestart: yes
  meja2:
    runOnInit: ffmpeg ... /dev/v4l/by-path/<port-meja2> ... rtsp://localhost:$RTSP_PORT/$MTX_PATH
    runOnInitRestart: yes
```

**[Fakta — uji langsung C6, MediaMTX v1.21.3, Windows, 2026-11-19]**

| Hal | Hasil |
|---|---|
| Variabel hook | `MTX_PATH`, `MTX_SEGMENT_PATH`, `MTX_SEGMENT_DURATION` ada di binary v1.21.3 |
| `MTX_SEGMENT_PATH` | Path **absolut** bila `recordPath` absolut, dengan garis miring maju di Windows, mis. `C:/…/recordings/SH-BKKS7989/meja1_2026-11-19_14-16-38-651332_+0700.mp4` |
| `MTX_SEGMENT_DURATION` | **Detik desimal** (mis. `5.299999999`), bukan format durasi Go. Parser FastAPI menerima keduanya |
| Waktu di nama file | **Jam lokal server**; `%z` menuliskan zonanya (`+0700`). Karena itu `recordPath` wajib memuat `_%z` (§17.5). Tanpa `%z`, FastAPI tidak menyimpan `file_start_at` agar tidak salah tafsir |
| Token WHEP | `Authorization: Bearer <token>` diteruskan sebagai field `token` ke `/internal/mediamtx/auth`. Tanpa token / token palsu → 401; token sah → lolos auth |
| Publish dengan auth HTTP | FFmpeg `runOnInit` lolos auth karena publish dari 127.0.0.1; bila FastAPI belum menyala, publish ditolak lalu dicoba ulang otomatis |

**[Fakta]** Aturan autentikasi HTTP (mediamtx.org, *Authentication*):

- MediaMTX mengirim POST JSON berisi `user`, `password`, `token`, `ip`, `action`, `path`, `protocol`, `id`, `query`.
- Status `20x` berarti diizinkan; body opsional `expireAt` menentukan kapan sesi diputus.
- Untuk WebRTC, token dikirim sebagai `Authorization: Bearer <token>`.

**[Usulan]** Aturan di FastAPI:

- `publish` hanya diizinkan dari `127.0.0.1` ke `meja1`/`meja2`.
- `read` (WHEP) hanya dengan token admin berumur pendek yang diambil web admin dari `/api/admin/live-token`.

---

## 7. Model waktu dan timestamp

**[Keputusan]** Jam server menjadi acuan tunggal untuk video, KSS, SP7, dan PVT.

**Video**

- **[Fakta]** Dengan `useAbsoluteTimestamp: false`, MediaMTX mengganti timestamp frame dengan waktu saat frame diterima.
- **[Usulan]** Waktu absolut tiap frame = waktu mulai segmen + PTS frame dalam segmen.
  - Waktu mulai segmen diambil dari nama file (`%Y-%m-%d_%H-%M-%S-%f`) dan dicek silang dengan event `segment_created`.
  - Karena FFmpeg dan MediaMTX berjalan di mesin yang sama, delay antara capture dan pencatatan hanya τ (sensor + driver + encode, beberapa puluh ms; besarnya belum diukur).
- **Verifikasi:**
  - rekam layar yang menampilkan jam server (milidetik), lalu bandingkan dengan timestamp hasil hitungan;
  - cek dengan `ffprobe -show_frames` bahwa interval antar-frame asli dipertahankan (tidak dipaksa konstan seperti P5).
- **Opsi lanjutan:** mengukur τ dengan metode LED/pulsa (Kothe et al., 2025).

**Tablet (KSS/SP7) — usulan; keputusan final oleh branch kuesioner**

> **[Fakta]** Implementasi branch kuesioner saat ini memakai `submitted_at_utc` = waktu server saat menyimpan. Jam perangkat (`client_*`) hanya disimpan sebagai metadata yang tidak tepercaya (`origin/test-questionnaire:README.md` §11). Usulan offset di bawah ini opsional dan bisa dibahas bersama.

- Tablet mengukur offset jam terhadap server secara berkala lewat `GET /api/time`:
  - tablet mencatat t0 (kirim) dan t3 (terima); server mengembalikan t1 dan t2;
  - `offset = ((t1 − t0) + (t2 − t3)) / 2`, diambil dari sampel dengan RTT terkecil (prinsip yang sama dengan §3.2 Video Stream Reference).
- Setiap jawaban KSS/SP7 menyimpan:
  - `shown_at` dan `answered_at` (jam tablet);
  - offset yang berlaku (sehingga bisa dikonversi ke waktu server);
  - `received_at` (waktu server saat data diterima).
- Jika WiFi putus, jawaban disimpan di IndexedDB tablet dan dikirim ulang saat WiFi kembali. Waktu kejadian tetap akurat karena memakai jam tablet + offset, bukan waktu tiba.
- Jadwal KSS/SP7 dihitung server (jam server, §5), sehingga prompt tetap muncul tepat waktu walaupun tablet sempat reconnect.

**PVT (di luar jam rekaman)**

- Waktu stimulus dan respons diukur dengan jam perangkat (presisi tinggi, mis. `performance.now()`). Branch kuesioner memvalidasi dan menghitung ulang metrik di server.
- Karena PVT tidak berlangsung saat rekaman, PVT tidak perlu disejajarkan dengan frame video. Yang penting adalah `subject_id`, shift, fase (PRE/POST), dan waktu pelaksanaan.

---

## 8. Penyimpanan dan model data

**[Keputusan/Fakta]** Video **tidak** disimpan di SQLite. MediaMTX menulis file `.mp4` (fMP4) langsung ke disk; SQLite hanya menyimpan metadata. Memasukkan video ke database memang tidak direkomendasikan, tetapi desain ini tidak melakukannya.

**[Usulan]** Struktur direktori (`recordPath` di-set per shift; rev. 19/11):

```
/srv/atc/
├── recordings/
│   └── <shift_id>/
│       ├── meja1_2026-11-20_08-00-00-123456.mp4   # segmen menerus meja 1 (recordPath wajib memuat %path, §5)
│       ├── meja1_2026-11-20_08-15-00-123456.mp4
│       ├── meja2_...                              # segmen menerus meja 2
│       └── manifest.json                          # penugasan subjek per meja per waktu, segmen, event
└── data/atc.sqlite3
```

Subjek **tidak** dipakai sebagai nama folder, karena satu file meja berisi dua subjek (sebelum dan sesudah menit 60). Pemotongan video per subjek, bila dibutuhkan tim ML, dilakukan saat pengolahan dataset dari manifest. File asli tidak diubah.

**[Usulan]** Tabel SQLite (mode WAL), rev. 19/11. Perubahan dari skema `0001` dilakukan lewat migrasi `0002` di C5:

| Tabel | Isi utama |
|---|---|
| `admin_account` | **satu akun bersama** (username + hash password Argon2) — dibuat lewat CLI *(tetap)* |
| `subjects` | `subject_id` (`SUB-XXXXXX`, anonim, permanen lintas shift), `note` non-PII *(menggantikan `participants`)* |
| `stations` | `meja1`/`meja2` ↔ port USB ↔ path MediaMTX *(tetap)* |
| `shifts` | `shift_id` (`SH-XXXXXXXX`, Crockford base32 seperti branch kuesioner), label, catatan, `test_mode`, status (`prepared`/`recording`/`stopping`/`finalized`/`cancelled`/`error`), `session_duration_min` (60), `sessions_per_shift` (2), `start_requested_at`, `first_segment_at`, `swap_at`, `auto_stop_at`, `stop_requested_at`, `finalized_at`, `stop_reason`, `recording_dir` *(menggantikan `sessions`)* |
| `shift_assignments` | `shift_id`, `seq` (1/2), meja, `subject_id`, `starts_at`, `ends_at`. Seq 2 = kebalikan seq 1 dan dibuat otomatis saat shift dibuat. Unik: (shift, seq, meja) dan (shift, seq, subjek) |
| `session_events` | `shift_id`, meja, `type`, `server_ts` (UTC, µs), `source` (admin/mediamtx/tablet/system/external), `payload` JSON |
| `recording_segments` | `shift_id`, meja, path file, waktu mulai, durasi, ukuran, status |

Aturan penting (ditegakkan di database, seperti C3):

- maksimal satu shift `recording`/`stopping` pada satu waktu (kedua meja dipakai bersama). **[Fakta C5]** Ditegakkan lewat kolom `recording_lock` yang unik dan terikat ke status oleh CHECK;
- satu subjek tidak boleh berada di dua meja pada seq yang sama;
- satu subjek tidak boleh terdaftar di dua shift yang belum selesai (`prepared`/`recording`/`stopping`). **[Fakta C5]** Ditegakkan di service karena melibatkan dua tabel;
- penugasan tidak bisa diubah setelah shift `recording`.

**Tablet dan kuesioner (dipindah dari branch kuesioner ke DB yang sama di K1–K2; §18).** **[Fakta]** Branch kuesioner saat ini punya `tablets`, `station_tokens`, `session_participants`, `assessments` (KSS 1–9, SP7 1–7, status DUE/DEFERRED/IN_PROGRESS/SUBMITTED/MISSED/INCOMPLETE), `reminders`, `pvt_results`, `pvt_trials`, `pvt_access_codes`, `device_tokens`, `audit_events` (`origin/test-questionnaire:migrations/*.sql`). **[Usulan]** Saat dipindah ke Alembic, **tablet diikat ke meja** (`stations`). Penghuni tablet = penugasan aktif meja itu, sehingga tukar subjek di menit 60 otomatis berlaku juga untuk kuesioner tanpa langkah "tukar tablet" manual.

> **[Fakta]** Kolom jadwal PVT (`planned_start`, `planned_end`, `pvt_duration_min`, `pvt_buffer_min`) sempat dibuat di migrasi `0001` (desain lama). Kolom ini hilang bersama perubahan `sessions` → `shifts` di migrasi `0002` (C5).

> Catatan untuk tim: Karolinska Sleepiness Scale standar memakai skala 9 poin, dan itu yang dipakai kode branch kuesioner. Dokumen lama menulis 1–5; konfirmasi di §14.

**Estimasi kapasitas [Usulan]:**

- Rumus: ukuran ≈ bitrate (Mbps) × 0,45 GB per jam per kamera.
- Contoh dengan 1,5 Mbps: 2 kamera × 2 jam ≈ 2,7 GB per shift. SSD 512 GB tidak menjadi kendala.
- Angka nyata dihitung ulang dari hasil uji.

---

## 9. Antarmuka dan API

**Web admin (peneliti)** — rute `/admin`. Spesifikasi layar lengkap ada di §16.

- login (satu akun bersama);
- daftar/buat subjek dan shift (pilih subjek A dan B serta meja awalnya);
- **Start/Stop shift** (kedua meja sekaligus), hitung mundur ke tukar subjek dan auto-stop;
- live view meja 1 & meja 2 (WHEP);
- panel status per kamera: tersedia/tidak, subjek yang sedang di meja, durasi rekam, segmen terakhir, bytes masuk, FPS hasil cek;
- alarm bila kamera terputus;
- tablet & kuesioner *(logika dari branch kuesioner)*: tautan tablet per meja, online/offline, status KSS/SP7 per slot, PVT PRE/POST per subjek, ekspor.

**Halaman tablet (responden)** — rute `/p/`, tampilan dari branch kuesioner (tidak diubah):

- tanpa login; tablet dibuka sekali lewat tautan bertoken per meja;
- layar tunggu → KSS + SP7 saat jadwal tiba → konfirmasi "tersimpan";
- setelah menit 60, otomatis melayani subjek baru di meja itu.

**Halaman PVT** — rute `/pvt/`, tampilan dari branch kuesioner (tidak diubah): akses dengan kode dari dashboard; PVT PRE sebelum shift dimulai, POST sesudah shift selesai.

**Endpoint [Usulan]:**

| Kelompok | Endpoint |
|---|---|
| Waktu | `GET /api/time` |
| Auth | `/api/auth/login`, `/api/auth/logout`, `/api/auth/me` (C4) |
| Admin (`/api/admin`, wajib login) | `/subjects`, `/shifts`, `/shifts/{id}/start`, `/shifts/{id}/stop`, `/shifts/{id}/events`, `/shifts/{id}/segments`, `/shifts/{id}/manifest`, `/stations/status`, `/live-token`; ditambah endpoint admin kuesioner (tablet, kode PVT, ekspor) dari branch kuesioner |
| Tablet & PVT *(port K1–K2)* | Mengikuti halaman yang sudah ada: `/api/participant/...` dan `/api/pvt/...` (daftar di §18) |
| Modul eksternal (mis. audio) | `POST /api/shifts/{id}/events` — mencatat event modul lain (mis. `audio_start`, `audio_stop`) dengan waktu server |
| Internal (hanya `127.0.0.1`) | `/internal/mediamtx/auth`, `/internal/mediamtx/hooks/*` |

CLI: `set-admin-password` (akun bersama). Subjek dan shift dibuat dari dashboard admin. Detail request/response ada di §17.

---

## 10. Keandalan dan crash

"Lebih dari 300 jam tanpa crash" di Video Stream Reference adalah **hasil uji pada setup peneliti tersebut**, bukan jaminan untuk sistem ini. **[Usulan]** Lapisan pengaman:

| Kejadian | Penanganan | Data yang hilang |
|---|---|---|
| FFmpeg berhenti / kamera tersentak | `runOnInitRestart: yes` menyalakan ulang; jeda tercatat via `runOnUnavailable`/`runOnAvailable` | Selama jeda saja |
| MediaMTX crash | systemd `Restart=always`; part fMP4 yang sudah tertulis aman | ≈ 1 part (`recordPartDuration: 1s`) + waktu restart |
| FastAPI crash | systemd restart; state di SQLite; rekaman tetap berjalan karena dikelola MediaMTX | Tidak ada pada video |
| Kabel kamera tercabut | Event + alarm di admin; FFmpeg mencoba lagi otomatis | Selama tercabut |
| WiFi putus | Rekaman tidak terpengaruh; tablet menyimpan jawaban KSS/SP7 lokal (branch kuesioner); live view tersambung ulang | Tidak ada |
| Listrik server padam | **UPS** (usulan) | Tanpa UPS: sejak padam |
| Disk penuh | Cek ruang kosong sebelum start + peringatan di admin | — |

Semua jeda punya timestamp server, sehingga saat labeling diketahui persis bagian mana yang kosong.

---

## 11. Jaringan dan HTTPS

- **[Keputusan]** Caddy dipakai untuk HTTPS.
- **[Usulan]** Caddy dengan `tls internal` (CA lokal Caddy). Root CA hanya dipasang di **laptop admin**; PC ATC tidak disentuh.
- **[Keputusan 21/11, opsi A]** Halaman tablet & PVT (`/p/`, `/pvt/`, `/shared/`, dan API-nya) juga dilayani lewat **HTTP biasa**, agar tablet/HP tidak perlu memasang root CA. Alasannya: jaringan lokal ATC dan data pseudonim. Dashboard admin, login, dan live view tetap HTTPS saja. Server dan tablet memakai WiFi ATC. Rincian: [`deploy_fedora.md`](deploy_fedora.md).
- **[Keputusan 21/11]** Caddy tidak memakai daftar IP: melayani alamat apa pun, dengan sertifikat `tls internal` on-demand (izin dari FastAPI lewat loopback). IP server di WiFi ATC tidak perlu diketahui sebelumnya. **[Usulan]** Minta IP tetap (reservasi DHCP), karena akses tablet tersimpan per alamat.
- **Port di firewalld:** 443/tcp (Caddy HTTPS), 80/tcp (HTTP tablet & PVT), dan 8189/udp (media WebRTC ke laptop admin). Port 8554, 8889, 9997, dan 8000 hanya terikat ke `127.0.0.1`.
- **Risiko WiFi lokasi (harus dicek di tempat):**
  - izin IT untuk menyambungkan server;
  - *client isolation* (perangkat WiFi tidak bisa saling akses);
  - pemblokiran UDP.
  - Cadangan: router portabel milik tim.
  - Bila tersedia, server sebaiknya memakai kabel LAN.

---

## 12. Risiko dan rencana verifikasi

| Uji | Cara / kriteria |
|---|---|
| Obsbot Tiny 2 di Fedora | `v4l2-ctl`: format, mode 16:9 ~480p, ≥ 20 FPS, kedua kamera bersamaan |
| FPS & resolusi rekaman | `ffprobe` per segmen: jumlah frame/durasi ≥ 20 FPS, resolusi sesuai |
| Kualitas untuk analisis mata | Peneliti ML menilai sampel pada beberapa bitrate |
| Beban CPU | 2 × libx264 selama 2 jam; jika berat, evaluasi encoder hardware (VAAPI) |
| Soak test | 2 kamera × 2 jam (+ cadangan 4 jam) tanpa jeda tak tercatat |
| PATCH `record`/`recordPath` | Perilaku pada path aktif (restart atau tidak) |
| Cabut kamera / restart service | Rekaman pulih, jeda tercatat, file sebelumnya utuh |
| Akurasi timestamp | Rekam jam server di layar; selisih tercatat sebagai τ |
| WiFi putus saat KSS/SP7 | Jawaban tersimpan dan terkirim kemudian dengan waktu benar |
| `recordDeleteAfter` | Rekaman masih ada setelah > 24 jam |

---

## 13. Titik integrasi modul audio

> **Status 19/11:** audio kemungkinan batal, tetapi belum final. Tidak ada pekerjaan khusus audio di branch video. Endpoint event generik `POST /api/shifts/{id}/events` (C5) tetap dipertahankan karena tidak khusus audio; untuk sementara wajib login admin.

**[Keputusan]** Audio collection dikerjakan anggota tim lain dengan desain bebas, dan kodenya masuk repo ini di branch terpisah.

**[Usulan]** Yang disediakan platform video agar audio mudah disatukan:

| Disediakan | Keterangan |
|---|---|
| `shift_id` & penugasan | Audio memakai shift yang sama (subjek per meja per waktu, waktu start/stop) |
| Jam acuan | Jam server (chrony). Jika audio direkam **di server**, otomatis sinkron dengan video. Jika di perangkat lain, perlu sinkronisasi jam (mis. NTP ke server) atau penanda bersama |
| Event log | `POST /api/shifts/{id}/events` untuk mencatat `audio_start`/`audio_stop`/gangguan dengan waktu server |
| Folder | Konvensi `recordings/<shift_id>/audio/` |

Alur git yang disarankan: branch `feature/audio` dari `main`, lalu digabung lewat Pull Request setelah kontrak integrasi (tabel di atas) disepakati.

---

## 14. Pertanyaan terbuka

Untuk branch video:

1. **WiFi lokasi:** izin dan karakteristiknya (client isolation, UDP).
2. **Obsbot Tiny 2 di Linux:** mode 16:9 ~480p, dua kamera bersamaan, dan AI tracking tanpa OBSBOT Center (§4) — belum diuji dengan unit Obsbot.
3. **Kontrak integrasi audio:** setelah desain modul audio ditentukan.

Sudah terjawab (rev. 19/11):

- **Port backend kuesioner:** dikerjakan di branch ini oleh pemilik proyek (K1–K3), bukan oleh pembuat branch kuesioner. Tidak ada lagi yang menghambat C5.
- **Skala KSS:** **1–9**, mengikuti tampilan tablet yang tidak diubah.
- **Kuesioner di menit 60:** **[Fakta]** kode branch kuesioner membuat baseline KSS/SP7 untuk semua peserta setiap kali sesi dimulai, lalu periodik tiap 15 menit dari `max(mulai sesi, submit baseline)`. Slot pada/setelah batas akhir sesi tidak ditawarkan (`origin/test-questionnaire:README.md` §9, `src/services/README.md`). **[Usulan]** Perilaku ini dipertahankan: menit 60 = akhir sesi 1 sekaligus awal sesi 2. Subjek yang baru duduk mendapat baseline, dan slot menit 60 sesi 1 tidak ditawarkan.
- **Lokasi halaman statis:** **[Usulan]** `web/participant`, `web/pvt`, `web/shared` (struktur sama dengan branch kuesioner), disajikan Caddy di `/p/` dan `/pvt/`. React admin tetap di `web/src`.
- **Login tablet:** tanpa login (tautan bertoken per meja). **PVT:** di luar shift, PVT-B 3 menit. **Kunci penghubung:** `subject_id`.

---

## 15. Pelajaran dari UI PLTU dan aplikasi ISA

### 15.1 Pola UI PLTU yang diadopsi **[Fakta → Usulan adaptasi]**

| Pola di PLTU | Bukti | Adaptasi di platform ini |
|---|---|---|
| Satu panel per kamera: label `CAM-xx`, badge "● REC" berkedip, border merah, overlay REC di atas video | [`CameraPanel.tsx:96-116`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L96-L116), [`CameraPanel.tsx:249-274`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L249-L274) | Kartu per **meja** dengan indikator REC yang sama |
| Penugasan operator dan pilihan perangkat **dikunci** selama rekaman (ikon gembok) | [`CameraPanel.tsx:161-171`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L161-L171), [`CameraPanel.tsx:176-181`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L176-L181), [`App.tsx:287-291`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L287-L291) | Penugasan subjek & meja tidak bisa diubah saat `recording`; **API juga menolak**, bukan hanya UI |
| Satu perangkat tidak boleh dipakai dua slot | [`useCamera.ts:113-120`](../repo-reference/pltu-data-collection/frontend/src/hooks/useCamera.ts#L113-L120), [`CameraPanel.tsx:184-196`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L184-L196) | Satu meja = satu device (konfigurasi server); satu subjek tidak boleh berada di dua meja pada sesi yang sama |
| Header berisi indikator status (System, jumlah device, REC) | [`Header.tsx:92-107`](../repo-reference/pltu-data-collection/frontend/src/components/Header.tsx#L92-L107) | Header: jam server, status layanan, sisa disk, REC |
| Panel log: entri terbaru di atas, maksimal 50 | [`App.tsx:35-45`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L35-L45), [`LogsPanel.tsx`](../repo-reference/pltu-data-collection/frontend/src/components/LogsPanel.tsx) | Panel event — tetapi sumbernya **event log server** |
| Tombol rekam nonaktif bila tidak ada kamera aktif | [`ControlPanel.tsx:34-41`](../repo-reference/pltu-data-collection/frontend/src/components/ControlPanel.tsx#L34-L41) | Start nonaktif bila stream meja belum `available` |
| Tema gelap berbasis variabel CSS | [`index.css:3-18`](../repo-reference/pltu-data-collection/frontend/src/index.css#L3-L18) | Acuan warna (aksen merah untuk REC, hijau untuk siap) |

### 15.2 Bagian UI PLTU yang diperbaiki atau tidak dibawa **[Fakta]**

| Temuan | Bukti | Di platform ini |
|---|---|---|
| Badge FPS menampilkan `getSettings().frameRate` (nilai yang **diminta**, bukan terukur) | [`useCamera.ts:253-256`](../repo-reference/pltu-data-collection/frontend/src/hooks/useCamera.ts#L253-L256), [`CameraPanel.tsx:119`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L119) | FPS **terukur** dari server (MediaMTX/ffprobe) |
| Label "60 FPS RECORDING" dan `fps = 60` di-hardcode | [`CameraPanel.tsx:272`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L272), [`ControlPanel.tsx:81`](../repo-reference/pltu-data-collection/frontend/src/components/ControlPanel.tsx#L81), [`App.tsx:262-267`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L262-L267) | Label dari konfigurasi + nilai terukur |
| Log hanya disimpan di state browser (hilang saat refresh) | [`App.tsx:22`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L22), [`App.tsx:35-45`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L35-L45) | Event log persisten di server; refresh halaman aman |
| Nama operator berupa teks bebas | [`CameraPanel.tsx:126-172`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L126-L172) | Pilih **`subject_id` terdaftar** |
| Kalibrasi, eye tracking, metrik Drowsiness/Stress | [`App.tsx:75-131`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L75-L131), [`CameraPanel.tsx:277-296`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L277-L296) | **Tidak dibawa** (di luar scope TRL 5) |
| Font dimuat dari Google Fonts | [`index.css:1`](../repo-reference/pltu-data-collection/frontend/src/index.css#L1) | Font lokal/sistem, karena WiFi lokasi belum tentu punya internet |

### 15.3 Aplikasi ISA (Flask) — referensi untuk KSS/SP7/PVT (branch kuesioner)

**[Fakta]** ISA adalah Flask + HTML/JS. Peserta memberi rating 1–5 berlabel ("Sangat Tenang", "Tenang", "Fokus", "Tertekan", "Kewalahan") setiap N menit (default 10), dan hasilnya disimpan ke CSV ([`script.js:18-24`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L18-L24), [`app.py:21-45`](../repo-reference/pltu-data-collection/isa-app/app.py#L21-L45)).

**Layak ditiru** (bila tampilan KSS mengikuti ISA — belum diputuskan, §14):

- alur layar setup → timer → penilaian → selesai ([`script.js:2-7`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L2-L7), [`script.js:104-119`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L104-L119));
- kartu angka besar, **tersimpan otomatis saat diketuk**, popup konfirmasi 2 detik ([`index.html:61-86`](../repo-reference/pltu-data-collection/isa-app/templates/index.html#L61-L86), [`script.js:166-207`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L166-L207));
- getar + bunyi berulang sampai dijawab ([`script.js:150-164`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L150-L164), [`script.js:378-403`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L378-L403));
- Wake Lock agar layar tablet tidak tidur ([`script.js:427-447`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L427-L447)); API ini butuh HTTPS, dan itu sudah dipenuhi Caddy;
- peringatan saat halaman akan ditutup ([`script.js:94-100`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L94-L100)).

**Harus diperbaiki:**

| Masalah ISA | Bukti | Perbaikan |
|---|---|---|
| **Jadwal bergeser:** prompt berikutnya dihitung dari saat menjawab, sehingga interval nyata = 10 menit + waktu menjawab | [`script.js:140-148`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L140-L148), [`script.js:209-221`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L209-L221) | Jadwal KSS/SP7 tetap (fixed grid, + 15·n menit) dihitung server dengan jam server; jangkar final oleh branch kuesioner (§5) |
| Timestamp = waktu server saat diterima, presisi detik, tanpa zona waktu; waktu prompt tampil tidak dicatat | [`app.py:29`](../repo-reference/pltu-data-collection/isa-app/app.py#L29) | `shown_at`, `answered_at`, offset, `received_at` dalam UTC presisi ms (§7) |
| File `notif.wav` tidak ada di `static/`, dan fallback `playBeepLoop()` tidak didefinisikan (yang ada hanya `playBeep`) → notifikasi suara gagal | [`script.js:383`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L383), [`script.js:390-393`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L390-L393), [`script.js:405`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L405) | Sertakan file suara dan uji di tablet asli |
| Session ID dibuat acak di browser, tidak terkait peserta maupun video | [`script.js:370-374`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L370-L374) | Sesi berasal dari server (`shift_id` yang sama dengan video) |
| Gagal kirim hanya `console.error`, tanpa kirim ulang | [`script.js:329-351`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L329-L351) | Antrean IndexedDB + kirim ulang |
| Satu CSV dan statistik global untuk semua sesi/peserta | [`app.py:9-15`](../repo-reference/pltu-data-collection/isa-app/app.py#L9-L15), [`app.py:54-78`](../repo-reference/pltu-data-collection/isa-app/app.py#L54-L78) | Tabel per sesi di database |
| Peserta bisa menekan "End Session" sendiri | [`index.html:43`](../repo-reference/pltu-data-collection/isa-app/templates/index.html#L43) | Shift hanya dikendalikan peneliti |

### 15.4 Pola backend PLTU yang diadopsi

- **Manifest JSON per sesi** di folder rekaman (PLTU: `metadata.json` [`main4.py:431-434`](../repo-reference/pltu-data-collection/backend/main4.py#L431-L434), `session_summary.json` [`storage_service.py:254-277`](../repo-reference/pltu-data-collection/backend/storage_service.py#L254-L277)). **[Usulan]** Ditulis per shift saat finalisasi, berisi penugasan subjek per meja per waktu, waktu start/tukar/stop, daftar segmen, dan event. Dengan begitu folder dataset tetap bisa dipahami tanpa database.
- **Cek ruang disk** dengan `shutil.disk_usage` ([`storage_service.py:322-336`](../repo-reference/pltu-data-collection/backend/storage_service.py#L322-L336)). **[Usulan]** Ditampilkan di header admin; Start ditolak bila sisa disk di bawah ambang.
- **Kamera virtual untuk uji tanpa kamera** (`VirtualCameraManager`, [`camera_manager.py:246-318`](../repo-reference/pltu-data-collection/backend/camera_manager.py#L246-L318)). **[Usulan]** Idenya dipakai lewat sumber uji FFmpeg di mode pengembangan Windows (§17.4).

---

## 16. Spesifikasi UI admin (Fase 1)

**Prinsip [Keputusan + Usulan]:**

- Bahasa Indonesia; dipakai di laptop tim.
- Semua state berasal dari server, sehingga refresh, buka tab baru, atau ganti laptop tetap aman.
- Waktu yang ditampilkan adalah **jam server**. Zona waktu tampilan dapat dikonfigurasi (default `Asia/Jakarta`); penyimpanan selalu UTC.
- Aksi berisiko (Stop) memakai dialog konfirmasi.

| Layar | Isi |
|---|---|
| **Login** | Username + password akun bersama |
| **Monitor** (beranda) | **Header:** nama sistem, jam server berjalan (detik), indikator REC global, sisa disk, status MediaMTX.<br>**Kepala shift:** label & ID shift, sesi ke-1/2, hitung mundur ke akhir sesi 1 (menit 60), tombol "Pergantian selesai" saat masa pergantian, dan hitung mundur auto-stop (awal sesi 2 + 60 menit), tombol **Mulai shift / Hentikan shift** (Hentikan dengan konfirmasi).<br>**Dua kartu meja berdampingan**, masing-masing berisi: live view WHEP 16:9; label "Meja 1/2"; status (`Kamera tidak terhubung` / `Siap` / `Merekam` / `Terputus saat merekam`); **subjek yang sedang di meja**; durasi rekam berjalan; jumlah dan total ukuran segmen; FPS terukur; status tablet & KSS/SP7 meja itu.<br>**Panel event** terbaru (polling ±2 detik) |
| **Shift** | Daftar shift (filter status); buat shift (label, subjek A → meja 1, subjek B → meja 2; sesi 2 otomatis kebalikannya); detail shift: penugasan per waktu, timeline event, daftar segmen per meja, PVT PRE/POST, unduh manifest JSON & ekspor kuesioner |
| **Subjek** | Daftar + buat `subject_id` (dibuat sistem), catatan non-PII opsional |
| **Tablet & PVT** *(dari branch kuesioner)* | Tautan tablet per meja (dibuat ulang bila hilang), status online, kode akses PVT |
| **Sistem** | Status path MediaMTX (`available`, `inboundBytes`, `readers`), ruang disk, versi komponen, jam server |

**[Fakta C8] Implementasi Monitor:**
- **Kartu meja:** status dihitung dari stream MediaMTX dan shift aktif: `Kamera tidak terhubung` / `Siap` / `Merekam` / `Terputus saat merekam` (disertai waktu `stream_unavailable` terakhir). Isi kartu: subjek saat ini (atau "Masa pergantian operator"), durasi rekam sejak segmen pertama, jumlah segmen & ukuran, codec/resolusi, **bitrate** masuk dan frame error.
- **FPS:** Control API MediaMTX v1.21.3 **tidak menyediakan penghitung frame** (hanya `inboundBytes`, `inboundFramesInError`, `inboundRTPPackets*`). Karena itu Monitor menampilkan bitrate (dari selisih `inboundBytes`) sebagai indikator kesehatan, dan FPS diukur dari file segmen dengan ffprobe di C10.
- **Kolom tablet & KSS/SP7** di kartu meja diisi di K3 (status tablet + form aktif/jadwal berikutnya penghuni meja; [`arsitektur_kuesioner.md`](arsitektur_kuesioner.md) §7).
- **Uji E2E 2026-11-19:** FFmpeg meja2 dimatikan dua kali saat merekam. Kartu berubah menjadi "Terputus saat merekam" lalu kembali "Merekam" setelah ±5 dtk (FFmpeg dinyalakan ulang MediaMTX). Meja1 tidak terganggu. Segmen meja2 terpecah tiga dengan jeda tercatat (`stream_unavailable`/`stream_available`) di event log dan manifest.

**Aturan tombol & penguncian [Usulan]:**

- **Mulai shift** nonaktif bila: stream salah satu meja belum `available`, belum ada shift `prepared`, ada shift lain yang sedang merekam, atau sisa disk di bawah ambang.
- Penugasan subjek suatu shift tidak dapat diubah setelah `recording`.
- Live view tersambung ulang otomatis bila putus. Live view **tidak memengaruhi** rekaman.

**Halaman tablet `/p/` dan PVT `/pvt/`** — disalin dari `origin/test-questionnaire:web/participant` dan `web/pvt` tanpa mengubah tampilan (K1–K2).

---

## 17. Panduan implementasi

### 17.1 Teknologi **[Keputusan/Usulan]**

Versi pustaka dipin saat implementasi.

| Lapisan | Pilihan | Alasan |
|---|---|---|
| Backend | Python 3 + **FastAPI** + Uvicorn (**1 worker**) | Pola tim (PLTU/multimodal). Satu worker cukup untuk 2 meja dan menghindari konflik state & tulis SQLite |
| Database | **SQLite** (mode WAL) + SQLAlchemy 2 + Alembic | Keputusan. Satu server, beban kecil; skema bisa dimigrasikan |
| Client MediaMTX | `httpx2` (penerus `httpx`) ke Control API `127.0.0.1:9997` | Async, tidak memblokir event loop (kebalikan P9) |
| Frontend | **React + Vite + TypeScript**, react-router | Keputusan; pola PLTU |
| Live view | Klien WHEP minimal (`RTCPeerConnection` + `fetch` SDP) | Tanpa dependensi tambahan |
| Media | **MediaMTX v1.21.3**, **FFmpeg** dengan `libx264` | Keputusan. Di Fedora, cek dengan `ffmpeg -encoders \| grep libx264`; paket FFmpeg bawaan Fedora mungkin tanpa encoder H.264, sehingga perlu paket dari repositori lain (mis. RPM Fusion) |
| HTTPS | **Caddy** (`tls internal`) | Keputusan |
| Waktu | **chrony** | Jam server sebagai acuan |
| Layanan | **systemd** (`Restart=always`) untuk MediaMTX, FastAPI, Caddy | Pulih otomatis (§10) |

### 17.2 Struktur folder **[Usulan]**

```
atc-data-collection/
├── server/
│   ├── app/
│   │   ├── main.py              # FastAPI app, router, startup
│   │   ├── config.py            # pydantic-settings (env)
│   │   ├── db.py, models.py, schemas.py
│   │   ├── routers/
│   │   │   ├── auth.py          # login akun bersama (cookie HttpOnly)
│   │   │   ├── admin.py         # subjek, shift, start/stop, stations, system, live-token
│   │   │   ├── time.py          # GET /api/time
│   │   │   ├── internal.py      # /internal/mediamtx/auth & hooks (hanya 127.0.0.1)
│   │   │   ├── events.py        # POST /api/shifts/{id}/events (modul eksternal)
│   │   │   └── participant.py, pvt.py  # endpoint halaman tablet/PVT (logika kuesioner, §18)
│   │   ├── services/
│   │   │   ├── mediamtx.py      # client Control API (PATCH path, get status)
│   │   │   ├── shifts.py        # state machine shift + tukar subjek menit 60
│   │   │   ├── events.py        # tulis session_events
│   │   │   └── storage.py       # path rekaman, manifest, cek disk
│   │   └── cli.py               # set-admin-password, dll.
│   ├── alembic/
│   └── tests/
├── web/
│   └── src/
│       ├── pages/admin/         # Login, Monitor, Shift, Subjek, Tablet & PVT, Sistem
│       │                        # (halaman statis /p/ dan /pvt/ dari branch kuesioner; lokasi final §14)
│       ├── components/          # StationCard, LiveView, EventPanel, Header, ...
│       └── lib/                 # api.ts, whep.ts, time.ts
├── deploy/
│   ├── mediamtx.yml             # produksi (Fedora, v4l2)
│   ├── mediamtx.dev.yml         # pengembangan (Windows, kamera virtual)
│   ├── Caddyfile
│   └── systemd/                 # atc-api.service, mediamtx.service
├── tools/
│   └── check_recording.py       # ffprobe: FPS, durasi, jeda antar-frame per segmen
├── .env.example
└── docs/ARCHITECTURE.md
```

### 17.3 Konfigurasi (environment) **[Usulan]**

| Variabel | Contoh | Fungsi |
|---|---|---|
| `ATC_DATA_DIR` | `/srv/ATC` | Akar data |
| `ATC_RECORDINGS_DIR` | `/srv/ATC/recordings` | Akar rekaman (harus sama dengan dasar `recordPath`) |
| `ATC_DB_PATH` | `/srv/ATC/data/atc.sqlite3` | Database |
| `ATC_SECRET_KEY` | (acak) | Tanda tangan cookie/token |
| `ATC_STATIONS` | `meja1,meja2` | Daftar path MediaMTX |
| `MEDIAMTX_API_URL` | `http://127.0.0.1:9997` | Control API |
| `ATC_DISPLAY_TZ` | `Asia/Jakarta` | Zona waktu tampilan |
| `ATC_MIN_FREE_DISK_GB` | `20` | Ambang tolak Start |
| `ATC_SESSION_MIN` | `60` | Durasi sesi **acuan** (rev. 24/11): Monitor memberi tanda bila sesi sudah sepanjang ini. Tidak ada pergantian otomatis |
| `ATC_SHIFT_MAX_HOURS` | `8` | Batas pengaman shift (1–24 jam): auto-stop = segmen pertama + batas (rev. 24/11) |
| `ATC_TEST_MODE` | `false` | Mode uji: izinkan durasi sesi acuan dan batas shift dipercepat per shift (`session_duration_min`, `max_duration_min`) dan beri label uji pada data |

`ATC_HANDOVER_TIMEOUT_S` (masa pergantian otomatis, model 19/11) dihapus 24/11; bila masih ada di file env, nilainya diabaikan.

Variabel untuk KSS/SP7/PVT (mis. interval 15 menit) ditambahkan bersama logika kuesioner.

### 17.4 Mode pengembangan di Windows **[Keputusan + Usulan]**

- MediaMTX dan FFmpeg tersedia untuk Windows; konfigurasi memakai `deploy/mediamtx.dev.yml`.
- **Kamera virtual:** `runOnInit` menjalankan FFmpeg dengan sumber uji `lavfi testsrc2` (848×480, 30 fps) ditambah overlay jam lokal (`drawtext`). Overlay jam ini sekaligus alat uji akurasi timestamp (§7).
  - **[Fakta]** Panduan generic-webcams menyebut `dshow` untuk webcam di Windows, jadi webcam laptop juga bisa dipakai saat pengembangan.
- Hook memakai `curl` (tersedia bawaan di Windows 10 versi baru). Jika tidak tersedia, hook diganti skrip kecil.
- Tanpa Caddy saat pengembangan: Vite dev server mem-proxy `/api` → FastAPI dan `/live` → MediaMTX.
- Yang **hanya bisa diuji di Fedora:** v4l2/Obsbot, `/dev/v4l/by-path`, systemd, firewalld, chrony.

### 17.5 State machine shift **[Usulan]** (rev. 19/11; sebelumnya per sesi)

```mermaid
stateDiagram-v2
  [*] --> prepared: buat shift (penugasan seq 1)
  prepared --> recording: Start shift (PATCH record=true kedua meja berhasil)
  recording --> recording: Ganti sesi (klik peneliti) — seq k ditutup, seq k+1 dibuka, meja ditukar (tanpa PATCH)
  recording --> stopping: Stop manual ATAU auto-stop (segmen pertama + batas shift; PATCH record=false kedua meja)
  stopping --> finalized: hook segment-complete terakhir tiap meja diterima + manifest ditulis
  prepared --> cancelled: dibatalkan sebelum rekam
  recording --> error: PATCH/MediaMTX gagal berulang
  stopping --> error: segmen terakhir tidak tuntas dalam batas waktu
```

**Aturan:**

- Maksimal satu shift `recording`/`stopping` pada satu waktu.
- Satu subjek tidak boleh berada di dua meja pada seq yang sama.
- Kamera terputus saat `recording` **tidak** mengubah status; yang dicatat adalah event `stream_unavailable` dan `stream_available` (per meja), serta flag "terputus" di kartu meja.

**Start shift:**

1. Validasi aturan di atas + cek disk + cek stream kamera **wajah** kedua meja `available` (kamera atas opsional, 28/11).
2. Catat event `shift_start_requested`.
3. PATCH tiap kamera (wajah wajib, atas opsional; 28/11): `record: true` dan `recordPath` = `<ATC_RECORDINGS_DIR>/<shift_id>/%path_%Y-%m-%d_%H-%M-%S-%f_%z` (wajib memuat `%path`, §5; `_%z` agar jam lokal di nama file punya zona waktu, §6 hasil uji C6). Setelah finalisasi, folder dirapikan (lihat di bawah).
**Folder rekaman (keputusan 22/11).** Selama merekam, MediaMTX menulis ke `<ATC_RECORDINGS_DIR>/<shift_id>/<meja>_<waktu>.mp4`. Nama folder = ID shift dipakai hook untuk mengenali shift. Setelah finalisasi berhasil, file **dipindah** (rename di disk yang sama: tanpa menyalin, isi tidak berubah) ke:
```
recordings/2026-11-22_SHIFT_1/
├── manifest.json
├── Sesi1/
│   ├── Meja1/
│   │   ├── Wajah/  meja1_2026-11-22_segmen1.mp4 … segmen4.mp4
│   │   └── Atas/   meja1_atas_2026-11-22_segmen1.mp4 …
│   └── Meja2/ …
└── Sesi2/ …
```
- **Subfolder per kamera (28/11):** `Wajah` (path `meja1`) dan `Atas` (path `meja1_atas`). Folder `Atas` hanya ada bila kamera atas merekam.
- **Potong saat Ganti sesi (28/11):** saat tombol Ganti sesi ditekan, rekaman semua kamera dipotong (`record:false` lalu `record:true`, `recordPath` sama; path tidak di-restart). File sesi baru mulai tepat setelah pergantian, timer segmen 15 menit MediaMTX mulai lagi dari situ, dan nomor segmen mulai dari 1 lagi tiap sesi. Contoh Ganti sesi di menit 50: `Sesi1` berisi segmen1–4 (segmen4 = menit 45–50), `Sesi2` mulai dari segmen1.
  - **[Fakta, uji server 28/11]** Jeda antara file lama dan file baru ±0,27 dtk (perekam baru mulai di keyframe berikutnya, `-g 30`). Jeda ini jatuh saat operator sedang pindah kursi.
  - Gagal memotong tidak membatalkan Ganti sesi: dicatat di event `recording_cut` (`errors`), dan verifikasi tiap 5 dtk menyalakan lagi kamera yang terlanjur berhenti.
  - **[Fakta, uji server 28/11]** Mengubah field `runOn*` lewat API me-restart path (kamera tersambung ulang); `record`/`recordPath` tidak. Karena itu lifecycle hanya pernah mengubah `record` dan `recordPath`.
- Nama folder = tanggal mulai shift (WIB) + label shift (spasi → `_`; bila sudah dipakai ditambah `_2`).
- Segmen masuk ke folder sesi tempat ia **mulai** (rev. 24/11: batas sesi k = waktu Ganti sesi ke-k, jadi folder bisa `Sesi1` … `SesiN`). Shift sebelum 28/11 belum dipotong saat Ganti sesi, jadi segmennya bisa melintasi pergantian; waktu persisnya ada di manifest (`assignments`, event `session_changed`). Model lama: segmen yang mulai sebelum akhir sesi 1 (menit 60) → `Sesi1`, selainnya → `Sesi2`, dan masa pergantian ada di awal segmen pertama `Sesi2`.
  - Batas ini diberi toleransi 5 detik. **[Fakta, uji 22/11]** Segmen batas meja2 mulai 0,16 ms *sebelum* `swap_at`, dan sempat masuk Sesi1 sebelum aturan ini diperbaiki.
  - `organize-recordings` juga membetulkan shift yang sudah dirapikan: hanya file yang lokasinya salah yang dipindah.
- **[Fakta, uji 22/11, model lama]** Potongan 15 menit jatuh tepat di batas menit 60, karena `swap_at` = segmen pertama + 60 menit. Dengan Ganti sesi manual, batas sesi umumnya jatuh di tengah segmen.
- Waktu mulai asli tiap segmen tetap tercatat (`file_start_at` di manifest), dan pemetaan nama lama → baru ada di event `recording_organized`.
- Bila ada file yang gagal dipindah, file itu tetap di folder ID shift dan masalahnya dicatat. Shift tetap `finalized`.
- Shift yang selesai sebelum fitur ini ada dirapikan dengan `python -m app.cli organize-recordings` (idempoten).

**Format file [Fakta, uji 22/11].** MediaMTX v1.21.3 hanya menerima `recordFormat` `fmp4` atau `mpegts`; `mkv` ditolak (`invalid record format 'mkv'`). MP4/MKV hanya *container*: isi videonya H.264 yang sama, tanpa kompresi ulang. fMP4 dipertahankan karena potongan yang sudah tertulis tetap bisa diputar walau listrik mati di tengah rekaman.

4. Bila PATCH salah satu meja gagal: batalkan meja yang sudah merekam (`record: false`), catat error, dan tampilkan alasannya. Shift tidak berjalan dengan satu meja saja. **[Keputusan 19/11]** **[Fakta C7]** Implementasi: start dibatalkan dan shift **kembali `prepared`** (event `shift_start_failed`, `error_message` terisi), sehingga bisa di-start ulang setelah penyebabnya beres. Segmen yang sempat terbentuk tetap tercatat lewat hook.
5. Status menjadi `recording`, `start_requested_at` diisi waktu server.
6. Hook `segment-create` pertama menetapkan `first_segment_at`, memulai sesi 1 (`starts_at` seq 1), dan memasang `auto_stop_at = first_segment_at + max_duration_min` (rev. 24/11; bawaan `ATC_SHIFT_MAX_HOURS` × 60).

**Ganti sesi [Keputusan 24/11]** (`POST /api/admin/shifts/{id}/next-session`, body `{expected_seq}`):

1. Hanya saat `recording` dan sesi berjalan (segmen pertama sudah tiba); selain itu 409.
2. Dalam satu transaksi: `ends_at` semua penugasan seq `k` = waktu klik; penugasan seq `k+1` dibuat dengan subjek **bertukar meja** dan `starts_at` = waktu yang sama (tanpa jeda); `sessions_per_shift = k+1`; event `session_changed` (`from_seq`, `to_seq`, `session_duration_s`, `previous`, `next`).
3. `expected_seq` = sesi yang dilihat peneliti. Klik ganda/retry aman: bila sesi sudah `expected_seq + 1`, permintaan dianggap terlaksana (idempoten); nilai lain ditolak 409 agar dua klik tidak melompati sesi.
4. **Tidak ada** panggilan ke MediaMTX; rekaman berjalan terus. Tablet membaca penghuni baru pada polling berikutnya; form `IN_PROGRESS` operator lama menjadi `INCOMPLETE` setelah grace 5 menit.
5. `auto_stop_at` tidak berubah.

**Pergantian sesi (menit 60) [Keputusan 19/11, digantikan 24/11]:**

1. Timer server pada `swap_at`: `ends_at` penugasan seq 1 diisi `swap_at`. Event `handover_started` (fase `handover`).
2. Sesi 2 dimulai saat peneliti menekan **Pergantian selesai** (`POST /api/admin/shifts/{id}/handover-done`, waktu = klik), atau otomatis pada `swap_at + ATC_HANDOVER_TIMEOUT_S` (waktu = batas). `starts_at` seq 2 diisi; event `handover_completed` mencatat `source` (manual/otomatis) dan `handover_duration_s`. Klik ulang aman (idempoten).
3. **Tidak ada** panggilan ke MediaMTX. Rekaman berjalan terus.
4. Selama masa pergantian tidak ada penghuni meja, sehingga tablet menampilkan layar tunggu. Setelah sesi 2 dimulai, tablet membaca penghuni baru pada polling berikutnya.
5. Saat sesi 2 dimulai, `auto_stop_at` diperbarui menjadi **awal sesi 2 + N** (keputusan 19/11), sehingga kedua sesi sama-sama N menit penuh. Total shift = 2N + lama pergantian.

**Stop:**

1. Catat event `stop_requested`.
2. PATCH `record: false` kedua meja, status menjadi `stopping`. Penugasan yang masih terbuka ditutup pada waktu stop.
3. Tunggu hook `segment-complete` tiap meja.
4. Tulis manifest JSON, status menjadi `finalized`.

**Auto-stop [Keputusan: auto-stop + bisa diinterupsi; detail = Usulan]:**

- **Durasi (rev. 24/11):** batas pengaman `max_duration_min` (bawaan `ATC_SHIFT_MAX_HOURS` = 8 jam) sejak segmen pertama, disimpan per shift. Di mode uji, batas dan durasi sesi acuan boleh dipercepat dan data diberi label uji. Model lama: 2 sesi × `ATC_SESSION_MIN`.
- **Timer mulai** dari rekaman yang terbukti aktif, yaitu hook `segment-create` pertama, bukan dari klik Start.
- **Batas waktu = jam dinding:** jeda karena kamera terputus **tidak memperpanjang** shift, karena jadwal eksperimen tetap; jedanya tetap tercatat di event log.
- **Ketahanan:** `auto_stop_at` (dan pada model lama `swap_at`) disimpan di database. Timer berjalan di server (bukan di browser) dan dipulihkan saat FastAPI restart. Bila restart melewati salah satunya, aksi dijalankan segera dengan waktu efektif = waktu terjadwal, dan event mencatat keterlambatan **[Keputusan 19/11]**.
- **Satu prosedur stop:** stop manual dan otomatis memakai prosedur stop yang sama (idempoten). Event membedakan `stop_reason`: `manual` / `auto_duration` / `error`.

**Rekonsiliasi saat startup [Usulan]:** ketika FastAPI menyala, setiap shift `recording`/`stopping` dicocokkan dengan status MediaMTX (Control API) dan file segmen di disk. Event yang terlewat dicatat sebagai `reconciled`, lalu timer tukar dan auto-stop dipasang ulang.

**[Fakta C7] Implementasi** (`server/app/services/lifecycle.py`, loop latar tiap 1 detik di proses FastAPI):

| Mekanisme | Nilai | Perilaku |
|---|---|---|
| Jadwal dari segmen pertama | — | Dipasang sekali secara atomik (UPDATE bersyarat). Waktu = waktu mulai dari nama file segmen (`%z`), bukan waktu klik |
| Cadangan bila hook segmen pertama tidak datang | 30 dtk | Jadwal dipasang dari segmen paling awal di DB, atau dari waktu Start. Shift tidak pernah merekam tanpa auto-stop |
| Cek MediaMTX masih merekam | tiap 5 dtk | Bila `record` kembali `false` (MediaMTX restart), PATCH ulang + event `recording_resumed` |
| Jeda setelah `record:false` | 3 dtk | Memberi waktu hook segmen terakhir masuk |
| Batas menunggu segmen terakhir | 60 dtk | Segmen yang hook-nya tidak datang ditutup dari data disk (event `segment_completed_from_disk`). File hilang, atau MediaMTX tidak bisa dipastikan berhenti, berarti status **`error`**, bukan `finalized` |
| Manifest | `recordings/<tanggal>_<label>/manifest.json` setelah dirapikan (`recordings/<shift_id>/manifest.json` bila `error`) | Ditulis atomik saat finalisasi (juga saat `error`, sebagai jejak). Juga tersedia di `GET /api/admin/shifts/{id}/manifest` |

**[Fakta — uji E2E C7, 2026-11-19]** MediaMTX dev + 2 kamera virtual, shift mode uji 2 × 1 menit: satu file per meja ±120,5 dtk (3615/3617 frame @ 30 fps, 848×480) yang mencakup kedua sesi tanpa jeda; tukar subjek 0,23 dtk setelah jadwal; auto-stop 0,5 dtk setelah jadwal; `finalized` + manifest 3–4 dtk kemudian. Uji pertama menemukan race (hook segmen pertama kedua meja berselisih 7 ms, sehingga jadwal terpasang dua kali). Masalah ini diperbaiki dengan UPDATE atomik, dan uji ulang menunjukkan `recording_started` tepat satu kali.

**[Fakta — uji E2E auto-stop baru, 2026-11-19]** Shift uji 2 × 1 menit, "Pergantian selesai" diklik ±7 dtk setelah sesi 1 berakhir: sesi 1 = 60,0 dtk, sesi 2 = 60,0 dtk penuh. Auto-stop sementara (menit 4) disesuaikan saat sesi 2 dimulai; video per meja 128 dtk menerus.

**[Fakta — uji E2E masa pergantian, 2026-11-19, aturan auto-stop sebelumnya]** Shift uji 2 × 1 menit: sesi 1 berakhir 0,35 dtk setelah menit 1; "Pergantian selesai" diklik 8 dtk kemudian, sehingga `handover_duration_s` = 8,18 dan sesi 2 tercatat dari waktu klik sampai auto-stop di menit 2. Video tetap satu file menerus per meja (120,7 dtk).

**Pemetaan hook ke shift:** shift dibaca dari `MTX_SEGMENT_PATH` (karena `recordPath` memuat `shift_id`) dan meja dari `MTX_PATH`. Cara ini lebih andal daripada menebak dari nama meja saja.

### 17.6 API Fase 1 **[Usulan]**

| Method & path | Body → Respons |
|---|---|
| `POST /api/auth/login` | `{username, password}` → set cookie sesi |
| `POST /api/auth/logout` | — |
| `GET /api/auth/me` | → `{username, role}` (cek status login) |
| `GET /api/time` | → `{t1, t2}` (UTC ms; dipakai juga oleh tablet nanti) |
| `GET /api/ui-config` | → `{stations, display_tz, session_min, shift_max_hours, test_mode}` (publik, tidak rahasia; C8; rev. 24/11) |
| `GET/POST /api/admin/subjects` | `{note?}` → `{subject_id: "SUB-XXXXXX", ...}` |
| `GET/POST /api/admin/shifts` | `{label, note?, assignments: {meja1: subject_id, meja2: subject_id}, session_duration_min?, max_duration_min?}` → shift `prepared` + penugasan seq 1 (rev. 24/11). `GET ?status=` untuk filter. `session_duration_min`/`max_duration_min` selain bawaan hanya diterima di mode uji (shift diberi `test_mode`) |
| `GET /api/admin/shifts/{id}` | → detail, status, penugasan, `current_seq`, `current_session_started_at`, `sessions_per_shift`, `max_duration_min`, `auto_stop_at` (`swap_at` hanya terisi pada shift model lama) |
| `POST /api/admin/shifts/{id}/cancel` | → `cancelled` (hanya dari `prepared`; idempoten) — C5 |
| `POST /api/admin/shifts/{id}/start` · `/stop` (C7) | → status baru / error berisi alasan (mis. "stream meja1 belum tersedia") |
| `POST /api/admin/shifts/{id}/next-session` (rev. 24/11) | `{expected_seq}` → Ganti sesi: operator bertukar meja, sesi `expected_seq + 1` dimulai sekarang (409 bila tidak merekam/sesi belum mulai/`expected_seq` basi; idempoten terhadap klik ganda). Menggantikan `handover-done` |
| `GET /api/admin/shifts/{id}/events` · `/segments` · `/manifest` | → daftar / file JSON |
| `GET /api/admin/stations` | C5: `{name, label}` dari `ATC_STATIONS`. Mulai C6 ditambah per meja: `available`, subjek saat ini, shift aktif, durasi, segmen, `inboundBytes`, FPS terukur |
| `GET /api/admin/system` | → disk, versi, jam server |
| `GET /api/admin/events?after_id=&limit=` | → event semua shift & meja, urut naik menurut id. Tanpa `after_id`: `limit` event terakhir (default 50). Dipakai panel event Monitor (polling 2 dtk, C8) |
| `POST /api/admin/live-token` | → `{token, expires_at}` untuk WHEP |
| `POST /api/shifts/{id}/events` | Event modul lain (audio, kuesioner), dengan waktu server. Otorisasi untuk tablet/modul ditambahkan oleh modul pemakainya (§18) |
| Endpoint kuesioner/PVT | Lihat §18.3 |
| `POST /internal/mediamtx/auth` | Payload auth MediaMTX → 200/401 |
| `POST /internal/mediamtx/hooks/{available,unavailable,segment-create,segment-complete}` | Query dari hook → 204 |

### 17.7 Urutan pengerjaan dan kriteria selesai **[Usulan]**

| Milestone | Isi | Kriteria selesai |
|---|---|---|
| **M0** Kerangka & dev | Struktur repo, MediaMTX dev + kamera virtual, FastAPI `/api/time`, Vite app | Live view kamera virtual tampil di browser via WHEP |
| **M1** Data & akses | Model + migrasi, login akun bersama, CRUD subjek & shift | Shift `prepared` dibuat dari UI |
| **M2** Kontrol rekaman | Client Control API, start/stop shift, masa pergantian, hook, segmen, event, manifest | Shift uji 2 × 1 menit di kamera virtual → rekaman menerus per meja di `<shift_id>/`, `handover_started` di menit 1, `handover_completed` saat klik/batas, auto-stop di menit 2, segmen & event lengkap |
| **M3** UI Monitor | Kepala shift, 2 kartu meja, live view, status, start/stop shift, panel event, header | Alur lengkap bisa dijalankan dari UI tanpa terminal |
| **M4** Ketahanan | Matikan paksa FFmpeg/MediaMTX/FastAPI saat rekam, cek disk, unit systemd, Caddy | Rekaman pulih dan jeda tercatat (§10) |
| **M5** Deploy & uji lapangan | Fedora + 2 Obsbot (§4), firewalld, chrony, soak 2 × 2 jam, uji timestamp, `tools/check_recording.py` | Semua uji §12 lulus |
| **M3b** Kuesioner & PVT | Port halaman tablet/PVT + logika kuesioner ke FastAPI (K1–K3) | Checklist bagian K lulus di dev; tampilan tablet identik dengan branch kuesioner |
| Branch lain | Audio | Dikerjakan di branch audio (§13) |

### 17.8 Pengujian **[Usulan]**

- **Unit/API:** `pytest` dengan client MediaMTX di-*mock* (state machine, aturan penguncian, pemetaan hook).
- **Integrasi:** MediaMTX dev + kamera virtual (start/stop nyata, file nyata).
- **Rekaman:** `tools/check_recording.py` (ffprobe) memeriksa FPS rata-rata, durasi, dan jeda antar-frame > ambang per segmen.

---

## 18. Integrasi dengan branch lain (kuesioner & audio)

**[Keputusan]** Satu repo, satu deploy. **Backend induk = FastAPI** (rev. 19/11): satu database (SQLite + Alembic), satu login admin, satu dashboard admin. Branch `video-collection` mengerjakan seluruh sistem: pipeline video, subjek, shift, dashboard admin, serta port kuesioner/PVT dari branch `test-questionnaire` (tampilan responden tidak diubah). Audio di branch audio. Semuanya di-merge ke `main`.

### 18.1 Kondisi branch `test-questionnaire` saat ini **[Fakta, dicek 2026-11-19]**

Sumber: `origin/test-questionnaire` (commit `b62b2d6` 17/11 dan `9513428` 18/11).

| Hal | Isi |
|---|---|
| Stack | Node.js tanpa dependency (`node:http`, `node:sqlite`, `node:test`), port 8787, migrasi SQL `migrations/001..008`, halaman statis `web/participant`, `web/researcher`, `web/pvt`, `web/shared` |
| Hubungan dengan video | Mengasumsikan video direkam aplikasi Electron + FFmpeg `../pilot/` (sistem lama). Dashboard peneliti **tidak mengontrol video**; rekaman hanya ditautkan dengan membaca `pilot/results/raw/*/meta.json` (`src/services/recordings.js`) |
| Dampak ke repo | Branch dibuat dari `c0dbe99`, tetapi **menghapus** `server/`, `web/src/`, `deploy/`, `tools/`, dan dokumen video. **Merge apa adanya akan menghilangkan pipeline video** |
| Model data | `subjects` (`SUB-XXXXXX`), `shifts` (tepat 2 sesi), `sessions` (DRAFT/ACTIVE/CLOSED, default 60 menit, tutup otomatis), `tablets` (`TABLET-N`, satu subjek per tablet), `assessments` (KSS 1–9, SP7 1–7), `reminders`, `pvt_results`/`pvt_trials` (PVT-B 3 menit, PRE/POST per shift + subjek) |
| Alur sesi 2 | Peneliti menukar peserta antar tablet secara **manual**, lalu menekan "Mulai sesi 2". Ini berbeda dari keputusan 19/11 (tukar otomatis, tanpa klik) |
| Auth | Peneliti: satu `RESEARCHER_API_KEY` (Bearer). Tablet: tautan bertoken (hash SHA-256 di DB). PVT: kode akses → token per perangkat |
| Tes | 84 tes `node:test` + e2e + UI headless (menurut README branch tersebut) |

### 18.2 Pembagian kerja **[Keputusan 19/11]**

Seluruh sistem dikembangkan pemilik proyek di branch `video-collection`. Pembuat branch kuesioner membuat kuesioner karena nantinya ia memegang model dan labeling; kodenya dipakai sebagai referensi. Sistem utama mengikuti dokumen ini serta referensi PLTU & multimodal.

| Bagian | Dikerjakan di | Catatan |
|---|---|---|
| Pipeline video, MediaMTX, hook, segmen, manifest | Branch ini | — |
| Subjek, shift, penugasan meja, tukar otomatis menit 60 | Branch ini | Menggantikan `subjects`/`shifts`/`sessions` versi Node |
| Dashboard admin (React) | Branch ini | Fitur dashboard peneliti Node (tablet, KSS/SP7 per tablet, PVT, ekspor, audit) dilebur ke sini |
| Login admin (cookie, C4) | Branch ini | Menggantikan `RESEARCHER_API_KEY` |
| Halaman tablet `/p/` dan PVT `/pvt/` | Disalin dari branch kuesioner | **Tidak diubah**, baik tampilan maupun perilakunya |
| Logika KSS/SP7 (scheduler, reminder, tunda, status) & PVT-B (validasi, metrik) | Branch ini (port ke Python) | Perilaku **sama persis** dengan branch kuesioner (sisi tablet). Tes Node menjadi spesifikasi tes `pytest`. Yang disesuaikan hanya titik sambung ke sisi admin: subjek/shift/tablet diambil dari tabel video, dan awal/akhir sesi digerakkan oleh tukar subjek menit 60 dan auto-stop |
| Tabel kuesioner | Branch ini | File model sendiri (mis. `server/app/models_questionnaire.py`), FK ke `subjects`/`shifts`/`stations` |

### 18.3 Endpoint yang dibutuhkan halaman tablet & PVT **[Fakta → Usulan]**

**[Fakta]** Daftar ini diambil dari router Node (`origin/test-questionnaire:src/app.js`). **[Usulan]** FastAPI menyediakan path dan bentuk respons yang sama, sehingga tampilan halaman statis tidak berubah.

| Pemakai | Endpoint |
|---|---|
| Halaman tablet (token tablet) | `GET /api/participant/me/status`; `POST /api/participant/assessments/{id}/start` · `/submit` · `/defer` · `/resume`; `POST /api/participant/reminders/{id}/ack` |
| Halaman PVT (kode → token perangkat) | `POST /api/pvt/session`; `GET /api/pvt/config`; `GET /api/pvt/shifts`; `GET /api/pvt/shifts/{shiftId}/subjects[/{subjectId}]`; `POST /api/pvt/results` |
| Dashboard admin (pengganti dashboard peneliti Node) | subjek, shift (start/end), tablet (tambah/hapus/token), kode akses PVT, status/ekspor/audit sesi. `POST /api/tablets/swap` dan `POST /api/shifts/{id}/next` **tidak diperlukan lagi**, karena tukar subjek berjalan otomatis di menit 60 |

**[Usulan] Penghuni tablet:** token tablet terikat ke **meja**. `GET /api/participant/me/status` mencari penugasan aktif meja itu pada shift yang sedang berjalan. Akibatnya, setelah menit 60 tablet otomatis menampilkan subjek baru.

**[Fakta K1, 21/11]** Kuesioner KSS/SP-7 sudah dipindah ke FastAPI. Halaman tablet identik byte-per-byte, skenario tes branch kuesioner lulus, dan uji E2E lulus. Aturan dan daftar penyesuaian sisi admin ada di [`arsitektur_kuesioner.md`](arsitektur_kuesioner.md).

**[Fakta K2, 21/11]** PVT-B sudah dipindah ke FastAPI sebagai sistem terpisah dalam server dan DB yang sama (`/pvt/`, `/api/pvt/*`, token perangkat dari kode akses). Halaman `web/pvt` identik, dan skenario tes branch kuesioner lulus. Shift `cancelled` tidak ditampilkan; shift `error` dianggap selesai. Rinciannya di [`arsitektur_kuesioner.md`](arsitektur_kuesioner.md) §6.

### 18.4 Aturan kerja **[Usulan]**

1. **`test-questionnaire` tidak di-merge.** Yang dipakai (halaman statis, aturan, tes sebagai spesifikasi) disalin ke branch ini. Backend Node tidak ikut ke `main`.
2. **Sisi tablet tetap:** tampilan dan perilaku halaman tablet/PVT tidak diubah. Penyesuaian hanya di sisi admin, agar cocok dengan video collection. Setiap penyesuaian sisi admin dicatat di dokumen kuesioner.
3. **Model terpisah:** tabel kuesioner ditulis di file sendiri dengan FK ke tabel inti (`subjects`, `shifts`, `shift_assignments`, `stations`).
4. **Migrasi Alembic:** satu rantai migrasi; test memastikan hanya ada **satu head**.
5. **Dokumen kuesioner:** `docs/arsitektur_kuesioner.md` (dibuat saat K1) untuk aturan jadwal, PVT, dan catatan penyesuaian sisi admin; dokumen ini cukup merujuk.
6. **Merge ke `main`:** setelah unit C/K yang relevan lulus review.

---

## Referensi

- `README.md`, `Video Stream Reference.md`, `docs-reference/*.md`, `repo-reference/*` (salinan lokal yang akan dihapus; sumber repo di GitHub Riset-ATC, lihat tabel commit di awal dokumen).
- MediaMTX v1.21.3: `mediamtx.yml` dan `api/openapi.yaml` (tag v1.21.3, github.com/bluenviron/mediamtx).
- mediamtx.org: *Generic webcams*, *Record*, *Authentication*, *Hooks*, *Absolute timestamps*, *WebRTC-specific features*.
- Castro-Castaño et al. (2026), *Low-Latency Autonomous Surveillance in Defense Environments: A Hybrid RTSP-WebRTC Architecture with YOLOv11*.
- Kothe et al. (2025), *The lab streaming layer for synchronized multimodal recording*.
