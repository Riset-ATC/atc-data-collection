'use strict';

const path = require('node:path');

const ROOT = path.join(__dirname, '..');

/** Aturan protokol (CLAUDE.md §4). Hanya dapat diubah per sesi dalam MODE UJI yang diberi label. */
const PROTOCOL_DEFAULTS = Object.freeze({
  periodMs: 15 * 60 * 1000,
  reminderIntervalMs: 2 * 60 * 1000,
  closeGraceMs: 5 * 60 * 1000,
  deferReminderMs: 5 * 60 * 1000   // DEC-22: pengingat setelah 5 menit berstatus DEFERRED
});

/** DEC-23: durasi sesi. Bukan interval protokol; peneliti boleh mengaturnya per sesi tanpa MODE UJI. */
const SESSION_DURATION = Object.freeze({
  defaultMinutes: 60,
  minMinutes: 5,
  maxMinutes: 12 * 60
});

function loadConfig(env = process.env, argv = process.argv) {
  const testMode = env.QUESTIONNAIRE_TEST_MODE === '1' || argv.includes('--test-mode');
  const port = Number(env.PORT || 8787);
  if (!Number.isInteger(port) || port < 0 || port > 65535) {
    throw new Error('PORT tidak valid');
  }
  const tokenTtlHours = Number(env.TOKEN_TTL_HOURS || 24);
  if (!Number.isFinite(tokenTtlHours) || tokenTtlHours <= 0 || tokenTtlHours > 24 * 14) {
    throw new Error('TOKEN_TTL_HOURS harus antara 0 dan 336');
  }
  const stationTtlHours = Number(env.STATION_TOKEN_TTL_HOURS || 168);
  if (!Number.isFinite(stationTtlHours) || stationTtlHours <= 0 || stationTtlHours > 24 * 60) {
    throw new Error('STATION_TOKEN_TTL_HOURS harus antara 0 dan 1440');
  }
  const researcherApiKey = env.RESEARCHER_API_KEY || '';
  return {
    host: env.HOST || '127.0.0.1',
    port,
    dbPath: env.DB_PATH ? path.resolve(ROOT, env.DB_PATH) : path.join(ROOT, 'data', 'questionnaire.sqlite'),
    researcherApiKey,
    tokenTtlMs: tokenTtlHours * 3600 * 1000,
    // DEC-25: tautan tablet (stasiun) berlaku lintas sesi, jadi lebih lama daripada tautan per orang.
    stationTokenTtlMs: Number(env.STATION_TOKEN_TTL_HOURS || 168) * 3600 * 1000,
    testMode,
    // DEC-27: durasi tes PVT selain 180 dtk HANYA di MODE UJI (protokol diberi label pvt-web-TEST).
    pvtTestDurationS: parsePvtTestDuration(env.PVT_TEST_DURATION_SECONDS),
    tickMs: Number(env.TICK_MS || 1000),
    onlineWindowMs: 30 * 1000,
    webRoot: path.join(ROOT, 'web'),
    // Opsi A: folder run perekaman pilot yang HANYA dibaca untuk deteksi/tautan otomatis.
    pilotResultsDir: env.PILOT_RESULTS_DIR
      ? path.resolve(ROOT, env.PILOT_RESULTS_DIR)
      : path.join(ROOT, '..', 'pilot', 'results', 'raw'),
    autoLinkScanMs: 30 * 1000,             // seberapa sering scheduler memeriksa run baru untuk sesi yang baru ditutup
    autoLinkWindowMs: 6 * 3600 * 1000      // berapa lama setelah sesi ditutup tautan otomatis masih dicoba
  };
}

function parsePvtTestDuration(value) {
  if (value === undefined || value === '') {
    return null;
  }
  const n = Number(value);
  if (!Number.isInteger(n) || n < 5 || n > 600) {
    throw new Error('PVT_TEST_DURATION_SECONDS harus bilangan bulat 5..600');
  }
  return n;
}

function assertStartable(config) {
  if (!config.researcherApiKey || config.researcherApiKey.length < 24) {
    throw new Error('RESEARCHER_API_KEY wajib diisi (minimal 24 karakter). Lihat .env.example.');
  }
}

module.exports = { loadConfig, assertStartable, PROTOCOL_DEFAULTS, SESSION_DURATION, ROOT };
