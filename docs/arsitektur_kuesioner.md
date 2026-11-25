# Arsitektur Kuesioner KSS / SP-7 (K1), PVT (K2), dan dashboard (K3)

Dokumen ini melengkapi [`arsitektur_video_collection.md`](arsitektur_video_collection.md) §18. Isinya aturan kuesioner yang dipindah dari branch `test-questionnaire` (Node.js) ke FastAPI, dan **daftar penyesuaian sisi admin**.

Label: **[Fakta]** dari kode/uji, **[Keputusan]** pemilik proyek, **[Usulan]** belum disetujui.

## 1. Prinsip **[Keputusan 19/11]**

- **Sisi tablet tidak diubah.** Tampilan dan perilaku halaman tablet sama dengan branch kuesioner, yaitu jadwal KSS/SP-7, reminder, tunda, dan grace.
  - `web/participant/` dan `web/shared/` disalin **identik byte-per-byte** dari `origin/test-questionnaire` (hash SHA-256 dicek, 21/11).
  - **Pengecualian [Keputusan 23/11]:** `web/participant/app.js` ditambah **getar** (tanpa suara) untuk kuesioner berkala: saat jatuh tempo dan tiap pengingat baru (terlambat-mulai tiap 2 menit, penundaan sekali). Baseline tidak bergetar. Tablet dibiarkan menyala selama shift; tidak ada push notification, tidak perlu HTTPS. Selain itu, tampilan dan perilaku tablet tetap sama.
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
| Sesi kuesioner dimulai/diakhiri peneliti; tutup otomatis pada `mulai + durasi` | Sesi kuesioner = **sesi shift**. Sesi 1 dimulai saat segmen video pertama. Tiap **Ganti sesi** menutup sesi berjalan dan memulai sesi berikutnya pada waktu yang sama (rev. 24/11; jumlah sesi tidak dibatasi). Sesi terakhir berakhir saat Stop/auto-stop (batas shift 8 jam). Setiap sesi mendapat **baseline baru**, lalu jadwal 15 menit dari baseline itu | Satu dashboard admin; satu tombol Mulai shift (keputusan 19/11); Ganti sesi manual (keputusan 24/11) |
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
- dashboard peneliti Node (`web/researcher`) dan ekspor JSON/CSV, yang dikerjakan di K3 (§7);
- PVT, yang dikerjakan di K2 (§6);
- penautan rekaman `pilot/`, yang tidak diperlukan karena video sudah terhubung lewat shift;
- rate limit per IP untuk tablet: token tablet 24 byte acak (≈ 192 bit) tidak bisa ditebak, dan login admin punya pembatas sendiri. (Kode PVT 6 karakter **bisa** ditebak, jadi PVT tetap memakai pembatas; lihat §6.)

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
- **Masa pergantian (model 19/11):** tablet kembali ke layar menunggu, dengan peserta terdaftar = subjek sesi 2. Setelah "Pergantian selesai", meja1 melayani subjek B dengan baseline baru.
- **Ganti sesi (rev. 24/11, diuji dengan pytest dan Chrome headless):** tanpa layar menunggu; tablet meja1 langsung melayani subjek B dengan baseline baru pada polling berikutnya. Form `IN_PROGRESS` operator sebelumnya tidak bisa dilanjutkan di tablet itu dan menjadi `INCOMPLETE` setelah grace 5 menit.
- **Selesai:** shift `finalized` dan tablet kembali menunggu. Form yang belum diisi menjadi `MISSED (session_closed)`.

## 6. PVT-B (K2)

### 6.1 Prinsip **[Keputusan 19/11 dan 21/11]**

- PVT **tidak ikut start shift** dan tidak memengaruhi rekaman. PVT dikerjakan sebelum shift dimulai (PRE) dan sesudah shift selesai (POST).
- **Sistem terpisah, satu server dan satu DB** (keputusan 21/11, mengikuti DEC-27 branch kuesioner):
  - halaman sendiri `/pvt/`;
  - API sendiri `/api/pvt/*`;
  - token perangkat sendiri, yang didapat dari kode akses 6 karakter;
  - tabel sendiri.
  - PVT hanya **membaca** shift dan subjek. Token tablet dan login admin tidak berlaku di `/api/pvt/*`, dan sebaliknya.
- `web/pvt/` disalin **identik byte-per-byte** dari `origin/test-questionnaire` (dicek dengan `cmp`, 21/11).

### 6.2 Aturan yang dipindah apa adanya **[Fakta]**

Sumber: `src/services/pvtWeb.js`, rute `/api/pvt*` di `src/app.js`, dan `migrations/006..008` branch kuesioner. Implementasi: `server/app/services/pvt.py` dan `server/app/routers/pvt.py`.

