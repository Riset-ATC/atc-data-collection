# Arsitektur Platform ATC Data Collection

Label yang dipakai:

- **[Fakta]** — diverifikasi dari source code repo referensi (path:line) atau dokumentasi/konfigurasi resmi MediaMTX v1.21.3.
- **[Keputusan]** — ditetapkan oleh pemilik proyek.
- **[Usulan]** — rekomendasi analisis yang masih perlu disetujui atau diuji.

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
| Video | 480p **16:9**, ≥ 20 FPS, sesi utama ±2 jam |
| Perekaman | **FFmpeg membaca kamera langsung → MediaMTX** (rekam ke disk + live view) |
| Live view | Diperlukan: peneliti memantau kedua kamera dari laptop admin (WebRTC/WHEP) |
| Kontrol sesi | Peneliti (web admin): buat sesi, start rekaman. Rekaman **berhenti otomatis setelah durasi target (default 2 jam)**; peneliti tetap bisa menghentikan lebih awal kapan saja (§17.5) |
| Peserta | Hanya memakai **tablet** (1 per peserta, via browser) untuk kuesioner |
| Alur | PVT awal (3/7 menit) → start sesi (video direkam, **KSS otomatis tiap 15 menit**) → stop sesi → PVT akhir (3/7 menit). Video **hanya** direkam selama sesi utama |
| KSS | Skala **1–5**, setiap 15 menit (detail lain menyusul) |
| PVT | **Aplikasi PVT terpisah** yang jadwalnya disesuaikan dengan platform. Contoh: rekaman 10:00–12:00 → PVT 3 menit pada 09:55–09:58 (ada jeda sebelum start). Mekanisme penanda ditentukan tim |
| AI tracking Obsbot | **ON**, agar kamera mengikuti wajah operator |
| Audio | Dikerjakan anggota tim lain, desain bebas, di **branch terpisah** repo ini (§13) |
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
| Disiapkan | KSS di tablet, jadwal & penanda PVT | Skema data, endpoint, dan rute dicadangkan; **belum diimplementasikan** |
| Modul terpisah | Audio collection | Dikerjakan anggota tim lain di branch terpisah (§13) |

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
- **P11:** folder memakai kode peserta tervalidasi (`^P\d{2,3}$`), bukan nama bebas.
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
| **FastAPI + SQLite** | Akun, sesi, start/stop (lewat Control API MediaMTX), event log bertimestamp server, KSS, sinkronisasi jam tablet, otorisasi WHEP. |
| **Caddy** | HTTPS satu origin: file web (admin + tablet), `/api` → FastAPI, `/live` → MediaMTX (WHEP). |
| **chrony** | Menjaga jam server akurat; jam server menjadi acuan tunggal. |
| **Web admin (React)** | Kelola peserta/sesi, start/stop, penanda PVT, live view 2 kamera, status kamera & rekaman. |
| **Web tablet (React)** | Layar tunggu, KSS tiap 15 menit, status tersimpan/terkirim, sinkronisasi jam. |

Rekaman video **tidak bergantung pada WiFi**. Yang memakai WiFi hanya live view admin dan tablet.

### Struktur monorepo **[Usulan]**

```
atc-data-collection/
├── server/        # FastAPI app, model SQLite, CLI akun, endpoint hook/auth
├── web/           # React + Vite: rute /admin dan /tablet (satu build)
├── deploy/        # mediamtx.yml, Caddyfile, unit systemd, catatan chrony & udev
└── docs/
```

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

- **Path per meja:** `meja1`, `meja2` (tanpa `/`, supaya aman). Peserta dihubungkan ke meja lewat data sesi, bukan nama path.
- **Device stabil:** pakai `/dev/v4l/by-path/...` (berdasarkan port USB fisik), bukan `/dev/video0`. Dua kamera identik bisa bertukar nomor `/dev/videoN` setelah reboot. Port USB diberi label "Meja 1" dan "Meja 2".
- **Contoh perintah** (nilai final ditentukan setelah verifikasi kamera):

  ```
  ffmpeg -f v4l2 -input_format mjpeg -video_size 848x480 -framerate 30 \
         -i /dev/v4l/by-path/<port-meja1>-video-index0 \
         -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p \
         -g 30 -b:v 1500k \
         -f rtsp rtsp://localhost:$RTSP_PORT/$MTX_PATH
  ```

  - `-tune zerolatency`/`ultrafast` → tanpa B-frame (**[Fakta]** H264 dengan B-frame tidak didukung browser via WebRTC).
  - `-g 30` → keyframe tiap ±1 detik, supaya live view cepat tampil dan segmen terpotong rapi.
  - Bitrate 1500k hanya titik awal uji; 600k di panduan resmi hanya contoh. Bitrate final dipilih dari uji kualitas wajah/mata.
  - Input MJPEG dipilih untuk mengurangi bandwidth USB (dua kamera di satu controller). Ini harus diverifikasi.
