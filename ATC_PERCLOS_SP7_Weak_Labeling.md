# Implementation Brief — ATC Initial Fatigue Labeling (MediaPipe + PERCLOS + SP-7)

## 1. Tujuan dan ruang lingkup

Tambahkan fitur **initial fatigue labeling (weak labeling)** pada sistem pengambilan data ATC yang sudah ada. Gunakan PERCLOS dari video wajah sebagai indikator objektif awal, kemudian kombinasikan dengan skor Samn–Perelli 7-point Fatigue Scale (SP-7) menggunakan aturan AND untuk memperoleh label awal dengan tingkat keyakinan lebih tinggi.

Fitur ini merupakan alat bantu pelabelan dataset penelitian, **bukan diagnosis fatigue, ground truth independen, atau sistem penentu kelayakan ATC bekerja**. PERCLOS terutama merepresentasikan penutupan mata/kantuk dan tidak mencakup seluruh bentuk mental fatigue.

### Instruksi untuk Claude

- Periksa struktur repository, alur recording, timestamp, session ID, penyimpanan, UI, dan dependencies yang sudah ada sebelum mengimplementasikan perubahan.
- Integrasikan fitur ke sistem existing secara modular; jangan membuat aplikasi baru atau mengganti arsitektur tanpa alasan.
- Gunakan **MediaPipe Face Landmarker**, bukan Dlib. Jangan menambahkan dependency Dlib.
- Gunakan CPU terlebih dahulu. Prioritaskan stabilitas recording video, audio, dan data lain yang sudah tersedia.
- Pertahankan format data dan backward compatibility; gunakan penambahan schema/field atau sidecar files jika diperlukan.
- Jangan mengubah alur pengambilan suara, mouse, PVT-B, atau SP-7 yang sudah ada, kecuali perubahan minimal untuk integrasi dan timestamp. Bila SP-7 belum diimplementasikan, tambahkan input skor integer 1–7 pada checkpoint yang dapat dikonfigurasi.
- Jangan mengasumsikan framework, lokasi file, endpoint, atau struktur database tertentu sebelum membaca repository.

## 2. Konfigurasi awal

| Parameter | Nilai |
|---|---|
| Landmark extractor | MediaPipe Face Landmarker |
| Inference device | CPU |
| Jumlah wajah | 1 (narasumber) |
| Target camera FPS | 30 FPS, pertahankan recording asli |
| Window PERCLOS | 60 detik |
| Sliding stride | 10 detik |
| Overlap | 50 detik (83.33%) |
| PERCLOS threshold | 0.30 (30%) |
| SP-7 fatigue threshold utama | >= 5 |
| SP-7 severe-fatigue threshold (opsional/sensitivity analysis) | >= 6 |
| SP-7 non-fatigue threshold | <= 3 |
| SP-7 skor 4 | Uncertain |
| Output | Label provisional dan label hasil fusion, metadata kualitas |
| Independent validation | PVT-B, jika tersedia |

Semua threshold, window, stride, parameter kalibrasi EAR, dan quality gate harus configurable dan disimpan bersama versi konfigurasi. Nilai 5 adalah skenario utama berdasarkan pembahasan sebelumnya; nilai 6 adalah alternatif yang lebih konservatif. Jangan mengubah threshold diam-diam saat recording berjalan.

Target hardware yang telah diberikan: GEEKOM A5, AMD Ryzen 7 5825U (8 core/16 thread), RAM 16 GB, AMD integrated graphics, Fedora Linux. FPS aktual dan konsumsi resource harus diukur, bukan diasumsikan.

## 3. Pipeline

```mermaid
flowchart TD
    A[Existing ATC video capture] --> B[MediaPipe Face Landmarker]
    B --> C[EAR and tracking quality]
    C --> D[OPEN / CLOSED / UNKNOWN]
    D --> E[60 s trailing window; stride 10 s]
    E --> F{Window quality valid?}
    F -->|No| G[INSUFFICIENT_DATA]
    F -->|Yes| H[Calculate PERCLOS]
    H --> I[Provisional eye label]
    I --> J[Temporal alignment with SP-7]
    K[Timestamped SP-7 assessment] --> J
    J --> L{Aligned SP-7 available?}
    L -->|No| M[PENDING_SP7]
    L -->|Yes| N[AND rule / label refinement]
    N --> O[FATIGUE / NON_FATIGUE / UNCERTAIN]
    O --> P[Persist labels and provenance]
    M --> P
    G --> P
    P --> Q[Offline evaluation with independent PVT-B if available]
```

