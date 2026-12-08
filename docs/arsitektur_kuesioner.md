# Kuesioner dan PVT

Aturan jadwal SP-7/KSS di tablet, PVT-B, dan ekspor. Implementasinya ada di:
- `server/app/services/questionnaire.py`
- `server/app/services/pvt.py`
- `server/app/services/reporting.py`

## 1. Tablet

- Satu tablet per meja. Tablet dibuka sekali lewat tautan `/p/#s=<token>` (QR dari halaman Kuisioner dan PVT). Token disimpan di `localStorage`, lalu dihapus dari URL.
- Server menentukan siapa yang dilayani dari penugasan shift aktif di meja itu, jadi saat Ganti sesi tablet otomatis melayani operator yang baru duduk.
- Tablet polling `GET /api/participant/me/status` tiap 5 detik. Polling ini juga menjadi heartbeat online/offline di dashboard.
- Tampilan selalu mengikuti status server, jadi refresh atau reconnect melanjutkan keadaan yang sama.
- Masa berlaku tautan: `ATC_TABLET_LINK_TTL_HOURS` (bawaan 168 jam). Membuat tautan baru mencabut yang lama.
- Instrumen ada di `web/shared/instruments.js` dan tidak bisa diedit dari admin, supaya sebanding antar-shift.
  - SP-7 skala 1–7.
  - KSS skala 1–9, hanya bila `ATC_QUESTIONNAIRE_KSS=true`.
  - Teks Indonesia masih terjemahan kerja dan perlu diverifikasi terhadap terjemahan tervalidasi.
- Getar (tanpa suara) untuk kuesioner berkala: saat jatuh tempo dan tiap pengingat baru. Baseline sesi 2 dst. bergetar hanya pada pengingat (sesi 1 didampingi peneliti, tidak bergetar).
- Chrome baru mengizinkan getar setelah layar diketuk sekali sejak halaman dibuka.
- Tablet harus dibiarkan menyala dengan halaman terbuka, karena tidak ada push notification.

## 2. Jadwal

| Aturan | Nilai |
|---|---|
| Baseline | Dibuat `DUE` saat sesi mulai, untuk tiap operator sesi itu |
| Berkala | Tiap 15 menit dari `max(mulai sesi, submit baseline)`. Tidak ada slot berkala sebelum baseline disimpan |
| Pengingat terlambat | `due + 2, +4, +6 menit …` selama `DUE`. Hanya pengingat terbaru yang dibuat |
| Baseline sesi 2 dst. | Pengingat terlambat dan pengingat tunda seperti berkala, berhenti 15 menit setelah sesi mulai. Baseline tetap bisa diisi. Baseline sesi 1 tanpa pengingat terlambat |
| Tunda | `DUE → DEFERRED` (alasan `tugas_operasional` atau `lainnya`), dengan satu pengingat 5 menit kemudian |
| Lanjut | `DEFERRED → DUE`; pengingat berlanjut pada kelipatan berikutnya |
| Satu form aktif | Slot baru tiba saat slot lama `DUE`/`DEFERRED` → slot lama `MISSED (superseded_by_next_slot)`. Saat `IN_PROGRESS` → slot baru `MISSED (overlap_with_in_progress)` |
| Server mati | Slot yang terlewat → `MISSED (not_offered_backend_offline)`, tanpa menumpuk form |
| Akhir sesi | `DUE`/`DEFERRED` → `MISSED (session_closed)`. `IN_PROGRESS` masih boleh disimpan ≤ 5 menit; lewat dari itu → `INCOMPLETE` |
| Slot pada/setelah akhir sesi | Tidak ditawarkan |
| Simpan | Wajib `Idempotency-Key`; kiriman ulang yang identik mengembalikan hasil yang sama. Waktu = jam server |

Sesi kuesioner sama dengan sesi shift:
- sesi 1 mulai saat segmen video pertama;
- tiap Ganti sesi membuka sesi baru dengan baseline baru;
- sesi terakhir berakhir saat shift dihentikan.

Mode uji (`ATC_TEST_MODE=true`) mengizinkan interval dalam detik per shift. Shift seperti itu diberi label MODE UJI.

## 3. PVT-B

- PVT berjalan terpisah dari tablet:
  - halaman `/pvt/` dan API `/api/pvt/*`;
  - token perangkat sendiri, didapat dari kode akses 6 karakter;
  - tabel sendiri.