- **Verifikasi wajib di Fedora sebelum implementasi:**
  1. `v4l2-ctl --list-devices` dan `v4l2-ctl -d <dev> --list-formats-ext`: format (MJPEG/YUYV/H264) dan mode 16:9 yang tersedia (848×480? 854×480? atau harus 1280×720 lalu di-scale).
  2. Kedua kamera berjalan bersamaan tanpa error bandwidth USB.
  3. Kontrol eksposur (`v4l2-ctl --list-ctrls`): pastikan FPS tidak turun di ruangan redup (eksposur otomatis bisa memperpanjang waktu frame).
  4. **AI tracking harus ON [Keputusan].** Aplikasi OBSBOT Center tidak dipasang di server, jadi perlu dicek apakah tracking aktif di Linux dengan setting yang tersimpan di perangkat. Jika tidak, setting diatur sekali lewat laptop tim (Windows/macOS) sebelum kamera dipasang ke server, lalu dicek ulang setelah kamera dicolok ulang/listrik padam.
- **Resolusi:** 848×480 atau 854×480, mana pun yang didukung kamera **[Keputusan]**.
- **Konsekuensi AI tracking ON [Usulan — dicatat untuk tim ML]:**
  - posisi dan ukuran wajah dalam frame berubah-ubah (kamera bergerak), dan ini menjadi karakteristik dataset;
  - gerakan gimbal bisa menimbulkan motion blur sesaat, yang dinilai saat uji kualitas.

---

## 5. Alur sesi

```mermaid
sequenceDiagram
  autonumber
  participant R as Peneliti (web admin)
  participant A as FastAPI
  participant M as MediaMTX
  participant T as Tablet peserta
  participant D as SQLite

  R->>A: buat sesi (peserta, meja, tablet, durasi PVT)
  A->>D: session status=prepared
  T->>A: polling status + sinkronisasi jam
  Note over R,T: live view meja sudah bisa dicek (framing kamera) sebelum rekam
  R->>A: penanda PVT awal mulai / selesai
  A->>D: event pvt_pre_start / pvt_pre_end (waktu server)
  R->>A: START rekaman
  A->>M: PATCH /v3/config/paths/patch/meja1 {record: true, recordPath: .../P01/<session_id>/...}
  A->>D: event recording_start_requested
  M->>A: hook runOnRecordSegmentCreate
  A->>D: segmen + event segment_created
  loop setiap 15 menit sejak start
    T->>T: tampilkan KSS
    T->>A: kirim jawaban (waktu tablet + offset)
    A->>D: kss_responses
  end
  alt durasi target tercapai (default 2 jam)
    A->>A: auto-stop (timer server)
  else peneliti menghentikan lebih awal
    R->>A: STOP rekaman
  end
  A->>M: PATCH meja1 {record: false}
  M->>A: hook runOnRecordSegmentComplete (segmen terakhir)
  A->>D: status=finalized
  R->>A: penanda PVT akhir mulai / selesai
```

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

Kesimpulan: **desain PATCH per sesi dipakai** (alternatif "path rekaman terpisah" tidak diperlukan).

**Jadwal sesi dan PVT (disiapkan, bukan Fase 1):**

- **[Keputusan]** PVT memakai aplikasi terpisah dan dijadwalkan relatif terhadap rekaman. Contoh: rekaman 10:00–12:00, PVT 3 menit pada 09:55–09:58.
- **[Usulan]** Sesi menyimpan `planned_start`, `planned_end`, `pvt_duration_min` (3/7), dan `pvt_buffer_min` (contoh 2).
  - Jendela PVT awal = `planned_start − buffer − durasi` s/d `planned_start − buffer`.
  - Jendela PVT akhir **belum ditentukan** (§14).
- Mekanisme penanda PVT **ditentukan tim** (§14). Platform cukup menyediakan endpoint penanda generik (`/sessions/{id}/markers`, tipe bebas mis. `pvt_pre_start`), dengan waktu server.
- Hasil PVT tetap berada di aplikasi PVT dan dicocokkan lewat kode peserta + waktu (§7).
- **[Keputusan]** Karena PVT berjalan di platform terpisah, auto-stop rekaman **tidak bergantung** pada PVT. Berbeda dengan KSS, yang memakai timestamp platform ini.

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
  record: no                     # dinyalakan per sesi oleh FastAPI
  recordFormat: fmp4
  recordPartDuration: 1s
  recordSegmentDuration: 15m     # selaras siklus KSS
  recordDeleteAfter: 0s          # WAJIB: matikan penghapusan otomatis
  useAbsoluteTimestamp: no       # waktu server sebagai acuan
  overridePublisher: no
  runOnAvailable: curl -s -X POST "http://127.0.0.1:8000/internal/mediamtx/hooks/available?path=$MTX_PATH"
  runOnUnavailable: curl -s -X POST "http://127.0.0.1:8000/internal/mediamtx/hooks/unavailable?path=$MTX_PATH"
  runOnRecordSegmentCreate: curl -s -X POST "http://127.0.0.1:8000/internal/mediamtx/hooks/segment-create?path=$MTX_PATH&segment=$MTX_SEGMENT_PATH"
  runOnRecordSegmentComplete: curl -s -X POST "http://127.0.0.1:8000/internal/mediamtx/hooks/segment-complete?path=$MTX_PATH&segment=$MTX_SEGMENT_PATH&duration=$MTX_SEGMENT_DURATION"