Audio dan mouse tetap direkam seperti sebelumnya. Jangan gunakan fitur suara atau mouse sebagai pembentuk label awal pada tahap ini. Apabila fitur tersebut sudah diekstraksi oleh sistem, pertahankan dan sinkronkan menggunakan timestamp yang sama.

## 4. MediaPipe dan Eye Aspect Ratio (EAR)

### 4.1 Ekstraksi landmark

- Gunakan MediaPipe Face Landmarker (Tasks API) dengan model `.task` yang sesuai dan dependency version yang kompatibel dengan environment repository.
- Gunakan mode video/live-stream yang sesuai dengan arsitektur existing, dengan timestamp monotonik dalam milidetik untuk MediaPipe. Mode live-stream dapat melewatkan frame ketika sibuk; jangan menganggap semua frame telah diproses.
- Contoh indeks 6 titik landmark untuk tiap mata, berurutan sesuai formula EAR di bawah:
  - Mata kanan subjek: `[33, 160, 158, 133, 153, 144]`.
  - Mata kiri subjek: `[362, 385, 387, 263, 373, 380]`.
- Verifikasi mapping pada model dan orientasi kamera yang digunakan. Jangan tertukar antara sisi subjek dan sisi tampilan mirrored.
- Konversi koordinat x/y ternormalisasi ke koordinat pixel (x * width, y * height) sebelum menghitung jarak Euclidean untuk menghindari distorsi aspect ratio.

### 4.2 EAR

```text
EAR = (distance(P2, P6) + distance(P3, P5)) / (2 * distance(P1, P4))
```

Hitung `ear_left`, `ear_right`, dan `ear_mean` untuk audit. Jika jarak horizontal mendekati nol atau landmark tidak valid, hasilkan `UNKNOWN`.

### 4.3 Kalibrasi eye closure

Paper FF-YOLO menggunakan Dlib dan threshold EAR 0.2. Jangan langsung menganggap 0.2 pada MediaPipe ekuivalen. MediaPipe menggunakan titik landmark dan model yang berbeda.

Implementasikan kalibrasi per narasumber untuk memperoleh baseline EAR mata terbuka dan mata tertutup dengan data yang valid (misalnya checkpoint kalibrasi singkat, mata terbuka alami dan penutupan mata sukarela dalam kondisi aman sebelum tugas). Simpan baseline per mata, threshold, metode dan status kalibrasi.

Jika memilih pendekatan perkiraan P80, gunakan aturan berikut sebagai kandidat kalibrasi, bukan threshold yang sudah tervalidasi:

```text
closure_ratio = clip((EAR_open - EAR_current) / (EAR_open - EAR_closed), 0, 1)
CLOSED when closure_ratio >= 0.80
```

Ekuivalen dengan `EAR_current <= EAR_open - 0.80 * (EAR_open - EAR_closed)`. Ini merupakan estimasi penutupan kelopak berdasarkan EAR, bukan pengukuran langsung 80% pupil tertutup. Sebut fitur `ear_based_perclos` atau `PERCLOS-P80 proxy` sampai kesesuaiannya diverifikasi dengan anotasi manual. Bila pendekatan kalibrasi existing lebih tepat, gunakan pendekatan tersebut dan dokumentasikan.

Aturan awal bilateral yang diusulkan: kedua mata valid dan keduanya CLOSED -> CLOSED; keduanya valid dan keduanya OPEN -> OPEN; disagreement atau salah satu mata tidak valid -> UNKNOWN. Aturan ini konservatif dan dapat dievaluasi ulang dari pilot data. Jangan mengklasifikasikan tracking failure, wajah hilang, occlusion, atau head pose ekstrem sebagai mata tertutup. Jika kalibrasi belum tersedia, simpan EAR tetapi jangan keluarkan label berbasis threshold yang belum disetujui.

## 5. PERCLOS sliding window (near-real-time)

Gunakan trailing window 60 detik dan update setiap 10 detik, mengikuti timeline capture yang sama dengan data lain. Window pertama baru terbentuk pada t=60 s setelah session start.

