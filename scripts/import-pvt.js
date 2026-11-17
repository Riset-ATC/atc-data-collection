'use strict';

/**
 * Impor hasil PVT dari file (integrasi berbasis file, DEC-21).
 *   npm run pvt:import -- <file.json|file.jsonl> [file2 ...]
 * Aman dijalankan saat server hidup (SQLite WAL + busy_timeout). Idempoten per pvt_run_id.
 * Exit code: 0 = semua dibuat/duplikat, 2 = ada yang ditolak, 1 = error.
 */

const fs = require('node:fs');
const path = require('node:path');
const { loadConfig } = require('../src/config');
const { openDatabase } = require('../src/db');
const { systemClock } = require('../src/clock');
const pvt = require('../src/services/pvt');

function main(argv) {
  const files = argv.filter((a) => !a.startsWith('--'));
  if (files.length === 0) {
    console.error('Pemakaian: npm run pvt:import -- <file.json|file.jsonl> [file lain ...]');
    return 1;
  }
  const config = loadConfig();
  const db = openDatabase(config.dbPath);
  const ctx = { db, clock: systemClock, config };
  let anyRejected = false;
  try {
    for (const file of files) {
      const abs = path.resolve(file);
      const items = pvt.parsePvtFile(fs.readFileSync(abs, 'utf8'), abs);
      const res = pvt.importPvtItems(ctx, items, { via: 'file_cli', sourceFile: path.basename(abs) });
      console.log(`${path.basename(abs)}: ${res.created} baru, ${res.duplicate} duplikat, ${res.rejected} ditolak`);
      for (const r of res.results.filter((x) => x.outcome !== 'created')) {
        console.log(`  - ${r.pvt_run_id || '(tanpa pvt_run_id)'}: ${r.outcome}${r.code ? ` [${r.code}] ${(r.errors || []).join('; ')}` : ''}`);
      }
      for (const r of res.results.filter((x) => x.flags && x.flags.length)) {
        console.log(`  ! ${r.pvt_run_id}: flag ${r.flags.join(', ')}`);
      }
      anyRejected = anyRejected || res.rejected > 0;
    }
  } finally {
    db.close();
  }
  return anyRejected ? 2 : 0;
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
