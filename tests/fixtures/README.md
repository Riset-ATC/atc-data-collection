# tests/fixtures/ — Data contoh untuk tes

Berisi data buatan (bukan data penelitian) yang dibaca oleh tes. **Jangan menaruh data penelitian nyata di sini**; folder ini masuk Git.

| Path | Isi | Dipakai oleh |
|---|---|---|
| `pvt-template.json` | Contoh lengkap satu hasil `pvt-result.v1` dengan penanda `{{RUN_ID}}`, `{{SUBJECT_ID}}`, `{{SESSION_ID}}`, `{{PHASE}}`, `{{STARTED}}`, `{{ENDED}}` yang diganti nilai sungguhan oleh tes (`COMPLETED`, 180 dtk, `validation_status: UNVALIDATED`, protokol dan perangkat contoh, trial) | `../pvt.test.js`, `../../scripts/e2e.js` |
| `pilot-run/meta.json` | Contoh bentuk `meta.json` sebuah run rekaman `pilot/` (`test_id`, `run_id`, `status`, `start_utc`, `end_utc`, parameter) | `../recordings.test.js` |
| `pilot-run/events.jsonl` | Contoh `events.jsonl` run pilot: `recording_started` (membawa `session_id` rekaman) dan chunk pertama | `../recordings.test.js` |

## Hubungan dengan folder lain

- Bentuk `pvt-template.json` harus mengikuti `../../../docs/questionnaire/schemas/pvt-result.v1.schema.json` dan `../../src/services/pvt.js`. Ubah ketiganya bersamaan bila skema PVT berubah. Skema masih **draft**.
- `pilot-run/` meniru keluaran `../../../pilot/results/raw/<testId>/<runId>/`. Bila format log pilot berubah, perbarui fixture dan `../../src/services/recordings.js`.
- Folder `pilot/` sendiri tidak pernah ditulis oleh tes ini.