```text
W1 = [0, 60) s
W2 = [10, 70) s
W3 = [20, 80) s
...
```

Pada 30 FPS terdapat nominal 1,800 frame per window, tetapi gunakan timestamp aktual untuk menangani jitter, frame drop, dan perubahan FPS.

### 5.1 Rumus

```text
PERCLOS = valid_closed_duration / valid_observed_duration
PERCLOS_percent = PERCLOS * 100
valid_observed_duration = valid_closed_duration + valid_open_duration
coverage = valid_observed_duration / window_duration
```

Pada FPS benar-benar konstan dengan coverage valid, pendekatan frame-based `closed_valid_frames / total_valid_frames` juga dapat digunakan. Jangan membagi jumlah frame CLOSED dengan 1,800 jika tidak semua frame berhasil diamati.

Gunakan timestamp capture, bukan timestamp callback selesai. Untuk integrasi durasi, interval antara observasi berurutan boleh direpresentasikan sebagai keadaan sampel sebelumnya hanya bila kedua observasi valid dan gap cukup kecil. Gap besar, interval tanpa pengamatan, atau observasi invalid harus dihitung sebagai unknown (bukan OPEN/CLOSED). Potong interval pada batas window dan hindari double counting. Gunakan trailing window yang sudah selesai tanpa melihat data masa depan.

### 5.2 Quality gate (usulan engineering, perlu pilot study)

- `min_valid_coverage = 0.90` (minimal 54 dari 60 detik teramati secara valid).
- `max_observation_gap_ms = 100` sebagai konfigurasi awal untuk target 30 FPS; evaluasi terhadap FPS aktual.
- Jika coverage kurang, belum selesai warm-up, tidak ada wajah yang valid, atau kalibrasi invalid, hasilkan status yang sesuai (`INSUFFICIENT_DATA`, `WARMUP`, `CALIBRATION_REQUIRED`), bukan label 0.
- Simpan effective processed FPS, frame counts, valid/unknown durations dan coverage. Jika processing tertinggal, prioritaskan recording asli dan catat frame drop.
- Gunakan semua penutupan yang memenuhi kriteria EAR terkalibrasi sebagai implementasi awal. Jangan diam-diam menghapus kedipan berdasarkan durasi. Jika ingin menerapkan blink exclusion, jadikan konfigurasi/eksperimen terpisah; perubahan definisi memerlukan evaluasi ulang threshold PERCLOS.

## 6. Initial label dari PERCLOS (near-real-time)

Untuk setiap window valid:

```python
if perclos > 0.30:
    eye_label = 1  # FATIGUE_CANDIDATE
else:
    eye_label = 0  # NON_FATIGUE_CANDIDATE
```

Perbandingan dilakukan dengan nilai fraksi presisi penuh, bukan nilai persen yang sudah dibulatkan untuk UI. Nilai tepat 0.30 termasuk kategori 0. Label ini provisional dan bukan label final hasil AND.

## 7. SP-7 dan label refinement dengan aturan AND

SP-7 adalah skor subjektif integer 1–7. Gunakan skor aktual, timestamp pengisian/submit, participant ID, session ID, dan assessment ID. Jangan menebak skor SP-7 ketika tidak tersedia. Jangan mengganggu pekerjaan ATC dengan prompt periodik yang tidak disetujui protokol penelitian.

### 7.1 Decision table (skenario utama: SP-7 >= 5)

| PERCLOS | SP-7 | Refined label | Status |
|---|---|---:|---|
| > 30% | 5–7 | 1 | FATIGUE |
| <= 30% | 1–3 | 0 | NON_FATIGUE |
| > 30% | 1–3 | -1 | UNCERTAIN |
| <= 30% | 5–7 | -1 | UNCERTAIN |
| Any valid value | 4 | -1 | UNCERTAIN |
| Any valid value | Tidak ada skor yang aligned | null | PENDING_SP7 |
| Invalid/insufficient | Any | null | INSUFFICIENT_DATA (atau status kualitas relevan) |

Aturan alternatif severe fatigue memakai SP-7 >= 6. Pada konfigurasi tersebut skor 4–5 merupakan intermediate/uncertain, bukan non-fatigue. Hindari aturan `else: NON_FATIGUE`, karena disagreement bukan bukti non-fatigue.

