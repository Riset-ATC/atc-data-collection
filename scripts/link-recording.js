'use strict';

/**
 * Menautkan satu run perekaman pilot ke sesi penelitian (HANYA MEMBACA folder pilot).
 *   npm run recording:link -- --session <S-...> --run-dir <../pilot/results/raw/<testId>/<runId>> [--same-host]
 * --same-host: nyatakan bahwa Electron dan service ini berjalan di laptop yang sama (jam sama).
 * Tanpa flag itu, clock_note = "clock_relation_unknown" agar analis tidak mengasumsikan offset nol.
 */

const path = require('node:path');
const { loadConfig } = require('../src/config');
const { openDatabase } = require('../src/db');
const { systemClock } = require('../src/clock');
const recordings = require('../src/services/recordings');

function arg(argv, name) {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 ? argv[i + 1] : undefined;
}

function main(argv) {
  const sessionId = arg(argv, 'session');
  const runDir = arg(argv, 'run-dir');
  if (!sessionId || !runDir) {
    console.error('Pemakaian: npm run recording:link -- --session <S-...> --run-dir <pilot/results/raw/<testId>/<runId>> [--same-host]');
    return 1;
  }
  const config = loadConfig();
  const db = openDatabase(config.dbPath);
  try {
    const info = recordings.readRunDir(path.resolve(runDir));
    const clockNote = argv.includes('--same-host') ? 'same_host_system_clock' : 'clock_relation_unknown';
    const out = recordings.linkRecording({ db, clock: systemClock, config }, sessionId, info, { clockNote, method: 'cli' });
    console.log(`${out.already_linked ? 'Sudah tertaut' : 'Tertaut'}: ${info.test_id}/${info.run_id} → ${sessionId}`);
    console.log(`  recording_start_utc=${info.recording_start_utc} recording_end_utc=${info.recording_end_utc} clock_note=${clockNote}`);
    return 0;
  } finally {
    db.close();
  }
}

if (require.main === module) {
  try {
    process.exitCode = main(process.argv.slice(2));
  } catch (error) {
    console.error(`Gagal: ${error.message}`);
    process.exitCode = 1;
  }
}

module.exports = { main };
