# Pelabelan Awal Fatigue (PERCLOS + SP-7)

Label awal (*weak label*) untuk dataset penelitian dari kamera wajah dan SP-7. **Bukan diagnosis, bukan ground truth independen, dan bukan penentu kelaikan operator.** PERCLOS menggambarkan penutupan mata/kantuk, bukan seluruh bentuk kelelahan mental. Spesifikasi asal: [`ATC_PERCLOS_SP7_Weak_Labeling.md`](../ATC_PERCLOS_SP7_Weak_Labeling.md).

## 1. Arsitektur

```
Kamera wajah → FFmpeg → MediaMTX ─┬─ rekaman fMP4 (tidak berubah)
                                  └─ RTSP loopback → atc-labeler (satu proses per meja)
                                                       MediaPipe → EAR → window PERCLOS
Tablet SP-7 → FastAPI → SQLite ◄──────────────────────── perclos_windows, eye_calibrations
Dashboard peneliti (Pelabelan Mata) ← FastAPI
                                     <ATC_DATA_DIR>/labeling/  CSV per frame + status
```

- Kamera tidak dibuka dua kali. Proses pelabelan hanya menjadi pembaca tambahan dari stream MediaMTX.
- Proses ini terpisah dari API dan MediaMTX. API tidak mengimpor MediaPipe. Bila pelabelan lambat, gagal, atau mati, rekaman, kuesioner, dan PVT tetap berjalan.
- Antrean frame dibatasi (5). Bila inferensi tertinggal, frame terlama dibuang dan tercatat; selang tanpa pengamatan dihitung UNKNOWN.
- Stream hanya dibaca saat ada shift merekam atau kalibrasi.
- Di server, systemd memberi prioritas rendah (`Nice=10`, `CPUWeight=20`, `MemoryMax=2G`).

| Modul (`server/app/labeling/`) | Isi |
|---|---|
| `core.py` | EAR, status mata, durasi window, aturan SP-7, kalibrasi (tanpa I/O) |
| `config.py` | Parameter berversi |
| `service.py` | Database: konfigurasi, kalibrasi, window, fusi, hitung ulang |
| `session.py`, `worker.py` | Proses langsung |
| `landmarker.py`, `sources.py` | MediaPipe Face Landmarker dan PyAV |
| `offline.py`, `__main__.py` | Proses dari video, ekspor, benchmark, CLI |
| `store.py` | CSV per frame dan status |

Perubahan pada kode lama: tabel baru lewat migrasi `0007` (tabel lama tidak diubah), router `/api/admin/labeling/*`, halaman **Pelabelan Mata**, ringkasan label di halaman **Rekaman**, dua sheet Excel tambahan (`Label_Mata`, `Kalibrasi_Mata`) yang hanya muncul bila shift punya label, serta pemasangan opsional di `deploy/update.sh` dan `reset-data.sh`. Alur rekaman, kuesioner, PVT, dan lifecycle shift tidak diubah.

## 2. Pemasangan

### Server Fedora

1. Isi `ATC_LABELING_ENABLED=true` di `/etc/atc/atc.env`.
2. Jalankan `deploy/update.sh` (ditolak bila ada shift merekam).

Skrip memasang pustaka sistem, membuat `server/.venv-labeling`, mengunduh model (SHA-256 diverifikasi), dan menyalakan `atc-labeler.service`. Bila bagian ini gagal, layanan utama tetap terpasang. Log: `journalctl -u atc-labeler -f`.

### Laptop pengembangan

```bash
cd server
python -m venv .venv-labeling && .venv-labeling\Scripts\activate    # Fedora: source .venv-labeling/bin/activate
pip install -r requirements-labeling.txt
python ../tools/fetch_face_landmarker.py
alembic upgrade head
python -m app.labeling run
```

### Privasi: telemetri MediaPipe

