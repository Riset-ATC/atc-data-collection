# src/services/ — Logika bisnis

Setiap file adalah modul fungsi biasa yang menerima `ctx = { db, clock, config }` sebagai argumen pertama. Modul ini **tidak tahu HTTP**: `../app.js` hanya memanggilnya dan menerjemahkan hasil/`AppError` menjadi respons. Karena itu seluruhnya bisa diuji langsung dengan fake clock (`../../tests/`).

Perubahan data selalu di dalam `transaction()` (`../db.js`) dan menulis jejak audit lewat `audit.js`.

## File

| File | Fungsi utama | Catatan |
|---|---|---|
| `sessions.js` | `createSubject`, `listSubjects`, `createSession`, `listSessions`, `addParticipant`, `reissueToken`, `resolveToken`, `startSession`, `endSession`, `closeSession`, `getParticipant` | Interval khusus hanya diterima bila MODE UJI (selain itu 403). `addParticipant` membuat token (hanya hash disimpan). `startSession` membuat baseline `DUE` untuk semua peserta. `addParticipant` menerima `issue_token` (default true; false = tanpa tautan pribadi, dipakai bila slot sudah punya tablet). `startSession` **membaca tablet** bila sesi belum punya peserta (DEC-26): ditolak `no_tablets`/`tablets_not_ready` bila tidak ada tablet atau ada yang kosong; menolak `station_busy` bila tablet masih dipakai sesi `ACTIVE` lain. `closeSession` pada sesi terakhir shift (`shift_seq >= shift_sessions`) mengosongkan tablet milik pesertanya. `createSession` menerima `duration_minutes` dan `shift_code`/`shift_seq` (DEC-23); `startSession` mengisi `planned_end_at_utc`. `endSession` (peneliti) dan scheduler (durasi habis) sama-sama memakai `closeSession`: `DUE`/`DEFERRED` menjadi `MISSED (session_closed)`, `IN_PROGRESS` dibiarkan untuk grace, lalu mencoba tautan rekaman otomatis |
| `scheduler.js` | `tick(ctx)`, `nextDueAt`, `markIncomplete` | Dipanggil berkala oleh `server.js` dan langsung oleh tes. **Idempoten** dan dihitung dari timestamp absolut di DB, jadi pulih setelah restart. Membuat slot periodik (`anchor + k × periode`), menandai `MISSED` (`superseded_by_next_slot`, `overlap_with_in_progress`, `not_offered_backend_offline`), menerbitkan reminder terlambat-mulai (`due + n × 2 menit`, hanya yang terbaru) dan **satu pengingat penundaan** (DEC-22), serta `INCOMPLETE` setelah grace habis. **Menutup sesi otomatis** pada `planned_end_at_utc` sebelum membuat slot apa pun, dan tiap 30 detik mencoba tautan rekaman untuk sesi yang ditutup ≤ 6 jam terakhir |
| `assessments.js` | `participantStatus`, `startAssessment`, `submitAssessment`, `deferAssessment`, `resumeAssessment`, `ackReminder` | Sisi peserta. `participantStatus` juga **heartbeat** (`last_seen_at_utc`). Submit wajib `Idempotency-Key`, memvalidasi skor, menangani grace akhir sesi (`submitted_after_session_end`), dan submit baseline menetapkan `schedule_anchor_at`. `reason` penundaan hanya `tugas_operasional` atau `lainnya` |
| `pvt.js` (impor file) | `validatePvtPayload`, `importPvtResult`, `importPvtItems`, `parsePvtFile`, `pvtStatusFor` | **Hanya menerima** hasil PVT (`pvt-result.v1`); tidak menjalankan atau menghitung ulang tes. Idempoten per `pvt_run_id`. Penolakan: `invalid_schema`, `pvt_run_id_conflict`, `unknown_session`, `subject_not_in_session`, `completed_exists`. Flag waktu (tidak menolak): `pre_after_session_start`, `post_before_session_end`, `duration_mismatch` |
| `recordings.js` | `readRunDir`, `linkRecording`, `listRuns`, `recordingCandidates`, `linkRunById`, `autoLinkForSession`, `autoLinkRecentSessions` | **Hanya membaca** `meta.json` dan `events.jsonl` run pilot (tidak menulis ke `pilot/`). Memindai `PILOT_RESULTS_DIR`, menghitung irisan waktu run ↔ sesi, dan menautkan otomatis run yang selesai dan > 50% durasinya di dalam sesi (DEC-23). Mencatat offset waktu, `clock_note` (`local_results_dir`, `same_host_system_clock`, `clock_relation_unknown`, `reported_via_api`), dan `link_method` |
| `reporting.js` | `sessionStatus`, `exportSessionJson`, `exportSessionCsv`, `CSV_TABLES` | Data dashboard dan ekspor. Tabel CSV: `participants`, `assessments`, `reminders`, `pvt_results`, `pvt_trials`, `pvt_rejections`, `recordings`, `events`. Ada perlindungan CSV *formula injection* |
| `tablets.js` | `addTablet`, `deleteTablet`, `assignSubject`, `removeSubject`, `swapSubjects`, `clearTablets`, `reissueTabletLink`, `resolveTabletToken`, `occupantOf`, `idleStatus`, `listTablets` | DEC-26. Tablet dikelola peneliti (jumlah bebas, `TABLET-N`, nomor tidak dipakai ulang bila ada di riwayat). `assignSubject` menaruh satu peserta dan **membuat tautan tablet otomatis** bila belum ada. Tablet milik sesi `ACTIVE` tidak boleh diubah/ditukar/dikosongkan/dihapus. `occupantOf` mencari peserta sesi `ACTIVE` (atau yang masih grace dengan form `IN_PROGRESS`) pada setiap request tablet; tanpa penghuni → `idleStatus`. `clearTablets` dipakai peneliti dan penutupan sesi terakhir shift |
| `shifts.js` | `createShift`, `startShift`, `startNextSession`, `endShift`, `listShifts`, `describeShift` | DEC-27. Shift = dua sesi (dibuat sekaligus). `startShift` memulai sesi 1 dari tablet (seluruhnya dibatalkan bila gagal) dan menolak bila ada shift lain yang berjalan; `startNextSession` memulai sesi 2 secara manual; `endShift` menutup sesi berjalan dan mengosongkan tablet. Shift juga ditutup otomatis oleh `sessions.closeSession` saat sesi terakhirnya ditutup |
| `pvtWeb.js` | `protocol`, `rotateAccessCode`, `accessStatus`, `openDeviceSession`, `resolveDeviceToken`, `listShifts`, `shiftSubjects`, `subjectOverview`, `recordResult`, `classify`, `summarize` | DEC-27. Sistem PVT: protokol **PVT-B** (DEC-29: 3 menit, ISI 1–4 dtk termasuk umpan balik, lapse ≥ 355 ms, timeout 30 dtk = lapse; ringkasan mean 1/RT, slowest/fastest 10%, performance score), **kode akses PVT** → token per perangkat (DEC-28; ganti kode mencabut semua perangkat), daftar peserta (nama = catatan), daftar shift dan ATC terdaftar, **PRE hanya sebelum shift dimulai / POST hanya setelah diakhiri** (DEC-30), validasi, **klasifikasi ulang** trial dan ringkasan di server, idempotensi per `pvt_run_id`, satu COMPLETED per shift+subjek+fase, flag waktu |
| `deletion.js` | `deleteSession`, `deleteSubject`, `deleteShift` | Hapus **permanen** (DEC-24). Sesi `ACTIVE` ditolak (409); subjek yang masih di sesi ditolak (409 `subject_in_use`); `confirm` harus sama dengan ID (400). Menghapus sesi menghapus semua baris anak termasuk `audit_events` sesi itu (berisi skor), lalu menulis satu catatan `session_deleted` tanpa skor. Hanya baris DB, tidak menyentuh file rekaman |
| `audit.js` | `audit`, `listEvents` | Menulis dan membaca `audit_events` (aktor, tipe, entitas, detail JSON) |