```python
def refine_label(perclos, window_valid, sp7_aligned, fatigue_sp7_min=5):
    if not window_valid or perclos is None:
        return None, "INSUFFICIENT_DATA"
    if sp7_aligned is None:
        return None, "PENDING_SP7"
    if not isinstance(sp7_aligned, int) or isinstance(sp7_aligned, bool) or not 1 <= sp7_aligned <= 7:
        return None, "INVALID_SP7"
    if perclos > 0.30 and sp7_aligned >= fatigue_sp7_min:
        return 1, "FATIGUE"
    if perclos <= 0.30 and sp7_aligned <= 3:
        return 0, "NON_FATIGUE"
    return -1, "UNCERTAIN"
```

Pseudocode di atas menjelaskan logika; implementasi nyata harus memakai konfigurasi threshold dan validasi input sesuai codebase. Gunakan `null`/`None` untuk data yang belum tersedia, bukan `-1` atau `0`.

### 7.2 Temporal alignment — wajib

SP-7 tidak harus diisi setiap 10 detik. Pada saat recording, keluarkan `eye_label` terlebih dahulu. Label hasil AND boleh muncul setelah SP-7 yang relevan tersedia (near-real-time jika tersedia, atau retrospective/post-processing jika belum).

Default konservatif yang diusulkan: untuk SP-7 pada waktu `t_sp7`, pilih satu window valid dari session yang sama dengan end timestamp paling dekat **sebelum atau tepat pada** `t_sp7`, maksimal selisih satu stride (10 detik). Lebih baik gunakan timestamp checkpoint yang merepresentasikan kondisi yang dinilai jika protokol sudah mendefinisikannya. Jika tidak ada pasangan valid, jangan memaksakan fusion. Simpan delta timestamp dan policy version. Jika ada beberapa assessment yang memetakan ke satu window, pertahankan provenance dan selesaikan konflik secara eksplisit, jangan overwrite diam-diam.

Contoh: SP-7 diisi pada t=120 s dengan skor 6; window [60,120) s memiliki PERCLOS 35% -> refined label 1. Window [0,60) s tidak otomatis mendapatkan skor SP-7 yang sama.

Jika SP-7 hanya diisi pre/post shift, hanya window sekitar checkpoint yang memenuhi alignment yang boleh memperoleh refined label. SP-7 sebelum recording mungkin tidak mempunyai window video yang cocok; jangan membuat data fiktif. Pertahankan eye-only labels untuk window lain. Bila protokol nantinya mendukung interval alignment lebih lebar, jadikan policy configurable, terdokumentasi, dan divalidasi. Hindari forward-fill satu skor SP-7 ke seluruh shift.

## 8. Penyimpanan dan provenance

Gunakan schema existing bila tersedia, atau simpan sidecar CSV/JSONL/DB table secara additive. Minimal sediakan:

### Per-frame / eye observation

```text
session_id, participant_id, capture_timestamp, elapsed_ms, frame_id,
ear_left, ear_right, ear_mean, eye_state, tracking_valid, quality_reason,
calibration_id
```

### Per-window / provisional and refined labels

```text
window_id, session_id, participant_id, window_start, window_end,
window_size_s, stride_s, frames_processed, frames_valid, effective_fps,
closed_duration_s, open_duration_s, unknown_duration_s, valid_coverage,
perclos, perclos_threshold, window_quality_status, eye_label,
eye_label_status, sp7_score, sp7_timestamp, sp7_assessment_id,
sp7_alignment_delta_s, refined_label, refined_label_status,
fatigue_sp7_min, nonfatigue_sp7_max, calibration_id, config_version,
label_version, created_at, updated_at
```

`perclos` disimpan sebagai fraksi 0–1. Gunakan `perclos_percent` hanya sebagai field derivatif jika diperlukan. Simpan skor SP-7 mentah secara terpisah dari hasil alignment. Gunakan session-relative monotonic timestamps untuk sinkronisasi dan UTC timestamps untuk audit, dengan mapping clock yang konsisten antar-modalitas. Jangan menyimpan waktu hasil inference sebagai waktu capture.