paths:
  meja1:
    runOnInit: ffmpeg ... /dev/v4l/by-path/<port-meja1> ... rtsp://localhost:$RTSP_PORT/$MTX_PATH
    runOnInitRestart: yes
  meja2:
    runOnInit: ffmpeg ... /dev/v4l/by-path/<port-meja2> ... rtsp://localhost:$RTSP_PORT/$MTX_PATH
    runOnInitRestart: yes
```

**[Fakta]** Aturan autentikasi HTTP (mediamtx.org, *Authentication*):

- MediaMTX mengirim POST JSON berisi `user`, `password`, `token`, `ip`, `action`, `path`, `protocol`, `id`, `query`.
- Status `20x` berarti diizinkan; body opsional `expireAt` menentukan kapan sesi diputus.
- Untuk WebRTC, token dikirim sebagai `Authorization: Bearer <token>`.

**[Usulan]** Aturan di FastAPI:

- `publish` hanya diizinkan dari `127.0.0.1` ke `meja1`/`meja2`.
- `read` (WHEP) hanya dengan token admin berumur pendek yang diambil web admin dari `/api/admin/live-token`.

---

## 7. Model waktu dan timestamp

**[Keputusan]** Jam server menjadi acuan tunggal untuk video, KSS, dan penanda PVT.

**Video**

- **[Fakta]** Dengan `useAbsoluteTimestamp: false`, MediaMTX mengganti timestamp frame dengan waktu saat frame diterima.
- **[Usulan]** Waktu absolut tiap frame = waktu mulai segmen + PTS frame dalam segmen.
  - Waktu mulai segmen diambil dari nama file (`%Y-%m-%d_%H-%M-%S-%f`) dan dicek silang dengan event `segment_created`.
  - Karena FFmpeg dan MediaMTX berjalan di mesin yang sama, delay antara capture dan pencatatan hanya τ (sensor + driver + encode, beberapa puluh ms; besarnya belum diukur).
- **Verifikasi:**
  - rekam layar yang menampilkan jam server (milidetik), lalu bandingkan dengan timestamp hasil hitungan;
  - cek dengan `ffprobe -show_frames` bahwa interval antar-frame asli dipertahankan (tidak dipaksa konstan seperti P5).
- **Opsi lanjutan:** mengukur τ dengan metode LED/pulsa (Kothe et al., 2025).

**Tablet (KSS) — disiapkan, belum diimplementasikan di Fase 1**

- Tablet mengukur offset jam terhadap server secara berkala lewat `GET /api/time`:
  - tablet mencatat t0 (kirim) dan t3 (terima); server mengembalikan t1 dan t2;
  - `offset = ((t1 − t0) + (t2 − t3)) / 2`, diambil dari sampel dengan RTT terkecil (prinsip yang sama dengan §3.2 Video Stream Reference).
- Setiap jawaban KSS menyimpan:
  - `shown_at` dan `answered_at` (jam tablet);
  - offset yang berlaku (sehingga bisa dikonversi ke waktu server);
  - `received_at` (waktu server saat data diterima).
- Jika WiFi putus, jawaban disimpan di IndexedDB tablet dan dikirim ulang saat WiFi kembali. Waktu kejadian tetap akurat karena memakai jam tablet + offset, bukan waktu tiba.
- Jadwal KSS dihitung dari waktu start sesi (waktu server), sehingga KSS tetap muncul tepat waktu walaupun WiFi sedang putus.

**PVT (aplikasi terpisah)**

- Penanda mulai/selesai PVT dicatat dengan waktu server.
- Jika aplikasi PVT memakai jam tablet, offset tablet yang tercatat di platform bisa dipakai untuk mengonversi timestamp hasil PVT ke waktu server.

---

## 8. Penyimpanan dan model data

**[Keputusan/Fakta]** Video **tidak** disimpan di SQLite. MediaMTX menulis file `.mp4` (fMP4) langsung ke disk; SQLite hanya menyimpan metadata. Memasukkan video ke database memang tidak direkomendasikan, tetapi desain ini tidak melakukannya.

**[Usulan]** Struktur direktori (`recordPath` di-set per sesi):

```
/srv/atc/
├── recordings/
│   ├── P01/<session_id>/meja1_2026-11-20_08-00-00-123456.mp4   # recordPath wajib memuat %path (§5)
│   └── P02/<session_id>/...
└── data/atc.sqlite3
```

**[Usulan]** Tabel SQLite (mode WAL):

| Tabel | Isi utama |
|---|---|
| `admin_account` | **satu akun bersama** (username + hash password Argon2/bcrypt) — dibuat lewat CLI |
| `participants` | `code` (P01…), data minimal (tanpa nama asli di path file) |
| `stations` | `meja1`/`meja2` ↔ port USB ↔ path MediaMTX |
| `tablets` | identitas tablet (login perangkat oleh peneliti) |
| `sessions` | peserta, meja, tablet, status (`prepared`/`recording`/`stopping`/`finalized`/`cancelled`/`error`), waktu start/stop aktual, `target_duration_min`, `first_segment_at`, `auto_stop_at`, `stop_reason`; kolom jadwal `planned_start`, `planned_end`, `pvt_duration_min`, `pvt_buffer_min` (disiapkan) |
| `session_events` | `type`, `server_ts` (UTC, µs), `source` (admin/mediamtx/tablet/system), `payload` JSON |
| `recording_segments` | path file, waktu mulai, durasi, ukuran, status |
| `kss_responses` *(disiapkan)* | skor **1–5**, `scheduled_at`, `shown_at`, `answered_at`, `offset_ms`, `received_at` |
| `clock_sync_samples` *(disiapkan)* | sampel offset & RTT per tablet |

> Catatan untuk tim (tidak mengubah keputusan): Karolinska Sleepiness Scale standar memakai skala 9 poin. Jika skala 1–5 adalah modifikasi yang disengaja, sebaiknya dicatat di metodologi penelitian. Kolom skor dibuat agar rentang skala bisa dikonfigurasi.

**Estimasi kapasitas [Usulan]:**

- Rumus: ukuran ≈ bitrate (Mbps) × 0,45 GB per jam per kamera.
- Contoh dengan 1,5 Mbps: 2 kamera × 2 jam ≈ 2,7 GB per putaran sesi. SSD 512 GB tidak menjadi kendala.
- Angka nyata dihitung ulang dari hasil uji.

---

## 9. Antarmuka dan API

**Web admin (peneliti)** — rute `/admin`. Spesifikasi layar lengkap ada di §16.

- login (satu akun bersama);
- daftar/buat peserta & sesi;
- tombol penanda PVT *(disiapkan)*;
- **Start/Stop rekaman**;
- live view meja 1 & meja 2 (WHEP);
- panel status per kamera: tersedia/tidak, durasi rekam, segmen terakhir, bytes masuk, FPS hasil cek;
- alarm bila kamera terputus;
- status tablet *(disiapkan)*: terakhir terlihat, offset jam, KSS terkirim/tertunda.

**Web tablet (peserta)** — rute `/tablet` *(disiapkan; diimplementasikan setelah Fase 1)*:

- tablet di-login peneliti sekali (akun perangkat), lalu peserta tidak perlu setup apa pun;
- layar tunggu → KSS layar penuh saat jadwal tiba → konfirmasi "tersimpan".

**Endpoint [Usulan]:**

| Kelompok | Endpoint |
|---|---|
| Waktu | `GET /api/time` |
| Admin | `/api/admin/auth`, `/participants`, `/sessions`, `/sessions/{id}/start`, `/sessions/{id}/stop`, `/sessions/{id}/markers`, `/sessions/{id}/events`, `/sessions/{id}/segments`, `/stations/status`, `/live-token` |
| Tablet *(disiapkan)* | `/api/tablet/auth`, `/api/tablet/current-session`, `/api/tablet/kss`, `/api/tablet/clock-sync` |
| Modul eksternal (mis. audio) | `POST /api/sessions/{id}/events` — mencatat event modul lain (mis. `audio_start`, `audio_stop`) dengan waktu server |
| Internal (hanya `127.0.0.1`) | `/internal/mediamtx/auth`, `/internal/mediamtx/hooks/*` |

CLI: `set-admin-password` (akun bersama), `register-tablet` *(disiapkan)*. Peserta dibuat dari UI admin. Detail request/response ada di §17.

---

## 10. Keandalan dan crash

"Lebih dari 300 jam tanpa crash" di Video Stream Reference adalah **hasil uji pada setup peneliti tersebut**, bukan jaminan untuk sistem ini. **[Usulan]** Lapisan pengaman:

| Kejadian | Penanganan | Data yang hilang |
|---|---|---|
| FFmpeg berhenti / kamera tersentak | `runOnInitRestart: yes` menyalakan ulang; jeda tercatat via `runOnUnavailable`/`runOnAvailable` | Selama jeda saja |
| MediaMTX crash | systemd `Restart=always`; part fMP4 yang sudah tertulis aman | ≈ 1 part (`recordPartDuration: 1s`) + waktu restart |
| FastAPI crash | systemd restart; state di SQLite; rekaman tetap berjalan karena dikelola MediaMTX | Tidak ada pada video |
| Kabel kamera tercabut | Event + alarm di admin; FFmpeg mencoba lagi otomatis | Selama tercabut |
| WiFi putus | Rekaman tidak terpengaruh; tablet menyimpan KSS lokal; live view tersambung ulang | Tidak ada |
| Listrik server padam | **UPS** (usulan) | Tanpa UPS: sejak padam |
| Disk penuh | Cek ruang kosong sebelum start + peringatan di admin | — |

Semua jeda punya timestamp server, sehingga saat labeling diketahui persis bagian mana yang kosong.

---

## 11. Jaringan dan HTTPS

- **[Keputusan]** Caddy dipakai untuk HTTPS.
- **[Usulan]** Caddy dengan `tls internal` (CA lokal Caddy). Root CA hanya dipasang di **laptop admin dan 2 tablet milik tim**; PC ATC tidak disentuh.
- **Port di firewalld:** 443/tcp (Caddy) dan 8189/udp (media WebRTC ke laptop admin). Port 8554, 8889, 9997, dan 8000 hanya terikat ke `127.0.0.1`.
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
| WiFi putus saat KSS | Jawaban tersimpan dan terkirim kemudian dengan waktu benar |
| `recordDeleteAfter` | Rekaman masih ada setelah > 24 jam |

---

## 13. Titik integrasi modul audio

**[Keputusan]** Audio collection dikerjakan anggota tim lain dengan desain bebas, dan kodenya masuk repo ini di branch terpisah.

**[Usulan]** Yang disediakan platform video agar audio mudah disatukan:

| Disediakan | Keterangan |
|---|---|
| `session_id` & data sesi | Audio memakai sesi yang sama (peserta, meja, waktu start/stop) |
| Jam acuan | Jam server (chrony). Jika audio direkam **di server**, otomatis sinkron dengan video. Jika di perangkat lain, perlu sinkronisasi jam (mis. NTP ke server) atau penanda bersama |
| Event log | `POST /api/sessions/{id}/events` untuk mencatat `audio_start`/`audio_stop`/gangguan dengan waktu server |
| Folder | Konvensi `recordings/<P0x>/<session_id>/audio/` |

Alur git yang disarankan: branch `feature/audio` dari `main`, lalu digabung lewat Pull Request setelah kontrak integrasi (tabel di atas) disepakati.

---

## 14. Pertanyaan terbuka

1. **Detail KSS:** batas waktu bila tidak dijawab, notifikasi suara/getar, label tiap angka 1–5.
2. **Aplikasi PVT:** aplikasi apa yang dipakai, apakah memakai jam tablet, apakah hasilnya bisa diekspor dengan timestamp, dan **jendela PVT akhir** (berapa menit setelah stop).
3. **Mekanisme penanda PVT:** ditentukan tim.
4. **WiFi lokasi:** izin dan karakteristiknya (client isolation, UDP).
5. **Kontrak integrasi audio:** setelah desain modul audio ditentukan.
6. **Tampilan KSS:** apakah meniru pola ISA PLTU (§15.3) — belum diputuskan.
7. **Obsbot Tiny 2 di Linux:** mode 16:9 ~480p, dua kamera bersamaan, dan AI tracking tanpa OBSBOT Center (§4) — belum diuji dengan unit Obsbot.
8. **README.md baru** untuk repo (cara menjalankan) dibuat saat implementasi.

---

## 15. Pelajaran dari UI PLTU dan aplikasi ISA

### 15.1 Pola UI PLTU yang diadopsi **[Fakta → Usulan adaptasi]**

| Pola di PLTU | Bukti | Adaptasi di platform ini |
|---|---|---|
| Satu panel per kamera: label `CAM-xx`, badge "● REC" berkedip, border merah, overlay REC di atas video | [`CameraPanel.tsx:96-116`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L96-L116), [`CameraPanel.tsx:249-274`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L249-L274) | Kartu per **meja** dengan indikator REC yang sama |
| Penugasan operator dan pilihan perangkat **dikunci** selama rekaman (ikon gembok) | [`CameraPanel.tsx:161-171`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L161-L171), [`CameraPanel.tsx:176-181`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L176-L181), [`App.tsx:287-291`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L287-L291) | Peserta & meja tidak bisa diubah saat `recording`; **API juga menolak**, bukan hanya UI |
| Satu perangkat tidak boleh dipakai dua slot | [`useCamera.ts:113-120`](../repo-reference/pltu-data-collection/frontend/src/hooks/useCamera.ts#L113-L120), [`CameraPanel.tsx:184-196`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L184-L196) | Satu meja = satu device (konfigurasi server); satu peserta tidak boleh punya dua sesi aktif |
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
| Nama operator berupa teks bebas | [`CameraPanel.tsx:126-172`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L126-L172) | Pilih **kode peserta terdaftar** |
| Kalibrasi, eye tracking, metrik Drowsiness/Stress | [`App.tsx:75-131`](../repo-reference/pltu-data-collection/frontend/src/App.tsx#L75-L131), [`CameraPanel.tsx:277-296`](../repo-reference/pltu-data-collection/frontend/src/components/CameraPanel.tsx#L277-L296) | **Tidak dibawa** (di luar scope TRL 5) |
| Font dimuat dari Google Fonts | [`index.css:1`](../repo-reference/pltu-data-collection/frontend/src/index.css#L1) | Font lokal/sistem, karena WiFi lokasi belum tentu punya internet |

### 15.3 Aplikasi ISA (Flask) — referensi untuk KSS nanti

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
| **Jadwal bergeser:** prompt berikutnya dihitung dari saat menjawab, sehingga interval nyata = 10 menit + waktu menjawab | [`script.js:140-148`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L140-L148), [`script.js:209-221`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L209-L221) | Jadwal KSS dihitung dari **start sesi** (start + 15·n menit) |
| Timestamp = waktu server saat diterima, presisi detik, tanpa zona waktu; waktu prompt tampil tidak dicatat | [`app.py:29`](../repo-reference/pltu-data-collection/isa-app/app.py#L29) | `shown_at`, `answered_at`, offset, `received_at` dalam UTC presisi ms (§7) |
| File `notif.wav` tidak ada di `static/`, dan fallback `playBeepLoop()` tidak didefinisikan (yang ada hanya `playBeep`) → notifikasi suara gagal | [`script.js:383`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L383), [`script.js:390-393`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L390-L393), [`script.js:405`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L405) | Sertakan file suara dan uji di tablet asli |
| Session ID dibuat acak di browser, tidak terkait peserta maupun video | [`script.js:370-374`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L370-L374) | Sesi berasal dari server (`session_id` yang sama dengan video) |
| Gagal kirim hanya `console.error`, tanpa kirim ulang | [`script.js:329-351`](../repo-reference/pltu-data-collection/isa-app/static/script.js#L329-L351) | Antrean IndexedDB + kirim ulang |
| Satu CSV dan statistik global untuk semua sesi/peserta | [`app.py:9-15`](../repo-reference/pltu-data-collection/isa-app/app.py#L9-L15), [`app.py:54-78`](../repo-reference/pltu-data-collection/isa-app/app.py#L54-L78) | Tabel per sesi di database |
| Peserta bisa menekan "End Session" sendiri | [`index.html:43`](../repo-reference/pltu-data-collection/isa-app/templates/index.html#L43) | Sesi hanya dikendalikan peneliti |

### 15.4 Pola backend PLTU yang diadopsi

- **Manifest JSON per sesi** di folder rekaman (PLTU: `metadata.json` [`main4.py:431-434`](../repo-reference/pltu-data-collection/backend/main4.py#L431-L434), `session_summary.json` [`storage_service.py:254-277`](../repo-reference/pltu-data-collection/backend/storage_service.py#L254-L277)). **[Usulan]** Ditulis saat finalisasi, berisi peserta, meja, waktu start/stop, daftar segmen, dan event. Dengan begitu folder dataset tetap bisa dipahami tanpa database.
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
| **Monitor** (beranda) | **Header:** nama sistem, jam server berjalan (detik), indikator REC global, sisa disk, status MediaMTX.<br>**Dua kartu meja berdampingan**, masing-masing berisi: live view WHEP 16:9; label "Meja 1/2"; status (`Kamera tidak terhubung` / `Siap` / `Merekam` / `Terputus saat merekam`); peserta & ID sesi; durasi rekam berjalan (dari `started_at` server); jumlah dan total ukuran segmen; FPS terukur; tombol **Mulai rekam / Hentikan** (Hentikan dengan konfirmasi).<br>Tombol **"Mulai keduanya" / "Hentikan keduanya"**.<br>**Panel event** terbaru (polling ±2 detik) |
| **Sesi** | Daftar sesi (filter peserta/status); buat sesi (pilih peserta + meja, catatan; kolom jadwal PVT *disiapkan*); detail sesi: info, timeline event, daftar segmen (path, waktu mulai, durasi, ukuran), unduh manifest JSON |
| **Peserta** | Daftar + tambah peserta: kode wajib (`P01`…), catatan opsional; nama asli tidak dipakai di path file |
| **Sistem** | Status path MediaMTX (`available`, `inboundBytes`, `readers`), ruang disk, versi komponen, jam server |

**Aturan tombol & penguncian [Usulan]:**

- **Mulai rekam** nonaktif bila: stream meja belum `available`, belum ada sesi `prepared` untuk meja itu, atau sisa disk di bawah ambang.
- Peserta/meja suatu sesi tidak dapat diubah setelah `recording`.
- Live view tersambung ulang otomatis bila putus. Live view **tidak memengaruhi** rekaman.

**Tablet `/tablet` (disiapkan, bukan Fase 1):**

- layar tunggu "Sesi berlangsung" + hitung mundur ke KSS berikutnya;
- KSS layar penuh;
- konfirmasi tersimpan;
- indikator offline / antrean belum terkirim.

---

## 17. Panduan implementasi

### 17.1 Teknologi **[Keputusan/Usulan]**

Versi pustaka dipin saat implementasi.

| Lapisan | Pilihan | Alasan |
|---|---|---|
| Backend | Python 3 + **FastAPI** + Uvicorn (**1 worker**) | Pola tim (PLTU/multimodal). Satu worker cukup untuk 2 meja dan menghindari konflik state & tulis SQLite |
| Database | **SQLite** (mode WAL) + SQLAlchemy 2 + Alembic | Keputusan. Satu server, beban kecil; skema bisa dimigrasikan |
| Client MediaMTX | `httpx` ke Control API `127.0.0.1:9997` | Async, tidak memblokir event loop (kebalikan P9) |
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
│   │   │   ├── admin.py         # peserta, sesi, start/stop, stations, system, live-token
│   │   │   ├── time.py          # GET /api/time
│   │   │   ├── internal.py      # /internal/mediamtx/auth & hooks (hanya 127.0.0.1)
│   │   │   ├── events.py        # POST /api/sessions/{id}/events (modul eksternal)
│   │   │   └── tablet.py        # disiapkan (KSS) — belum diimplementasikan
│   │   ├── services/
│   │   │   ├── mediamtx.py      # client Control API (PATCH path, get status)
│   │   │   ├── sessions.py      # state machine sesi
│   │   │   ├── events.py        # tulis session_events
│   │   │   └── storage.py       # path rekaman, manifest, cek disk
│   │   └── cli.py               # set-admin-password, dll.
│   ├── alembic/
│   └── tests/
├── web/
│   └── src/
│       ├── pages/admin/         # Login, Monitor, Sesi, Peserta, Sistem
│       ├── pages/tablet/        # placeholder (disiapkan)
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
| `ATC_DEFAULT_SESSION_MIN` | `120` | Durasi target default untuk auto-stop |
| `ATC_KSS_INTERVAL_MIN` / `ATC_KSS_SCALE_MAX` | `15` / `5` | *Disiapkan* |

### 17.4 Mode pengembangan di Windows **[Keputusan + Usulan]**

- MediaMTX dan FFmpeg tersedia untuk Windows; konfigurasi memakai `deploy/mediamtx.dev.yml`.
- **Kamera virtual:** `runOnInit` menjalankan FFmpeg dengan sumber uji `lavfi testsrc2` (848×480, 30 fps) ditambah overlay jam lokal (`drawtext`). Overlay jam ini sekaligus alat uji akurasi timestamp (§7).
  - **[Fakta]** Panduan generic-webcams menyebut `dshow` untuk webcam di Windows, jadi webcam laptop juga bisa dipakai saat pengembangan.
- Hook memakai `curl` (tersedia bawaan di Windows 10 versi baru). Jika tidak tersedia, hook diganti skrip kecil.
- Tanpa Caddy saat pengembangan: Vite dev server mem-proxy `/api` → FastAPI dan `/live` → MediaMTX.
- Yang **hanya bisa diuji di Fedora:** v4l2/Obsbot, `/dev/v4l/by-path`, systemd, firewalld, chrony.

### 17.5 State machine sesi **[Usulan]**

```mermaid
stateDiagram-v2
  [*] --> prepared: buat sesi
  prepared --> recording: Start (PATCH record=true berhasil)
  recording --> stopping: Stop manual ATAU auto-stop durasi target (PATCH record=false)
  stopping --> finalized: hook segment-complete terakhir diterima + manifest ditulis
  prepared --> cancelled: dibatalkan sebelum rekam
  recording --> error: PATCH/MediaMTX gagal berulang
  stopping --> error: segmen terakhir tidak tuntas dalam batas waktu
```

**Aturan:**

- Maksimal satu sesi `recording` per meja.
- Satu peserta tidak boleh punya dua sesi aktif.
- Kamera terputus saat `recording` **tidak** mengubah status; yang dicatat adalah event `stream_unavailable` dan `stream_available`, serta flag "terputus" di kartu meja.

**Start:**

1. Validasi aturan di atas + cek disk + cek stream meja `available`.
2. Catat event `start_requested`.
3. PATCH `record: true` dan `recordPath` = `<ATC_RECORDINGS_DIR>/<P0x>/<session_id>/%path_%Y-%m-%d_%H-%M-%S-%f` (wajib memuat `%path`, §5).
4. Status menjadi `recording`, `started_at` diisi waktu server.
5. Hook `segment-create` pertama mencatat waktu file sebenarnya.

**Stop:**

1. Catat event `stop_requested`.
2. PATCH `record: false`, status menjadi `stopping`.
3. Tunggu hook `segment-complete`.
4. Tulis manifest JSON, status menjadi `finalized`.

**Auto-stop [Keputusan: auto-stop + bisa diinterupsi; detail = Usulan]:**

- **Durasi target:**
  - disimpan per sesi (`target_duration_min`), default 120 dari `ATC_DEFAULT_SESSION_MIN`;
  - bisa diubah saat membuat sesi;
  - **tidak bisa diubah** setelah `recording`.
- **Timer mulai** dari rekaman yang terbukti aktif, yaitu hook `segment-create` pertama, bukan dari klik Start.
- **Batas waktu = jam dinding:** `auto_stop_at = first_segment_at + target`. Jeda karena kamera terputus **tidak memperpanjang** sesi, karena jadwal eksperimen tetap; jedanya tetap tercatat di event log.
- **Ketahanan:** `auto_stop_at` disimpan di database. Timer berjalan di server (bukan di browser) dan dipulihkan saat FastAPI restart. Bila restart melewati `auto_stop_at`, stop dijalankan segera dan event-nya mencatat keterlambatan.
- **Satu prosedur stop:** stop manual dan otomatis memakai prosedur stop yang sama (idempoten). Event membedakan `stop_reason`: `manual` / `auto_duration` / `error`.

**Rekonsiliasi saat startup [Usulan]:** ketika FastAPI menyala, setiap sesi `recording`/`stopping` dicocokkan dengan status MediaMTX (Control API) dan file segmen di disk. Event yang terlewat dicatat sebagai `reconciled`, lalu timer auto-stop dipasang ulang.

**Pemetaan hook ke sesi:** sesi dibaca dari `MTX_SEGMENT_PATH`, karena `recordPath` memuat `session_id`. Cara ini lebih andal daripada menebak dari nama meja.

### 17.6 API Fase 1 **[Usulan]**

| Method & path | Body → Respons |
|---|---|
| `POST /api/auth/login` | `{username, password}` → set cookie sesi |
| `POST /api/auth/logout` | — |
| `GET /api/time` | → `{t1, t2}` (UTC ms; dipakai juga oleh tablet nanti) |
| `GET/POST /api/admin/participants` | `{code, note?}` |
| `GET/POST /api/admin/sessions` | `{participant_code, station}` → sesi `prepared` |
| `GET /api/admin/sessions/{id}` | → detail + status |
| `POST /api/admin/sessions/{id}/start` · `/stop` | → status baru / error berisi alasan (mis. "stream meja1 belum tersedia") |
| `GET /api/admin/sessions/{id}/events` · `/segments` · `/manifest` | → daftar / file JSON |
| `POST /api/admin/sessions/{id}/markers` | `{type, note?}` — *disiapkan* untuk PVT |
| `GET /api/admin/stations` | → per meja: `available`, sesi aktif, durasi, segmen, `inboundBytes`, FPS terukur |
| `GET /api/admin/system` | → disk, versi, jam server |
| `GET /api/admin/events?after_id=` | → event terbaru untuk panel |
| `POST /api/admin/live-token` | → `{token, expires_at}` untuk WHEP |
| `POST /api/sessions/{id}/events` | Event modul eksternal (audio), dengan token modul |
| `POST /internal/mediamtx/auth` | Payload auth MediaMTX → 200/401 |
| `POST /internal/mediamtx/hooks/{available,unavailable,segment-create,segment-complete}` | Query dari hook → 204 |

### 17.7 Urutan pengerjaan dan kriteria selesai **[Usulan]**

| Milestone | Isi | Kriteria selesai |
|---|---|---|
| **M0** Kerangka & dev | Struktur repo, MediaMTX dev + kamera virtual, FastAPI `/api/time`, Vite app | Live view kamera virtual tampil di browser via WHEP |
| **M1** Data & akses | Model + migrasi, login akun bersama, CRUD peserta & sesi | Sesi `prepared` dibuat dari UI |
| **M2** Kontrol rekaman | Client Control API, start/stop, hook, segmen, event, manifest | Rekam 10 menit kamera virtual → file fMP4 di `P01/<session_id>/`, segmen & event lengkap; perilaku PATCH pada path aktif terdokumentasi (§5) |
| **M3** UI Monitor | 2 kartu meja, live view, status, start/stop (satu & keduanya), panel event, header | Alur lengkap bisa dijalankan dari UI tanpa terminal |
| **M4** Ketahanan | Matikan paksa FFmpeg/MediaMTX/FastAPI saat rekam, cek disk, unit systemd, Caddy | Rekaman pulih dan jeda tercatat (§10) |
| **M5** Deploy & uji lapangan | Fedora + 2 Obsbot (§4), firewalld, chrony, soak 2 × 2 jam, uji timestamp, `tools/check_recording.py` | Semua uji §12 lulus |
| Berikutnya | KSS tablet, jadwal & penanda PVT, integrasi audio | Sesuai keputusan tim (§14) |

### 17.8 Pengujian **[Usulan]**

- **Unit/API:** `pytest` dengan client MediaMTX di-*mock* (state machine, aturan penguncian, pemetaan hook).
- **Integrasi:** MediaMTX dev + kamera virtual (start/stop nyata, file nyata).
- **Rekaman:** `tools/check_recording.py` (ffprobe) memeriksa FPS rata-rata, durasi, dan jeda antar-frame > ambang per segmen.

---

## Referensi

- `README.md`, `Video Stream Reference.md`, `docs-reference/*.md`, `repo-reference/*` (salinan lokal yang akan dihapus; sumber repo di GitHub Riset-ATC, lihat tabel commit di awal dokumen).
- MediaMTX v1.21.3: `mediamtx.yml` dan `api/openapi.yaml` (tag v1.21.3, github.com/bluenviron/mediamtx).
- mediamtx.org: *Generic webcams*, *Record*, *Authentication*, *Hooks*, *Absolute timestamps*, *WebRTC-specific features*.
- Castro-Castaño et al. (2026), *Low-Latency Autonomous Surveillance in Defense Environments: A Hybrid RTSP-WebRTC Architecture with YOLOv11*.
- Kothe et al. (2025), *The lab streaming layer for synchronized multimodal recording*.
