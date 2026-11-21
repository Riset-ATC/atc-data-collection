# Arsitektur Kuesioner KSS / SP-7 (K1)

Dokumen ini melengkapi [`arsitektur_video_collection.md`](arsitektur_video_collection.md) §18. Isinya aturan kuesioner yang dipindah dari branch `test-questionnaire` (Node.js) ke FastAPI, dan **daftar penyesuaian sisi admin**.

Label: **[Fakta]** dari kode/uji, **[Keputusan]** pemilik proyek, **[Usulan]** belum disetujui.

## 1. Prinsip **[Keputusan 19/11]**

- **Sisi tablet tidak diubah.** Tampilan dan perilaku halaman tablet sama dengan branch kuesioner, yaitu jadwal KSS/SP-7, reminder, tunda, dan grace.
  - `web/participant/` dan `web/shared/` disalin **identik byte-per-byte** dari `origin/test-questionnaire` (hash SHA-256 dicek, 21/11).
- **Yang disesuaikan hanya sisi admin**, agar cocok dengan video collection (§3).
- **Soal KSS (9 pilihan) dan SP-7 (7 pilihan) tetap di `web/shared/instruments.js`.** Soal tidak bisa diedit dari admin, karena instrumen baku harus sebanding antar-shift.
  - **[Fakta]** Teks Indonesianya ditandai *"TERJEMAHAN KERJA — belum diverifikasi peneliti"*. Peneliti wajib memverifikasinya terhadap terjemahan tervalidasi sebelum uji lapangan.

## 2. Aturan yang dipindah apa adanya **[Fakta]**

Sumber: `src/services/{assessments,scheduler,sessions,tablets}.js` dan `src/config.js` di branch kuesioner. Implementasi: `server/app/services/questionnaire.py`.

| Aturan | Nilai |
|---|---|
| Baseline | Dibuat `DUE` saat sesi mulai, untuk setiap peserta sesi |
| Periode KSS/SP-7 | Tiap **15 menit**, tetap terhadap `schedule_anchor = max(mulai sesi, submit baseline)` per peserta. Tidak ada slot periodik sebelum baseline disimpan |
| Reminder terlambat-mulai | `due + 2, +4, +6 menit …` selama `DUE`. Hanya reminder terbaru yang dibuat; yang terlewat tidak ditembakkan beruntun |
| Tunda (DEC-22) | `DUE → DEFERRED` (alasan `tugas_operasional`/`lainnya`). **Satu** pengingat pada `deferred_at + 5 menit`, dan statusnya tetap `DEFERRED` |
| Resume | `DEFERRED → DUE`; reminder berlanjut pada kelipatan interval berikutnya |
| Satu form aktif | Slot baru tiba saat slot lama `DUE`/`DEFERRED` → slot lama `MISSED (superseded_by_next_slot)`. Saat `IN_PROGRESS` → slot baru `MISSED (overlap_with_in_progress)` |
| Backend mati | Slot terlewat → `MISSED (not_offered_backend_offline)`, tanpa backlog form |
| Akhir sesi | `DUE`/`DEFERRED` → `MISSED (session_closed)`. `IN_PROGRESS` boleh disimpan ≤ **5 menit** (`submitted_after_session_end`); lewat dari itu → `INCOMPLETE` |
| Slot di/after batas sesi | Tidak pernah ditawarkan (DEC-23) |
| Submit | Wajib `Idempotency-Key`; retry identik mengembalikan hasil yang sama. Skor KSS 1–9, SP-7 1–7, tanpa nilai bawaan. Waktu = jam server; jam perangkat hanya metadata |
| Mode uji | Interval khusus (periode/pengingat/grace/tunda, detik) **hanya** saat `ATC_TEST_MODE=true`; shift diberi label MODE UJI |
| API tablet | Path, bentuk respons, dan format error `{error: {code, message, detail}}` sama; 401 untuk tautan tidak berlaku |
| Header keamanan | CSP `default-src 'self'`, `nosniff`, `no-referrer`, `X-Frame-Options: DENY` untuk `/p/`, `/shared/`, `/api/participant/` |

Skenario uji `tests/scheduler.test.js` dan `tests/assessment.test.js` branch kuesioner dipindah ke `server/tests/test_questionnaire.py` (bagian A, nomor [3]–[10] sama dengan aslinya), dan semuanya lulus.

## 3. Penyesuaian sisi admin

