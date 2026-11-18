# migrations/ — Skema database

Berisi skema SQLite sebagai file SQL berurutan. Dijalankan otomatis oleh `src/db.js` (`openDatabase`) setiap kali database dibuka: file `NNN_nama.sql` yang belum tercatat di tabel `schema_migrations` dijalankan **sekali**, berurutan menurut nama, di dalam satu transaksi.

## File

| File | Isi |
|---|---|
| `001_init.sql` | Skema awal: semua tabel dan indeks (lihat di bawah) |
| `002_defer_reminder.sql` | DEC-22: kolom `sessions.defer_reminder_ms` (default 300000 = 5 menit); tabel `reminders` dibuat ulang dengan kolom `kind` (`LATE_START` atau `DEFER`) dan unique `(assessment_id, kind, reminder_no)`. Data lama disalin sebagai `LATE_START` |
| `003_session_duration_shift_autolink.sql` | DEC-23: `sessions.duration_ms` (default 60 menit), `planned_end_at_utc`, `end_reason` (`researcher`/`duration_elapsed`), `shift_code`, `shift_seq`; `recording_links.link_method` (`cli`/`api`/`dashboard`/`auto`). Sesi lama tanpa `planned_end_at_utc` tidak ditutup otomatis |
| `004_stations.sql` | DEC-25: tabel `station_tokens` (hash token tablet per `slot_code`, masa berlaku, pencabutan, heartbeat `last_seen_at_utc`) |
| `005_tablets.sql` | DEC-26: tabel `tablets` (kode, `subject_id` yang ditaruh, unik per subjek), `sessions.shift_sessions`; **memigrasi** `ATC-01`/`ATC-02` → `TABLET-1`/`TABLET-2` di `session_participants` dan `station_tokens`, dan mendaftarkan tablet yang sudah punya tautan |
| `006_shifts_pvt.sql` | DEC-27: tabel `shifts` dan `sessions.shift_id`; `pvt_results`/`pvt_trials` **dibuat ulang** (data lama dipertahankan) agar hasil PVT bisa terikat ke `shift_id` + `subject_id` tanpa sesi; indeks unik COMPLETED per shift+subjek+fase; tabel `device_tokens` (tautan perangkat PVT) |
| `007_pvt_access_code.sql` | DEC-28: tabel `pvt_access_codes` dan `device_tokens.access_code_id`; tautan perangkat PVT model lama dicabut |
| `008_pvtb_metrics.sql` | DEC-29: kolom metrik PVT-B di `pvt_results`: `mean_inv_rt`, `slowest10_inv_rt`, `fastest10_rt_ms`, `timeouts`, `performance_score` (NULL untuk hasil lama/impor file) |

## Tabel pada `001_init.sql`

| Tabel | Fungsi | Dipakai oleh |
|---|---|---|
| `subjects` | Subjek anonim permanen lintas sesi (`subject_id`, catatan pendek tanpa nama) | `services/sessions.js` |
| `sessions` | Sesi penelitian: status `DRAFT/ACTIVE/CLOSED`, interval (`period_ms`, `reminder_interval_ms`, `close_grace_ms`, `defer_reminder_ms`), `test_mode` | `sessions.js`, `scheduler.js` |
| `session_participants` | Keikutsertaan subjek dalam sesi (`session_participant_id`, `slot_code` = kode tablet, mis. `TABLET-1`, `schedule_anchor_at_utc`, `last_seen_at_utc`) | hampir semua service |
| `tablets` | Tablet yang dikelola peneliti (`TABLET-N`) dan satu peserta (`subject_id`) di tiap tablet; kosong = belum ada peserta (DEC-26) | `services/tablets.js`, `sessions.js` |
| `station_tokens` | **Hash** token tablet (`slot_code` = kode tablet); berlaku lintas sesi (DEC-25) | `services/tablets.js` |
| `participant_tokens` | **Hash** token peserta, masa berlaku, pencabutan (token asli tidak disimpan) | `sessions.js` (`resolveToken`) |
| `assessments` | Satu KSS+SP-7 (`BASELINE`/`PERIODIC`): status, timestamp mulai/submit/tunda, skor, idempotency key | `assessments.js`, `scheduler.js` |
| `reminders` | Pengingat yang diterbitkan scheduler, plus `displayed_ack_at_utc` | `scheduler.js`, `assessments.js` |
| `recording_links` | Tautan run rekaman pilot ke sesi, beserta offset dan catatan jam | `recordings.js` |
| `shifts` | Shift: label, jadwal mulai (penanda), durasi tiap sesi, status `PLANNED/ACTIVE/CLOSED`; dua sesi per shift lewat `sessions.shift_id` (DEC-27) | `services/shifts.js`, `sessions.js` |
| `pvt_results` / `pvt_trials` | Hasil PVT (payload utuh) dan per-trial: dari halaman `/pvt/` (`shift_id` + `subject_id`, `received_via=pvt_web`) atau impor file (`session_id`) | `pvtWeb.js`, `pvt.js` |
| `device_tokens` | **Hash** token tiap perangkat PVT yang masuk dengan kode (`access_code_id`), masa berlaku, pencabutan, heartbeat | `services/pvtWeb.js` |
| `pvt_access_codes` | Kode akses PVT 6 karakter (disimpan apa adanya agar bisa ditampilkan di dashboard), masa berlaku, pencabutan (DEC-28) | `services/pvtWeb.js` |
| `integration_rejections` | Impor PVT yang ditolak, beserta alasan | `pvt.js` |
| `audit_events` | Log audit semua transisi (aktor, tipe, detail JSON) | `audit.js` |
| `schema_migrations` | Dibuat oleh `db.js`, mencatat migrasi yang sudah jalan | `db.js` |

## Constraint penting

- `assessments_one_active_per_participant`: indeks unik parsial, **maksimal satu** assessment berstatus `DUE`/`DEFERRED`/`IN_PROGRESS` per peserta. Ini yang menjamin tidak ada dua form bersamaan.
- `pvt_results_one_completed_per_phase`: maksimal satu hasil PVT `COMPLETED` per peserta per fase (`PRE`/`POST`).
- `CHECK` skor KSS 1–9 dan SP-7 1–7, serta daftar status yang valid.
- `UNIQUE (session_participant_id, kind, slot_index)` pada `assessments`.

## Aturan menambah migrasi

1. Buat file baru `003_nama.sql` dan jangan mengubah file yang sudah pernah dijalankan; database yang sudah ada tidak menjalankan ulang file lama.
2. SQLite tidak bisa mengubah constraint `UNIQUE` lewat `ALTER`; buat tabel baru, salin data, `DROP`, lalu `RENAME` (contoh: `002`).
3. Ubah kode di `src/services/` dan tes di `tests/` bersamaan, lalu jalankan `npm test`.
4. Database di `data/` tidak masuk Git; jangan menyimpan data penelitian di migrasi.