| Aturan | Nilai |
|---|---|
| Protokol PVT-B (DEC-29) | Basner, Mollicone & Dinges (2011). 3 menit; ISI acak 1–4 dtk termasuk 1 dtk tampilan RT; false start < 100 ms atau tekan tanpa stimulus; lapse ≥ 355 ms; tidak merespons 30 dtk = lapse dengan RT 30 dtk. Simulasi 30 dtk dan tidak disimpan |
| Mode uji | Durasi lain (`ATC_PVT_TEST_DURATION_S`, 5..600) **hanya** berlaku bila `ATC_TEST_MODE=true`. Protokol lalu diberi label `pvt-b-web-TEST` |
| Hitung ulang di server | Klasifikasi trial dan ringkasan dihitung server: median/mean RT, mean 1/RT, slowest 10% 1/RT, fastest 10% RT, lapses, false starts, timeouts, performance score. Pembulatan memakai aturan `Math.round` JavaScript. Bila klasifikasi klien berbeda, hasil diberi flag `outcome_recomputed` |
| PRE / POST (DEC-30) | PRE hanya selama shift belum dimulai. Tes PRE yang tersimpan ≤ (durasi + 30 + 120 dtk) setelah shift dimulai tetap diterima dengan flag `pre_after_shift_start`. POST hanya setelah shift diakhiri. Durasi di luar toleransi diberi flag `duration_mismatch` |
| Satu hasil per fase | Maksimal satu `COMPLETED` per shift + subjek + fase. Percobaan `ABORTED` boleh lebih dari satu. Idempoten per `pvt_run_id`: kiriman ulang identik → `duplicate`; isi berbeda → 409 |
| Kode akses (DEC-28) | 6 karakter tanpa I/L/O/U. Masukan dinormalkan (huruf kecil, spasi, `-`, O→0, I/L→1). Banyak perangkat boleh masuk bersamaan, masing-masing mendapat token sendiri (hanya hash yang disimpan). Ganti kode = semua perangkat dicabut. Masa berlaku kode = `ATC_TABLET_LINK_TTL_HOURS` (bawaan 168 jam, sama dengan `STATION_TOKEN_TTL_HOURS`) |
| Pembatas tebakan | 30 kegagalan per menit per IP (kode salah atau token perangkat tidak berlaku). Setelah itu semua permintaan PVT dari IP itu mendapat 429 |
| API | Path, bentuk respons, dan format error `{error: {code, message, detail}}` sama. Batas body hasil 5 MB. Header keamanan sama dengan halaman tablet untuk `/pvt/` dan `/api/pvt/` |
| Hasil | `validation_status = UNVALIDATED`; tidak mendiagnosis dan tidak menentukan kelayakan bertugas |

Skenario uji `tests/pvt-web.test.js` branch kuesioner dipindah ke `server/tests/test_pvt.py` (bagian A), dan angka ringkasannya sama (median 450, mean 1/RT 2.258, performance score 33.3, dst.).

### 6.3 Penyesuaian sisi admin

| Di branch kuesioner | Di sistem ini | Alasan |
|---|---|---|
| Status shift `PLANNED` / `ACTIVE` / `CLOSED` | `prepared` → PLANNED. `recording`/`stopping` → ACTIVE. `finalized`/`error` → CLOSED. **`cancelled` tidak ditampilkan** (404 bila dibuka langsung) | Keputusan 21/11. `error` = shift sudah berjalan tetapi finalisasi rekaman bermasalah, jadi operator sudah bertugas dan POST tetap boleh |
| ATC terdaftar saat shift belum dimulai = isi tablet saat ini | Subjek pada **penugasan shift itu** (`tablet_code` = meja sesi 1) | Tablet terikat meja, dan beberapa shift `prepared` boleh ada sekaligus |
| ATC terdaftar saat shift berjalan/selesai = peserta sesi | Subjek pada penugasan shift itu | Sama isinya |
| Urutan daftar shift: berjalan, lalu belum dimulai menurut jadwal | Berjalan, lalu belum dimulai menurut waktu dibuat, lalu selesai (terbaru, maks. 20) | Shift video tidak punya jadwal (`scheduled_start_at_utc` selalu `null`) |
| `started_at_utc` / `ended_at_utc` | `start_requested_at` / `finalized_at` (atau `stop_requested_at` bila error) | Status meninggalkan `prepared` saat Start ditekan |
| Kunci peneliti untuk kode PVT | Login admin: `GET /api/admin/pvt-access`, `POST /api/admin/pvt-access/code`. Tampilan: halaman Tablet & PVT (K3, §7) | Satu login |
| `device_tokens` (kind `PVT`), `audit_events` | `pvt_device_tokens`; audit ke `session_events` (`pvt_access_code_rotated` sumber `admin`, `pvt_device_opened` dan `pvt_result_recorded` sumber `external`) | Satu event log |
| `pvt_results.session_id` / `session_participant_id` | Tidak ada; hasil selalu terikat ke `shift_id` + `subject_id` | Model sesi peserta lama tidak ada |