| Di branch kuesioner | Di sistem ini | Alasan |
|---|---|---|
| Sesi kuesioner dimulai/diakhiri peneliti; tutup otomatis pada `mulai + durasi` | Sesi kuesioner = **sesi shift**. Sesi 1 dimulai saat segmen video pertama dan berakhir di akhir sesi 1 (menit 60). Sesi 2 dimulai saat "Pergantian selesai" (atau batas waktu) dan berakhir saat auto-stop/stop | Satu dashboard admin; satu tombol Mulai shift (keputusan 19/11) |
| `planned_end_at` = mulai + durasi | Sesi 1: `swap_at`; sesi 2: `auto_stop_at` | Mengikuti lifecycle shift (C7) |
| `session_participants` (tabel sendiri) | Baris `shift_assignments` (+ `questionnaire_participants` untuk anchor/baseline/heartbeat) | Subjek per meja per sesi sudah dicatat lifecycle shift |
| Tablet `TABLET-N`, isi tablet ditaruh/ditukar manual | Tablet **terikat ke meja**. Penghuni dihitung server dari penugasan shift, sehingga tukar subjek otomatis | Tablet tetap di meja (keputusan 19/11) |
| Tautan per orang (`#t=`) dan per tablet (`#s=`) | Hanya per meja (`/p/#s=<token>`), dibuat dari halaman Sistem/API admin | Tidak ada tablet per orang |
| Masa berlaku tautan tablet 168 jam (`STATION_TOKEN_TTL_HOURS`) | `ATC_TABLET_LINK_TTL_HOURS` (bawaan 168) | Sama |
| Layar menunggu: "peserta terdaftar di tablet" = isi tablet | Subjek yang akan duduk di meja itu: subjek sesi 2 saat masa pergantian, atau subjek sesi 1 shift `prepared` paling awal | Isi tablet diganti penugasan shift |
| `audit_events` | `session_events` (dengan `shift_id`, meja, `seq`, `subject_id`) | Satu event log |
| Kunci peneliti `RESEARCHER_API_KEY` | Login admin (C4) | Satu login |
| Baseline susulan untuk sesi lama | Shift yang selesai **sebelum** kuesioner aktif tidak dibuatkan baseline | Mencegah `MISSED` palsu pada data lama |

**Tidak dipindah (di luar K1):**
- dashboard peneliti Node (`web/researcher`) dan ekspor JSON/CSV, yang dikerjakan di K3;
- PVT, yang dikerjakan di K2;
- penautan rekaman `pilot/`, yang tidak diperlukan karena video sudah terhubung lewat shift;
- rate limit per IP: token tablet 24 byte acak (≈ 192 bit) tidak bisa ditebak, dan login admin punya pembatas sendiri.

## 4. Data

Tabel baru (migrasi `0003`, `server/app/models_questionnaire.py`):

| Tabel | Isi |
|---|---|
| `questionnaire_protocols` | Interval per shift (15/2/5/5 menit atau interval uji) |
| `questionnaire_participants` | Per penugasan: sesi dibuka/ditutup, `baseline_submitted_at`, `schedule_anchor_at`, `last_seen_at` |
| `assessments` | Form KSS + SP-7 (`A-XXXXXXXXXX`), status, waktu, skor, kunci idempotensi |
| `reminders` | `LATE_START`/`DEFER` (`R-XXXXXXXXXX`), waktu jatuh tempo, ack tampil |
| `tablet_links` | Hash SHA-256 token tablet per meja, kedaluwarsa, dicabut, terakhir terlihat |

## 5. Uji E2E (21/11) **[Fakta]**

Uji dijalankan di MediaMTX dev + kamera virtual dengan mode uji: sesi 1 menit, periode 20 dtk, pengingat 5 dtk. Tablet disimulasikan lewat HTTP seperti `web/participant/app.js`.
- **Sebelum start:** layar menunggu, dengan peserta terdaftar = subjek sesi 1.
- **Sesi 1:**
  - baseline muncul saat segmen pertama;
  - submit baseline memasang anchor;
  - slot periodik muncul tepat di anchor + 20 dtk;
  - pengingat `LATE_START` muncul dan di-ack;
  - tunda berfungsi.
- **Masa pergantian:** tablet kembali ke layar menunggu, dengan peserta terdaftar = subjek sesi 2. Setelah "Pergantian selesai", meja1 melayani subjek B dengan baseline baru.
- **Selesai:** shift `finalized` dan tablet kembali menunggu. Form yang belum diisi menjadi `MISSED (session_closed)`.
