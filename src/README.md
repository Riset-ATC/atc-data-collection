# src/ — Backend

Server HTTP, router, konfigurasi, akses database, dan utilitas. Logika bisnis ada di subfolder `services/` (lihat `services/README.md`). Tidak ada dependency npm: hanya `node:http`, `node:sqlite`, `node:crypto`, `node:fs`.

## File

| File | Fungsi |
|---|---|
| `server.js` | **Titik masuk** (`npm start`). Memuat konfigurasi, memeriksa kunci (`assertStartable`), membuka DB, membuat app, menjalankan `tick` scheduler saat start dan berkala (`tickMs`), melayani HTTP, serta shutdown rapi pada `SIGINT`/`SIGTERM` |
| `app.js` | **`createApp(ctx)`** mengembalikan `{ handle, tick, ctx }`. Berisi router, autentikasi (peneliti: Bearer key; peserta: token), file statis (`/p/`, `/researcher/`, `/shared/`, dengan penolakan path traversal), unduhan CSV (dengan BOM), `readJson` (415/413/400), header keamanan (CSP, dll.), dan rate limiter per IP |
| `config.js` | `loadConfig(env, argv)` membaca `.env`/argumen (`--test-mode`); `assertStartable` menolak kunci peneliti kosong atau < 24 karakter; `PROTOCOL_DEFAULTS` (periode 15 menit, reminder 2 menit, grace 5 menit, pengingat penundaan 5 menit); `SESSION_DURATION` (default 60, 5–720 menit); `pilotResultsDir` (`PILOT_RESULTS_DIR`) |
| `db.js` | `openDatabase(path, { now })`: membuka `node:sqlite` (`DatabaseSync`) dengan WAL, `busy_timeout`, `foreign_keys`, lalu menjalankan migrasi dari `../migrations/`. `transaction(db, fn)`: `BEGIN IMMEDIATE`, dengan penanganan transaksi bersarang |
| `clock.js` | `systemClock` dan `createFakeClock(startIso)` (`set`/`advance`). Seluruh kode memakai `ctx.clock.now()` sehingga tes tidak menunggu waktu sungguhan |
| `util.js` | `AppError(status, code, message, detail)`, `newId`, `newToken`, `sha256`, `iso`/`parseIso`/`isIsoUtc`, `safeEqual` (perbandingan waktu-konstan), `canonicalJson`, `cleanShortText` (validasi teks pendek tanpa PII) |

## Konteks (`ctx`)

Semua service menerima satu objek `ctx = { db, clock, config }`. Dengan begitu tes dapat memberi DB `:memory:` dan fake clock, sedangkan produksi memberi DB file dan jam sistem.

## Rute HTTP (`app.js`)

| Aktor | Rute |
|---|---|
| Umum | `GET /health`; statis `/p/`, `/researcher/`, `/shared/` |
| Peneliti (`Authorization: Bearer <RESEARCHER_API_KEY>`) | `GET /api/config`; `GET/POST /api/subjects`; `POST /api/subjects/:id/delete`; `GET/POST /api/sessions`; `POST /api/sessions/:id/delete` (keduanya `{ confirm: <ID> }`, DEC-24); `GET/POST /api/tablets`; `POST /api/tablets/:kode/subject` (taruh peserta, tautan otomatis); `…/subject/remove`; `…/token` (tautan baru); `…/delete`; `POST /api/tablets/swap` (`{ a, b }`); `POST /api/tablets/clear` (DEC-26); `GET /api/sessions/:id/status`; `POST /api/sessions/:id/participants` (`issue_token=false` = tanpa tautan pribadi); `POST .../participants/:spId/token`; `POST /api/sessions/:id/start`; `POST /api/sessions/:id/end`; `GET /api/sessions/:id/events`; `GET /api/sessions/:id/export` (`format=json\|csv&table=…`); `POST /api/sessions/:id/recordings`; `GET /api/sessions/:id/recording-candidates`; `POST /api/sessions/:id/recordings/link` (`{ test_id, run_id }`); `POST /api/pvt-results/import`; `GET/POST /api/shifts`; `POST /api/shifts/:id/start` (sesi 1); `…/next` (sesi 2); `…/end`; `…/delete` (`{ confirm }`); `GET /api/pvt-access`; `POST /api/pvt-access/code` (buat/ganti kode PVT, DEC-28) |
| Peserta (token tautan per orang **atau** per tablet/stasiun, DEC-25) | `GET /api/participant/me/status`; `POST /api/participant/assessments/:id/start`; `…/submit` (wajib `Idempotency-Key`); `…/defer`; `…/resume`; `POST /api/participant/reminders/:id/ack` |
| Publik | `POST /api/pvt/session` (`{ code }` → token perangkat; salah kode dihitung pembatas login per IP) |
| Perangkat PVT (token dari kode PVT, DEC-27/28) | `GET /api/pvt/config`; `GET /api/pvt/shifts`; `GET /api/pvt/shifts/:id/subjects` (ATC terdaftar); `GET /api/pvt/shifts/:id/subjects/:subjectId` (status PRE/POST); `POST /api/pvt/results` |

Rute peserta tidak membawa ID peserta; identitas diambil dari token. Tidak ada rute PVT untuk peserta.

## Hubungan dengan folder lain

- `app.js` → `services/*` (semua logika), `../web/*` (file statis yang dilayani), `config.js`, `util.js`.
- `db.js` → `../migrations/*.sql`.
- `../scripts/import-pvt.js` dan `link-recording.js` membuka DB sendiri lewat `config.js`, `db.js`, dan service yang sama (tanpa `server.js`), sehingga aman dijalankan saat server hidup (WAL + `busy_timeout`). `../scripts/e2e.js` menjalankan `server.js` sebagai proses terpisah.
- `../tests/helpers.js` membuat `ctx` dan `createApp` yang sama dengan produksi.
- `../web/*` hanya berbicara dengan API di `app.js`, tidak pernah ke DB.