MediaPipe memproses gambar di perangkat dan tidak mengirim gambar, tetapi **mengirim metrik performa dan pemakaian API ke Google** ([pemberitahuan privasi](https://developers.google.com/edge/mediapipe/solutions/privacy)). Google meminta pengguna pustaka memperoleh persetujuan bila diwajibkan hukum. Tidak ada opsi resmi untuk mematikannya.

- `atc-labeler.service` memblokir semua jaringan selain loopback (`IPAddressDeny=any`).
- Perintah manual (`process-recordings`, `benchmark`) tidak otomatis diblokir. Di server, jalankan dengan:
  ```bash
  sudo systemd-run --pty -p IPAddressDeny=any -p IPAddressAllow=localhost -p User=atc -p EnvironmentFile=/etc/atc/atc.env \
    -p WorkingDirectory=/opt/atc-data-collection/server -p Nice=10 \
    /opt/atc-data-collection/server/.venv-labeling/bin/python -m app.labeling process-recordings --shift SH-XXXXXXXX
  ```

## 3. Alur pemakaian

1. **Siapkan shift** seperti biasa.
2. **Kalibrasi** (halaman Pelabelan Mata), sebelum tugas dan dalam kondisi aman, untuk setiap pasangan subjek–meja yang belum memiliki kalibrasi valid (maksimum 24 jam terhadap awal sesi; nilainya dapat diatur). Karena operator bertukar meja, satu shift mencakup empat pasangan (2 meja × 2 subjek). Kalibrasi valid pada pasangan yang sama dipakai ulang lintas shift dan sesi; tidak perlu jeda atau kalibrasi ulang saat pergantian sesi. Bila perlu merekam kalibrasi:
   - minta subjek melihat layar dengan mata terbuka wajar, tekan *Rekam terbuka* (jeda 3 detik, rekam 10 detik);
   - minta subjek memejamkan mata, tekan *Rekam terpejam* (jeda 3 detik, rekam 5 detik), lalu beri tahu saat boleh membuka.
   - hindari kalibrasi saat operator sedang bertugas: frame pada meja itu ditandai sebagai kalibrasi dan tidak dipakai menghitung PERCLOS.

   **Keempat pasangan dikalibrasi sebelum shift dimulai [Keputusan 21/12].** Kamera hanya bisa mengkalibrasi orang yang sedang duduk di depannya, jadi pasangan posisi sesi berikutnya ("Setelah tukar meja") direkam dengan operator bertukar tempat duduk sebentar sebelum shift, bukan di tengah pekerjaan:
   1. posisi awal (label *Posisi sekarang*): rekam kedua pasangan;
   2. kedua operator bertukar tempat duduk: rekam kedua pasangan *Setelah tukar meja*;
   3. kembali ke posisi awal, lalu Mulai shift.

   Sebelum merekam, cek lewat *Lihat kamera* bahwa wajah di kamera meja itu memang subjek di baris tersebut. **[Fakta 21/12]** Merekam pasangan yang orangnya tidak sedang duduk di meja itu pasti ditolak: kamera merekam orang lain yang matanya terbuka (0 dari 150 frame terpejam, EAR terpejam ≈ terbuka). Satu kalibrasi sempat diulang 9 kali karena hal ini, dan pesan penolakan kini menyebut penyebab serta fase yang perlu diulang. Kalibrasi lintas meja (`calibration_scope: subject`) tidak dipakai karena kamera dan sudut tiap meja berbeda dan pose acuan kepala ikut terbawa.
3. **Rekam** seperti biasa. Label mata muncul setelah 60 detik, lalu tiap 10 detik.
4. **SP-7** diisi operator di tablet seperti sebelumnya. Label fusi muncul pada window yang berpasangan.
5. **Setelah shift**: Ekspor Excel, atau `python -m app.labeling export --shift SH-…` (CSV label, kalibrasi, konfigurasi, dan data per frame ke `<folder rekaman>/Label/`).

Ringkasan per meja (PERCLOS, label mata, label + SP-7) juga tampil di halaman **Rekaman**, tepat di bawah tampilan kamera. Hasil **selalu ditampilkan** di kedua halaman (21/12): dashboard admin hanya dibuka peneliti, operator memakai tablet. Sebelumnya hasil disembunyikan secara bawaan agar tidak memengaruhi jawaban SP-7 operator. Tablet tidak menerima data pelabelan apa pun.

### Overlay wajah di live view (21/12)

Tombol **Tampilkan overlay wajah** di kartu kamera wajah (halaman Rekaman) dan pratinjau **Lihat kamera** di tabel kalibrasi menggambar di atas live view:

- kontur wajah (putih), kontur kedua mata (hijau = terbuka, merah = tertutup, kuning = tidak pasti), dan garis arah kepala (biru; merah bila kepala di luar batas pose);
- panel: subjek, status mata (dan alasannya bila tidak pasti), EAR kiri/kanan dengan ambang kalibrasi, yaw/pitch relatif terhadap acuan kalibrasi beserta batasnya, PERCLOS dan coverage window terakhir, fps, serta umur data.

Angkanya berasal dari proses pelabelan di server, sama dengan data penelitian; overlay tidak menjalankan MediaPipe di browser dan tidak mengubah rekaman. Selama overlay ditampilkan, dashboard meminta cuplikan ±7 kali per detik (`GET /api/admin/labeling/live/<meja>`); permintaan itu juga membuat proses pelabelan membaca stream meja tersebut walau shift belum mulai (berhenti 15 detik setelah overlay ditutup), sehingga posisi kamera dan EAR bisa dicek sebelum kalibrasi. Komunikasi API ↔ proses pelabelan lewat file `labeling/live-<meja>.json` dan `labeling/live-want-<meja>` (tanpa jaringan). Status mata sebelum sesi berjalan memakai kalibrasi subjek yang menurut jadwal duduk di meja itu; tanpa kalibrasi, garis dan EAR tetap tampil dengan status "Belum dikalibrasi".

Keterbatasan: overlay bisa sedikit tertinggal dari video (data ±7 kali per detik, ditambah jeda jaringan; umur data ditampilkan). Overlay mati secara bawaan karena menambah lalu lintas ke dashboard dan beban proses pelabelan.

### Hitung ulang

| Perintah | Kegunaan | MediaPipe |
|---|---|---|
| `recompute --shift SH-… [--source live\|offline]` | Setelah kalibrasi susulan atau ganti parameter, dari CSV per frame | Tidak |
| `process-recordings --shift SH-…` | Label dari file video: proses langsung tidak berjalan atau ada celah. Hasil bersumber `offline` | Ya |
| `refine --shift SH-…` | Pasangkan ulang dengan SP-7 | Tidak |
| `export`, `show-config` | Ekspor dan lihat parameter | Tidak |
| `benchmark --video file.mp4` | Ukur kecepatan di mesin ini | Ya |

Semua dijalankan sebagai `python -m app.labeling …` dari `server/`. Hitung ulang idempoten dan tidak mengubah video atau CSV mentah. Window yang sudah dilabeli dengan kalibrasi tertentu hanya diganti dengan `--replace-calibration`. Jalankan pemrosesan video setelah shift, bukan saat merekam.

## 4. Parameter

File JSON di `ATC_LABELING_CONFIG` (default `<ATC_DATA_DIR>/labeling-config.json`); cukup isi yang diubah. Mulai ulang `atc-labeler` setelah mengubahnya.

| Kunci | Bawaan | Arti |
|---|---|---|
| `window_s`, `stride_s` | 60, 10 | Window dan pergeseran |
| `perclos_threshold` | 0.30 | Label mata 1 bila PERCLOS **lebih besar** dari ini |
| `min_valid_coverage` | 0.90 | Porsi window yang harus teramati |
| `max_observation_gap_ms` | 100 | Jarak maksimal antar sampel |
| `fatigue_sp7_min` | 5 | Alternatif konservatif: 6 |
| `nonfatigue_sp7_max` | 3 | |
| `sp7_max_delta_s` | 10 | Selisih maksimal akhir window → SP-7 |
| `sp7_time_source` | `submitted_at` | Atau `started_at` (saat form dibuka) |
| `closure_ratio` | 0.80 | Proxy P80 |
| `calibration_scope` | `subject_station` | Atau `subject` (lintas meja, belum divalidasi) |
| `calibration_max_age_h` | 24 | Umur kalibrasi terhadap awal sesi |
| `calibration_lead_s`, `calibration_open_s`, `calibration_closed_s` | 3, 10, 5 | Durasi perekaman |
| `calibration_min_samples`, `calibration_min_ear_range` | 60, 0.08 | Syarat kalibrasi sah |
| `max_yaw_deg`, `max_pitch_deg` | 30, 25 | Penyimpangan pose dari saat kalibrasi |
| `min_eye_width_px` | 12 | Wajah terlalu kecil |
| `inference_max_width` | 0 | Perkecil frame inferensi (0 = asli) |

Versi konfigurasi = hash seluruh parameter + versi algoritme. Versi pertama yang dipakai sebuah shift **dikunci**: mengubah file saat shift berjalan tidak mengubah ambangnya. Hitung ulang dengan parameter lain menambah baris berversi baru, tidak menimpa. Contoh membandingkan SP-7 ≥ 5 dan ≥ 6:

```bash
echo '{"fatigue_sp7_min": 6}' > /tmp/sp7-6.json
python -m app.labeling recompute --shift SH-XXXXXXXX --config /tmp/sp7-6.json
```

## 5. Aturan

**Status mata** per frame: kedua mata tertutup → `CLOSED`; keduanya terbuka → `OPEN`; selain itu (beda, wajah hilang, pose di luar batas, wajah kecil, mata di luar gambar, sedang kalibrasi) → `UNKNOWN`. Tertutup bila `EAR ≤ EAR_buka − 0,80 × (EAR_buka − EAR_tutup)` per mata.

**PERCLOS** = durasi CLOSED / (CLOSED + OPEN) dalam window `[awal, awal+60)` relatif terhadap awal sesi. Selang antar dua sampel dihitung hanya bila keduanya OPEN/CLOSED dan berjarak ≤ 100 ms. Semua penutupan dihitung, termasuk kedipan.

**Label**:

| Kondisi | `refined_label` | Status |
|---|---|---|
| PERCLOS > 0,30 dan SP-7 ≥ 5 | 1 | `FATIGUE` |
| PERCLOS ≤ 0,30 dan SP-7 ≤ 3 | 0 | `NON_FATIGUE` |
| Tidak sepakat, atau SP-7 di antara ambang | −1 | `UNCERTAIN` |
| Tidak ada SP-7 yang berpasangan | kosong | `PENDING_SP7` |
| Coverage kurang / belum dikalibrasi | kosong | `INSUFFICIENT_DATA` / `CALIBRATION_REQUIRED` |

**Pasangan SP-7**: satu window valid dari sesi dan subjek yang sama, berakhir paling lama 10 detik sebelum waktu SP-7. Skor tidak diteruskan ke window lain. Bila dua SP-7 berbeda jatuh pada satu window, keduanya disimpan (`sp7_matches`) dan hasilnya `UNCERTAIN`.

## 6. Data

- **`perclos_windows`**: satu baris per sesi × sumber (`live`/`offline`) × versi konfigurasi × window, dengan seluruh field di spesifikasi §8, ditambah `unknown_detail` (detik per alasan). `session_id` = `<shift_id>-S<sesi>`, `participant_id` = ID subjek.
- **`eye_calibrations`**: baseline per mata, ambang, pose acuan, metode, status. Kalibrasi `VALID` tidak diubah.
- **`labeling_configs`, `labeling_shift_configs`**: isi tiap versi dan versi yang dikunci per shift.
- **CSV per frame** `labeling/<shift_id>/<meja>_S<sesi>_<subjek>_<sumber>….csv`: `session_id, participant_id, capture_timestamp, elapsed_ms, frame_id, ear_left, ear_right, ear_mean, eye_state, tracking_valid, quality_reason, calibration_id, yaw_deg, pitch_deg, eye_width_px, extractor_reason`. Sekitar 140 byte per frame, jadi ±240 MB untuk 2 meja × 8 jam pada 30 fps (dihitung dari file uji).
- Kolom `eye_state` di CSV mengikuti kalibrasi yang tersedia **saat frame diproses**; label resmi ada di tabel window.

**Waktu.** Offline: awal segmen + PTS (sama dengan definisi dataset video). Live: PTS stream dipetakan ke jam server dengan selisih terkecil antara waktu tiba dan PTS, sehingga masih memuat latensi capture–encode yang belum diukur.

## 7. Pengujian

```bash
cd server && python -m pytest                       # tanpa MediaPipe: tes integrasinya dilewati
ATC_TEST_FACE_IMAGE=wajah.jpg .venv-labeling/bin/python -m pytest tests/test_labeling_*.py
```

(`.venv-labeling` perlu `pip install -r requirements-dev.txt` juga.)

| Berkas | Cakupan |
|---|---|
| `test_labeling_core.py` | Semua kasus wajib spesifikasi §11 untuk EAR, window, aturan SP-7, konfigurasi |
| `test_labeling_service.py` | Kalibrasi, warm-up, ganti sesi, mulai ulang di tengah sesi, hitung ulang idempoten, SP-7 lewat service tablet, error inferensi, ekspor, API, API tidak mengimpor MediaPipe |
| `test_labeling_mediapipe.py` | MediaPipe + PyAV nyata dari file video sampai label (foto wajah tidak disimpan di repo) |

Uji ujung ke ujung manual (2026-12-07, Windows, MediaMTX v1.21.3, dua kamera virtual 820×1024 30 fps berisi foto wajah, window diperpendek menjadi 20 detik):

- kalibrasi live lewat dashboard API: 4 dari 4 `VALID`;
- pola mata terpejam 40% → PERCLOS 0,396; mata terbuka → 0,000; kursi kosong → `INSUFFICIENT_DATA` (`no_face`);
- SP-7 lewat API tablet terpasang ke window yang benar;
- proses pelabelan dimatikan saat merekam: file rekaman terus bertambah; setelah dinyalakan lagi pelabelan berlanjut;
- `process-recordings` pada rekaman MediaMTX memberi PERCLOS yang sama dengan jalur live dan mengisi celahnya.

Mata "tertutup" pada uji ini **dibuat sintetis**. Uji ini membuktikan rangkaiannya, bukan akurasi deteksi.

## 8. Benchmark

| Mesin | Input | Hasil |
|---|---|---|
| Laptop pengembangan, i7-11800H, Windows | file 1280×720, 60 detik | 104 fps, inferensi 9,2 ms (p95 10,5 ms), ±45% satu core per kamera pada laju asli |
| Laptop pengembangan, live 2 kamera 820×1024 | RTSP | 30 fps per kamera, inferensi 11–12 ms |
| **GEEKOM A5, Ryzen 7 5825U, Fedora** | — | **Belum diuji** |

Prosedur di server target, sebelum pengambilan data:

1. `python -m app.labeling benchmark --video <rekaman wajah 720p>` (lihat §2 untuk memblokir jaringan).
2. Shift mode uji 30 menit dengan 4 kamera dan `atc-labeler` aktif. Bandingkan FPS rekaman dan CPU di halaman Sistem dengan dan tanpa `atc-labeler`.
3. Periksa di `journalctl -u atc-labeler` (dicatat tiap menit): `effective_fps`, `inference_ms_p95`, `dropped_frames`, `errors`, `restarts`, `cpu_percent`, `rss_mb`, coverage.
4. Bila coverage turun karena `gap`, atur `inference_max_width` (mis. 640) lalu cek akurasi mata.

Pemasangan di Fedora (pustaka sistem, `IPAddressDeny`, `MemoryMax`) juga belum dijalankan pada mesin Fedora.

## 9. Asumsi

- Kamera tidak dicerminkan; "kiri/kanan" = sisi tubuh subjek.
- Satu wajah per kamera adalah subjek yang ditugaskan di meja itu.
- "Sesi" label = satu penugasan (subjek di meja pada satu sesi shift); window tidak pernah melewati Ganti sesi.
- Waktu SP-7 = waktu server saat jawaban disimpan.
- Window dihitung 3 detik setelah berakhir agar frame terakhirnya sempat diproses. Sampel pertama sesudah batas hanya dipakai untuk menutup selang terakhir.
- Perbandingan `closure_ratio ≥ 0,80` inklusif.

## 10. Keterbatasan

- **Ambang belum divalidasi.** EAR MediaPipe berbeda dari Dlib: pada foto wajah uji, EAR mata *terbuka* sekitar 0,21, tepat di ambang 0,2 FF-YOLO. PERCLOS di sini adalah *proxy P80 berbasis EAR*, perlu dibandingkan dengan anotasi manual.
- **Tidak identik dengan paper.** FF-YOLO memakai Dlib, sampel 1 fps, EAR < 0,2, dan NASA-TLX ≥ 7 dengan label biner. Di sini MediaPipe, 30 fps, kalibrasi per subjek, SP-7, dan kelas `UNCERTAIN`.
- **Sedikit window mendapat label fusi.** Dengan SP-7 tiap 15 menit, paling banyak satu window per pengisian. SP-7 baseline di awal sesi tidak punya window sebelumnya. Dalam sesi 60 menit biasanya hanya sekitar 3 window per operator.
- Saat mengisi SP-7 operator melihat tablet; bila itu membuat window berpasangan menjadi `INSUFFICIENT_DATA`, SP-7 tersebut tidak terpasang. Cek proporsinya di pilot.
- Kepala tertunduk di luar batas pose menjadi UNKNOWN, sehingga kantuk dengan kepala terkulai bisa kurang terhitung.
- Tangan atau benda yang menutupi mata, silau kacamata, dan bingkai tidak dideteksi secara khusus; MediaPipe tetap menebak landmark.
- Bila ada orang lain di gambar, MediaPipe bisa mengikuti wajah yang salah.
- Kalibrasi tidak memverifikasi identitas; peneliti harus memastikan orang yang duduk sesuai.
- Proses langsung yang dimulai ulang tidak mengarang window yang terlewat; isi dengan `recompute` atau `process-recordings`.

## 11. Perlu keputusan protokol

1. Persetujuan subjek untuk analisis wajah, dan untuk metrik MediaPipe bila blokir jaringan tidak dipakai.
2. SP-7 ≥ 5 (utama) atau ≥ 6, dan apakah dibandingkan keduanya.
3. Waktu acuan SP-7: saat disimpan atau saat form dibuka.
4. Apakah perlu SP-7 di akhir sesi (atau interval pasangan lebih lebar) agar lebih banyak window berlabel fusi.
5. Kalibrasi per meja (bawaan) atau cukup per subjek.
6. Apakah kedipan singkat tetap dihitung (mengubah definisi berarti mengevaluasi ulang ambang 30%).
7. Rancangan anotasi manual dan pilot study untuk memvalidasi ambang EAR, PERCLOS, dan quality gate.

SP-7 yang membentuk label fusi tidak bisa dipakai lagi untuk memvalidasinya; PVT-B dapat menjadi pembanding independen, bukan ground truth per window. Bila model dilatih dengan fitur mata yang juga membentuk label, waspadai *target leakage*, dan bagi data per subjek/sesi, bukan acak per window yang saling tumpang tindih.

## Referensi

- *FF-YOLO: An Improved YOLO11-Based Fatigue Detection Algorithm for Air Traffic Controllers*, Applied Sciences 15(13), 7503, §3.1.2.
- Dokumentasi [MediaPipe Face Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker/python).
- Rujukan lain tercantum di spesifikasi §13 (belum diverifikasi ulang di implementasi ini).