**Tidak dipindah:** impor file `pvt-result.v1` (DEC-21, CLI `pvt:import` dan unggah dashboard), keputusan 21/11. PVT dikerjakan lewat halaman `/pvt/` sejak DEC-27. Kolom `received_via` dan `source_file` tetap ada bila kelak diperlukan.

### 6.4 Data

Tabel baru (migrasi `0004`, `server/app/models_pvt.py`):

| Tabel | Isi |
|---|---|
| `pvt_access_codes` | Kode 6 karakter (`PC-XXXXXXXX`), dibuat, kedaluwarsa, dicabut |
| `pvt_device_tokens` | Hash SHA-256 token perangkat, kode asalnya, kedaluwarsa, dicabut, terakhir terlihat |
| `pvt_results` | Satu percobaan PRE/POST (`PV-XXXXXXXXXX`): shift, subjek, status, jam perangkat, protokol, metrik PVT-B, flags, payload utuh + hash, waktu terima server |
| `pvt_trials` | Per stimulus: onset, respons, RT (ms), klasifikasi server |

### 6.5 Uji di browser (21/11) **[Fakta]**

Uji dijalankan di Chrome desktop dengan server FastAPI dan DB terpisah, mode uji (tes 15 dtk). Respons diberikan oleh penekan otomatis, sama seperti `scripts/ui-test.js` branch kuesioner. MediaMTX tidak dijalankan, jadi perpindahan status shift (`prepared → recording → finalized`) **diubah langsung di DB uji**, bukan lewat Start/Stop.
- **Kode akses:** kode yang diketik huruf kecil dengan `-` diterima. Setelah kode diganti, perangkat diminta kode baru dengan pesan yang benar. Kode lama ditolak.
- **Daftar:**
  - shift `cancelled` tidak tampil;
  - urutannya: shift belum dimulai, lalu shift selesai;
  - nama ATC = catatan subjek.
- **PRE:** aktif saat shift `prepared` dan tersimpan (6 trial, `pvt-b-web-TEST`). Setelah itu tanda "Sebelum ✓" muncul, dan tombol PRE terkunci dengan alasan.
- **Shift berjalan:** PRE dan POST terkunci.
- **Shift `finalized`:** POST aktif dan tersimpan. Klasifikasi server sama dengan browser (flag kosong): LAPSE 486 ms, VALID 215–261 ms.
- **Simulasi:** ringkasan tampil, dan tidak ada hasil yang dikirim ke server.
- Tidak ada error di console browser maupun di log server.

Belum diuji di tablet fisik. Latensi layar sentuh tetap menjadi keterbatasan yang sudah dicatat branch kuesioner.

## 7. Dashboard admin: tablet, kuesioner, PVT, ekspor (K3)

Fitur dashboard peneliti Node (`web/researcher`) dilebur ke dashboard React admin. Ini **sisi admin**, jadi tampilannya mengikuti dashboard video. Isi dan aturannya mengikuti branch kuesioner (`src/services/reporting.js`, `pvtStatusFor`). Implementasi: `server/app/services/reporting.py`, `server/app/routers/reporting.py`.

### 7.1 Letak di dashboard **[Fakta]** (sesuai arsitektur §16)

| Layar | Isi |
|---|---|
| **Tablet & PVT** (menu baru) | Tautan tablet per meja (dipindah dari Sistem): status tautan, online/offline, penghuni. Setelah "Buat tautan", tampil **QR code** untuk dipindai kamera tablet, dengan tautan teks di bawahnya bila QR gagal dipindai (keputusan 21/11). QR dibuat di browser admin (pustaka `qrcode`), sehingga token tidak dikirim ke layanan luar. Kartu **Akses PVT**: alamat `/pvt/`, kode besar, jumlah perangkat masuk/online, tombol Buat/Ganti kode (dengan konfirmasi) |
| **Monitor** → kartu meja | **Tablet**: online / offline sejak … / belum ada tautan (tautan ke halaman Tablet & PVT). **KSS/SP-7** penghuni: form aktif dan statusnya (terlambat berapa lama, jumlah pengingat, alasan tunda) atau jadwal berikutnya dengan hitung mundur; baseline dan rekap status. Saat masa pergantian: "Menunggu sesi 2" |
| **Detail shift** | **Kuesioner KSS/SP-7**: satu baris per peserta sesi (sesi 1..N × 2 meja): jadwal, form & rekap, tablet, riwayat 6 form terakhir (skor KSS/SP-7). **PVT**: per subjek, sebelum/sesudah shift (diterima/dibatalkan/belum ada, jumlah percobaan, median RT, lapse, skor, flag). **Ekspor**: JSON lengkap + CSV per tabel. Timeline event kini berlabel Indonesia untuk event kuesioner & PVT |

