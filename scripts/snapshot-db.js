'use strict';

/**
 * Salinan konsisten database (WAL sudah digabung) untuk dibuka di alat lain, mis. ekstensi SQLite di VS Code.
 *   npm run db:snapshot            → data/snapshot.sqlite
 *   npm run db:snapshot -- <file>  → file lain
 * Aman saat server hidup (database asli dibuka hanya-baca dan tidak diubah). Berkas lama ditimpa.
 * Isinya DATA PENELITIAN: jangan di-commit atau dibagikan sembarangan (folder data/ di-gitignore).
 */

const fs = require('node:fs');
const path = require('node:path');
const { DatabaseSync } = require('node:sqlite');
const { loadConfig } = require('../src/config');

function main(argv) {
  const config = loadConfig();
  const target = path.resolve(argv[0] || path.join(path.dirname(config.dbPath), 'snapshot.sqlite'));
  if (!fs.existsSync(config.dbPath)) {
    console.error(`Database tidak ditemukan: ${config.dbPath}`);
    return 1;
  }
  if (target === config.dbPath) {
    console.error('Tujuan tidak boleh sama dengan database asli.');
    return 1;
  }
  fs.rmSync(target, { force: true });
  const db = new DatabaseSync(config.dbPath, { readOnly: true });
  try {
    db.exec(`VACUUM INTO '${target.replace(/'/g, "''")}'`);
  } finally {
    db.close();
  }
  const snap = new DatabaseSync(target, { readOnly: true });
  const sessions = snap.prepare('SELECT COUNT(*) AS n FROM sessions').get().n;
  const assessments = snap.prepare('SELECT COUNT(*) AS n FROM assessments').get().n;
  snap.close();
  console.log(`Snapshot dibuat: ${target}`);
  console.log(`  ${sessions} sesi, ${assessments} kuesioner. Buka berkas ini (bukan data/questionnaire.sqlite) di VS Code.`);
  return 0;
}

process.exitCode = main(process.argv.slice(2));