- PVT hanya membaca shift dan subjek, dan tidak memengaruhi rekaman.
- **Kode akses:**
  - dibuat di halaman Kuisioner dan PVT;
  - banyak perangkat boleh masuk bersamaan;
  - mengganti kode mencabut semua perangkat;
  - masukan dinormalkan (huruf kecil, spasi, `-`, O→0, I/L→1);
  - 30 kegagalan per menit per IP → 429.
- **Protokol** (Basner, Mollicone & Dinges, 2011):
  - durasi 3 menit;
  - ISI acak 1–4 detik, termasuk 1 detik tampilan RT;
  - false start: < 100 ms atau tekan tanpa stimulus;
  - lapse: ≥ 355 ms;
  - tidak merespons 30 detik dihitung lapse dengan RT 30 detik;
  - simulasi 30 detik dan tidak disimpan.
- **Fase:**
  - PRE hanya selama shift `prepared`. Hasil PRE yang tiba sedikit setelah Start tetap diterima dengan flag `pre_after_shift_start`.
  - POST hanya setelah shift selesai (`finalized` atau `error`).
  - Shift `cancelled` tidak ditampilkan.
- **Satu hasil per fase:**
  - maksimal satu `COMPLETED` per shift + subjek + fase; `ABORTED` boleh lebih dari satu;
  - idempoten per `pvt_run_id`: kiriman identik → `duplicate`, isi berbeda → 409.
- **Hitung ulang di server:** klasifikasi trial dan ringkasan dihitung ulang di server:
  - median/mean RT;
  - mean 1/RT;
  - slowest 10% 1/RT;
  - fastest 10% RT;
  - lapses, false starts, timeouts;
  - performance score.

  Bila hasil klien berbeda, diberi flag `outcome_recomputed`.
- Mode uji: `ATC_PVT_TEST_DURATION_S` (5–600 detik). Protokolnya diberi label `-TEST`.
- Hasil berstatus `UNVALIDATED`. Versi browser belum divalidasi setara dengan PVT-192; latensi layar sentuh tidak diukur.

## 4. Data

| Tabel | Isi |
|---|---|
| `questionnaire_protocols` | Interval per shift |
| `questionnaire_participants` | Per penugasan: sesi buka/tutup, baseline, anchor jadwal, terakhir terlihat |
| `assessments` | Form (`A-…`): status, waktu, skor, kunci idempotensi |
| `reminders` | `LATE_START`/`DEFER` (`R-…`) |
| `tablet_links` | Hash token tablet per meja, kedaluwarsa, dicabut, terakhir terlihat |
| `pvt_access_codes` | Kode akses PVT |
| `pvt_device_tokens` | Hash token perangkat PVT |
| `pvt_results` | Satu percobaan PRE/POST (`PV-…`): metrik, flag, payload utuh + hash |
| `pvt_trials` | Per stimulus: onset, respons, RT, klasifikasi server |

Event kuesioner dan PVT ditulis ke `session_events` bersama event rekaman.

## 5. Ekspor

**Ekspor Excel** di detail shift (`GET /api/admin/shifts/{id}/export.xlsx`) menghasilkan satu file `<folder rekaman>.xlsx`, satu sheet per tabel:

| Sheet | Satu baris per | Kolom |
|---|---|---|
| Video | file video | Sesi, Meja, Kamera, ID Subjek, Nama, Mulai, Selesai, Durasi (s), File |
| Sesi | operator per sesi | Sesi, Meja, ID Subjek, Nama, Mulai, Selesai, Durasi (s) |
| Kuesioner | form | Sesi, Meja, ID Subjek, Nama, Jenis, Jadwal, Tersimpan, SP-7, (KSS), Status |
| PVT | percobaan | ID Subjek, Nama, Fase, Mulai, Selesai, Median RT (ms), Lapse, False Start, Skor (%), Status |
| PVT_Stimulus | stimulus tes yang diterima | ID Subjek, Fase, No, Onset (ms), RT (ms), Hasil |

- Waktu dalam zona `ATC_DISPLAY_TZ` (WIB) dengan milidetik.
- Tabel digabung lewat ID Subjek dan waktu, atau Sesi + Meja.
- Kolom File adalah tautan relatif. Simpan file .xlsx di folder rekaman shift agar tautannya membuka video.
- Kolom KSS hanya ada bila KSS aktif atau shift itu punya nilai KSS.
- Mulai/Selesai PVT memakai jam perangkat PVT.

Bila shift punya label mata, ekspor menambah sheet `Label_Mata` dan `Kalibrasi_Mata` ([`pelabelan_mata.md`](pelabelan_mata.md)).

Data yang tidak masuk ekspor (pengingat, event log, info perangkat) tetap di database. Penugasan, segmen, dan semua event shift juga ada di `manifest.json`.