Status ditampilkan dengan label Indonesia (mis. `DUE` → "menunggu diisi"). Kode aslinya tetap dipakai di ekspor.

### 7.2 Penyesuaian sisi admin

| Di branch kuesioner | Di sistem ini | Alasan |
|---|---|---|
| Monitoring & ekspor per **sesi** | Per **shift** (dua sesi, dua meja dalam satu tampilan/berkas) | Unit kerja peneliti = shift (keputusan 19/11) |
| `GET /api/sessions/:id/status`, `/export?format=…&table=…` | `GET /api/admin/shifts/{id}/questionnaire`, `/export.json`, `/export/{table}.csv` (login admin) | Satu login, rute admin |
| Panel per tablet `TABLET-N` | Baris per penugasan (sesi × meja); ringkasan per meja di kartu Monitor (`GET /api/admin/tablets` kini menyertakan `questionnaire` penghuni) | Tablet terikat meja |
| Tabel ekspor `recordings`, `pvt_rejections` | Tidak ada | Video terhubung lewat manifest shift; impor file PVT tidak dipindah |
| `session_id` / `session_participant_id` / `slot_code` | `<shift_id>-S<seq>` / `SP-<id penugasan>` / nama meja — sama dengan yang dilihat tablet | Tidak ada tabel sesi terpisah |
| Hapus subjek/sesi/shift, tukar/kosongkan tablet | Tidak ada | Penugasan diatur dari shift; penghapusan data tidak termasuk K3 |

### 7.3 Ekspor **[Fakta]**

- JSON `atc-shift-questionnaire-export.v1`: `notes`, `shift` (+ protokol interval), `participants`, `assessments`, `reminders`, `pvt_results` (`flags` sebagai list), `pvt_trials`, `events` (`payload` sebagai objek).
- CSV per tabel: nama kolom sama dengan JSON. Ada BOM UTF-8 untuk Excel, baris `\r\n`, perlindungan formula injection (`=`, `+`, `@`, `-` diawali `'` kecuali angka), sama dengan `reporting.js`. Kolom `fill_duration_ms` dan `start_delay_ms` dihitung server.
- Nama berkas: `<shift_id>_kuesioner.json` dan `<shift_id>_<tabel>.csv`.
- **Ringkasan mudah dibaca (22/11)**: `GET /api/admin/shifts/{id}/summary/{tabel}.csv`. Waktu dalam **WIB**, kolom berbahasa Indonesia, dengan nama subjek (catatan) di samping ID. Pemisah kolom **titik koma** (23/11), agar rapi di Excel berlokal Indonesia; di Python: `pd.read_csv(path, sep=";")`. Ekspor mentah `/export/{tabel}.csv` tetap koma (sama dengan branch kuesioner).
  - `ringkasan_sesi`: sesi × meja, mulai/selesai/durasi, ditambah baris *Pergantian operator*;
  - `ringkasan_kss_sp7`: satu baris per form;
  - `ringkasan_pvt`: satu baris per percobaan;
  - `ringkasan_segmen`: per file video, beserta sesi dan subjek di meja itu. Karena file 15 menit tidak dipotong saat **Ganti sesi**, awal sesi baru bisa berada di file terakhir sesi sebelumnya. File seperti itu ditandai (25/11): kolom `Ganti sesi di detik` (detik sejak awal file; dipisah koma bila lebih dari satu) dan `Keterangan ganti sesi` (mis. `Sesi 2 mulai di 12:20 file (… WIB)`).
  - Ekspor lengkap di atas tetap untuk analisis/model.

### 7.4 Uji (21/11) **[Fakta]**

- `server/tests/test_reporting.py`: status sebelum/selama sesi, PVT (diterima/dibatalkan), isi ekspor JSON/CSV, aturan sel CSV, endpoint HTTP (login wajib, 404), dan ringkasan di `/api/admin/tablets`. Pembacaan status tidak menulis ke DB.
- Uji HTTP lewat proxy Vite dengan server dan DB terpisah. Start shift disimulasikan di DB karena MediaMTX tidak dijalankan. Hasilnya:
  - tablet meja1 mengisi baseline, lalu kartu meja membaca "tersimpan, terjadwal" dengan jadwal +15 menit;
  - meja2 tanpa tautan tetap "menunggu diisi";
  - detail shift menampilkan 4 baris dan PVT sebelum shift "diterima";
  - JSON dan CSV terunduh.
- `npm run build` (tsc + vite) lulus.
- Tampilan dicek langsung oleh pemilik proyek di browser (21/11) dan dinyatakan lulus.
