# scripts/ — CLI dan tes end-to-end

Skrip yang dijalankan dari terminal, selalu dari folder `questionnaire/` lewat `npm run …`. Ketiganya memakai modul yang sama dengan server (`../src/config.js`, `db.js`, `services/`), jadi aturan validasi dan idempotency identik.

| File | Perintah | Fungsi |
|---|---|---|
| `import-pvt.js` | `npm run pvt:import -- <file.json\|file.jsonl> [file lain …]` | Mengimpor hasil PVT `pvt-result.v1` ke database. **Idempoten** per `pvt_run_id`. Aman dijalankan saat server hidup (SQLite WAL + `busy_timeout`). Exit code: `0` semua baru/duplikat, `2` ada yang ditolak (rincian dicetak), `1` error file/argumen |
| `link-recording.js` | `npm run recording:link -- --session <S-…> --run-dir <folder run pilot> [--same-host]` | Menautkan satu run perekaman `pilot/` ke sesi penelitian. **Hanya membaca** `meta.json` dan `events.jsonl` (tidak menulis ke `pilot/`). `--same-host` menyatakan Electron dan service ini di laptop yang sama (`clock_note=same_host_system_clock`); tanpa flag itu `clock_relation_unknown`, jadi jangan mengasumsikan offset nol |
| `ui-test.js` | `npm run ui` | Tes **tampilan dashboard di browser sungguhan** (Chrome/Edge headless lewat Chrome DevTools Protocol, tanpa paket npm; atur `CHROME_PATH` bila perlu). Menjalankan server sungguhan + DB sementara, lalu memeriksa kartu Masuk saja sebelum login, navbar, halaman Peserta/Tablet/Shift/Monitoring, tambah/hapus tablet, tautan otomatis, Mulai shift ditolak bila ada tablet kosong, sesi 2 setelah tukar peserta, Akhiri shift → tablet kosong, halaman tablet peserta, dan **sistem PVT** (kode PVT salah ditolak, dua perangkat masuk dengan kode yang sama, tombol nama, tes PRE PVT-B dengan penekan otomatis + **pemeriksaan jeda antar stimulus 1–4 dtk dari data trial**, simulasi; durasi uji 15 dtk). Tangkapan layar ke `test-output/ui-shots/` |
| `e2e.js` | `npm run e2e` | Tes end-to-end memakai **server sungguhan** (proses anak) dengan MODE UJI 6/2/3 detik dan DB sementara |

## Yang diperiksa `e2e.js` (~20 detik)

Dua peserta mengisi baseline pada waktu berbeda → jadwal independen → reminder dan penundaan (`DEFERRED` → mulai) → sesi diakhiri → submit dalam grace (`submitted_after_session_end`) → impor PVT PRE/POST lewat CLI, impor ulang idempoten → ekspor JSON dan CSV diverifikasi → server dihidupkan ulang dan data tetap ada. Contoh ekspor ditulis ke `../test-output/` (di-gitignore).

## Contoh

```bash
# impor satu file
npm run pvt:import -- ../hasil-pvt/ATC01-pre.json

# tautkan run rekaman Electron (laptop yang sama)
npm run recording:link -- --session S-ABCD1234 --run-dir ../pilot/results/raw/T1/<runId> --same-host
```

Di Docker: `docker compose exec questionnaire node scripts/import-pvt.js /tmp/file.jsonl`.

## Hubungan dengan folder lain

- `import-pvt.js` → `../src/services/pvt.js` (`parsePvtFile`, `importPvtItems`); format file: `../../docs/questionnaire/pvt-integration-contract.md`; contoh: `../tests/fixtures/pvt-template.json`.
- `link-recording.js` → `../src/services/recordings.js`; membaca data dari `../../pilot/results/raw/<testId>/<runId>/` (tidak diubah); contoh: `../tests/fixtures/pilot-run/`.
- `e2e.js` → menjalankan `../src/server.js` dan memanggil API-nya dengan HTTP biasa.
- Hasil impor/tautan terlihat di dashboard (`../web/researcher/`) dan ekspor (`../src/services/reporting.js`).