Pertahankan raw recording dan raw features sesuai kebijakan penelitian. Label refinement/recompute harus idempotent, dapat diaudit, dan tidak merusak data mentah maupun label provisional. Jika schema existing berbeda, petakan field di atas secara semantik alih-alih menduplikasi data tanpa alasan.

## 9. Integrasi UI (jika sistem existing memiliki UI)

Tambahkan panel ringkas yang menampilkan PERCLOS terbaru (%), status warm-up/quality, effective FPS atau coverage, dan label mata sementara. Tampilkan skor SP-7 beserta waktu assessment bila tersedia serta refined label secara terpisah. Jangan tampilkan PENDING_SP7 atau INSUFFICIENT_DATA sebagai NON_FATIGUE. Jangan tampilkan label sebagai diagnosis atau alarm kelayakan bekerja; hindari gangguan terhadap operator. Jika label dapat mempengaruhi jawaban SP-7, sembunyikan hasil inferensi dari narasumber hingga assessment selesai atau gunakan tampilan khusus peneliti.

## 10. Performance dan reliability

- Reuse frame stream yang sudah ada; jangan membuka kamera kedua kali bila tidak diperlukan.
- Jalankan inference di worker terpisah atau mekanisme non-blocking sesuai arsitektur existing. Gunakan bounded queue dan tangani backpressure; raw recording harus tetap berjalan jika inference lambat/gagal.
- Simpan ring buffer fitur/timestamp untuk window, bukan 1,800 frame gambar penuh hanya untuk menghitung PERCLOS.
- Jalankan MediaPipe CPU-only terlebih dahulu; resize frame inference bila perlu tanpa mengubah recording asli. Validasi akurasi mata setelah resize.
- Logging: inference latency, effective FPS, dropped frames, queue depth, CPU/RAM, valid coverage, error/restart; jangan mengklaim target 30 FPS tercapai tanpa benchmark.
- Tangani session reset, timestamp tidak monotonik, camera disconnect, process failure, dan shutdown. Jangan mencampur window antar-session.
- Lindungi data wajah, audio, dan skor subjektif; gunakan participant ID pseudonim, akses terbatas, serta retensi sesuai persetujuan penelitian.

## 11. Testing dan acceptance criteria

Tambahkan unit tests dan integration tests sesuai stack existing. Contoh test wajib:

| Kasus | Ekspektasi |
|---|---|
| Belum mencapai 60 s | WARMUP, tidak ada label |
| 18 s closed dari 60 s valid | PERCLOS 0.30, eye_label 0 |
| 21 s closed dari 60 s valid | PERCLOS 0.35, eye_label 1 |
| PERCLOS 0.35, SP-7 5 | Refined 1 (threshold utama) |
| PERCLOS 0.35, SP-7 5, threshold alternatif 6 | Refined -1 |
| PERCLOS 0.20, SP-7 3 | Refined 0 |
| PERCLOS 0.35, SP-7 2 | Refined -1 |
| PERCLOS 0.20, SP-7 6 | Refined -1 |
| PERCLOS 0.30, SP-7 3 | Refined 0 |
| SP-7 4 | Refined -1 untuk window valid |
| SP-7 missing/stale/wrong session | PENDING_SP7; eye_label tetap tersimpan |
| SP-7 di luar 1–7 | INVALID_SP7 atau ditolak saat input |
| Coverage 80% | INSUFFICIENT_DATA |
| 20 s CLOSED, 35 s OPEN, 5 s UNKNOWN | PERCLOS 20/55, coverage 55/60; lolos gate awal |
| Wajah hilang atau gap besar | UNKNOWN; tidak dianggap CLOSED |
| Window boundary/overlap | Durasi tidak double count; update setiap 10 s |
| Repeated refinement dengan input sama | Tidak membuat duplikat atau mengubah raw data |
| MediaPipe gagal atau lambat | Recording existing tetap berjalan, kualitas inference tercatat |

Acceptance tambahan:
- MediaPipe berjalan tanpa Dlib dependency.
- Provisional label tersedia ketika window valid selesai, tanpa menunggu seluruh sesi atau pengisian SP-7.
- Refined label hanya tersedia bila SP-7 aligned; disagreement dipertahankan sebagai UNCERTAIN.
- Fitur audio/mouse dan workflow existing tetap berfungsi.
- Laporkan benchmark pada perangkat target jika dapat diakses; jika tidak, sediakan prosedur benchmark dan tandai belum diuji pada perangkat tersebut.