## Alur data

```text
HTTP (app.js) ─┬─ sessions.js ──┐
               ├─ assessments.js ┤
               ├─ pvt.js ────────┼─→ db.js (SQLite) ←─ migrations/*.sql
               ├─ recordings.js ─┤
               └─ reporting.js ──┘          ↑
server.js ──→ scheduler.tick() ─────────────┘   (semua memanggil audit.js)
scripts/import-pvt.js ──→ pvt.js ; scripts/link-recording.js ──→ recordings.js
```

## Mesin status assessment

```text
DUE ──start──→ IN_PROGRESS ──submit──→ SUBMITTED
 │ ↑ defer/resume            └─ (sesi ditutup, lewat grace) → INCOMPLETE
 ↓ │
DEFERRED ──start──→ IN_PROGRESS
 │
 └─ slot berikutnya tiba / sesi ditutup (peneliti atau durasi habis) → MISSED
```

`DEFERRED` hanya dipilih peserta (tidak pernah otomatis). Aturan lengkap: `../../CLAUDE.md` §4 dan `../../.agents/decisions.md`.

## Aturan saat mengubah

- Jangan mengubah interval protokol (15/2/5 menit) tanpa keputusan baru di `decisions.md`.
- Ubah `pvt.js` bersama `../../docs/questionnaire/schemas/pvt-result.v1.schema.json` dan dokumen kontraknya.
- Perubahan skema DB = migrasi baru di `../../migrations/` (jangan edit yang lama).
- Tambahkan tes di `../../tests/` untuk setiap aturan baru.