## 12. Evaluasi metodologis

- PERCLOS 30% adalah kandidat threshold dari literatur, bukan nilai universal. Perubahan dari Dlib ke MediaPipe, definisi closure, dan sampling dapat mengubah distribusi PERCLOS. Verifikasi terhadap anotasi mata manual dan lakukan pilot study.
- Bandingkan threshold SP-7 >=5 dan >=6, serta kandidat PERCLOS jika diperlukan, pada data kalibrasi terpisah dari data evaluasi. Laporkan class balance, coverage, abstention/uncertain rate, dan metrik yang relevan.
- SP-7 yang digunakan untuk membentuk refined label tidak dapat digunakan lagi sebagai validasi independen label tersebut. PVT-B dapat menjadi pembanding independen jika tersedia dan temporally aligned, tetapi bukan ground truth per-window otomatis.
- Jika model dilatih menggunakan fitur mata yang juga membentuk label, perhatikan circularity/target leakage. Evaluasi terhadap ukuran independen dan laporkan keterbatasannya. Hindari split acak pada window overlap; gunakan split participant/session yang sesuai.
- Jangan menginduksi severe fatigue pada ATC aktif untuk mengejar jumlah label. Ikuti protokol etik dan keselamatan penelitian.

## 13. Referensi dan batas adaptasi

1. *FF-YOLO: An Improved YOLO11-Based Fatigue Detection Algorithm for Air Traffic Controllers* (2025). Applied Sciences 15(13), 7503. https://doi.org/10.3390/app15137503 — Section 3.1.2 (Dataset Labeling): dasar pendekatan PERCLOS, periode satu menit, kandidat threshold 30%, dan kombinasi indikator objektif/subjektif. Metode asli menggunakan Dlib; MediaPipe dan SP-7 di brief ini adalah adaptasi, bukan reproduksi identik. Jangan klaim 30 FPS atau stride 10 s sebagai konfigurasi asli paper ini.
2. *Detection of Operator Fatigue in the Main Control Room of a Nuclear Power Plant Based on Eye Blink Rate, PERCLOS and Mouse Velocity* (2023). Applied Sciences 13(4), 2718. https://doi.org/10.3390/app13042718 — rujukan pemilihan kandidat window 60 s dan stride 10 s pada konteks operator ruang kontrol; bukan bukti optimal universal untuk ATC atau aturan threshold di brief ini.
3. Dokumentasi MediaPipe Face Landmarker (Python): https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker/python — API, mode video/live-stream, timestamp dan behavior inference. Verifikasi dependency/model yang kompatibel dengan codebase.
4. *Remote Tower Air Traffic Controller Fatigue Detection Based on Eye-Tracking and EEG Fusion* — https://doi.org/10.3390/aerospace13060549 — kandidat rujukan untuk pembagian SP-7 1–3 vs 5–7 yang dibahas sebelumnya. Verifikasi teks publikasi sebelum mengutip secara formal.

Aturan AND PERCLOS + SP-7, uncertain class, kalibrasi EAR, quality gate, alignment maksimal 10 s, dan penyimpanan di brief ini adalah **usulan implementasi penelitian**, bukan klaim bahwa keseluruhan metode telah divalidasi oleh salah satu paper. Jangan mengutipnya sebagai hasil eksperimen yang sudah terbukti.

## 14. Deliverables Claude

1. Ringkasan arsitektur existing dan rencana integrasi file/module yang akan diubah.
2. Implementasi fitur dengan konfigurasi, kalibrasi, timestamp, quality gate, provisional label, dan SP-7 refinement.
3. Integrasi penyimpanan/UI sesuai kebutuhan existing tanpa merusak recording.
4. Unit dan integration tests serta hasil aktual yang bisa dijalankan.
5. Dokumentasi cara menjalankan, mengatur threshold, melakukan kalibrasi dan benchmark, serta mengekspor/menghitung ulang label.
6. Ringkasan perubahan, asumsi, keterbatasan, dan bagian yang masih membutuhkan keputusan protokol penelitian. Jangan mengarang hasil testing atau benchmark.
