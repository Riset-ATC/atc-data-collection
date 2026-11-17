'use strict';

/**
 * Menautkan run perekaman pilot (pilot/results/raw/<testId>/<runId>/) ke sesi penelitian.
 * Hanya MEMBACA meta.json dan events.jsonl; tidak pernah menulis ke folder pilot (DEC-19).
 * recording_uuid = sessionId internal run pilot (untuk validasi IPC), BUKAN session_id penelitian.
 */

const fs = require('node:fs');
const path = require('node:path');
const { transaction } = require('../db');
const { AppError, newId, iso, isIsoUtc } = require('../util');
const { audit } = require('./audit');

const SAFE_ID = /^[a-zA-Z0-9_-]{1,80}$/;

function readRunDir(runDir) {
  const metaPath = path.join(runDir, 'meta.json');
  if (!fs.existsSync(metaPath)) {
    throw new AppError(400, 'meta_not_found', `meta.json tidak ditemukan di ${runDir}`);
  }
  const meta = JSON.parse(fs.readFileSync(metaPath, 'utf8'));
  let recordingUuid = null;
  let firstChunkUtc = null;
  const eventsPath = path.join(runDir, 'events.jsonl');
  if (fs.existsSync(eventsPath)) {
    for (const line of fs.readFileSync(eventsPath, 'utf8').split(/\r?\n/)) {
      if (!line.trim()) {
        continue;
      }
      let event;
      try {
        event = JSON.parse(line);
      } catch {
        continue;
      }
      if (event.type === 'recording_started' && typeof event.session_id === 'string') {
        recordingUuid = event.session_id;
      }
      if (!firstChunkUtc && event.type === 'chunk' && isIsoUtc(event.utc)) {
        firstChunkUtc = event.utc;
      }
    }
  }
  return {
    test_id: meta.test_id,
    run_id: meta.run_id,
    recording_uuid: recordingUuid,
    recording_start_utc: meta.start_utc,
    recording_end_utc: meta.end_utc ?? null,
    recording_status: meta.status ?? null,
    first_chunk_utc: firstChunkUtc
  };
}

function linkRecording(ctx, sessionId, info, { clockNote, method = 'api', actor = 'researcher' }) {
  if (typeof info.test_id !== 'string' || typeof info.run_id !== 'string'
    || !SAFE_ID.test(info.test_id) || !SAFE_ID.test(info.run_id)) {
    throw new AppError(400, 'invalid_input', 'test_id/run_id tidak valid');
  }
  for (const key of ['recording_start_utc', 'recording_end_utc']) {
    if (info[key] !== null && info[key] !== undefined && !isIsoUtc(info[key])) {
      throw new AppError(400, 'invalid_input', `${key} harus ISO 8601 UTC`);
    }
  }
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const session = ctx.db.prepare('SELECT * FROM sessions WHERE session_id = ?').get(sessionId);
    if (!session) {
      throw new AppError(404, 'session_not_found', 'Sesi tidak ditemukan');
    }
    const existing = ctx.db.prepare('SELECT * FROM recording_links WHERE test_id = ? AND run_id = ?').get(info.test_id, info.run_id);
    if (existing) {
      if (existing.session_id !== sessionId) {
        throw new AppError(409, 'recording_already_linked', `Run ini sudah ditautkan ke sesi ${existing.session_id}`);
      }
      return { link: existing, already_linked: true };
    }
    const linkId = newId('RL', 8);
    ctx.db.prepare(`INSERT INTO recording_links (link_id, session_id, test_id, run_id, recording_uuid, recording_start_utc,
        recording_end_utc, recording_status, clock_note, linked_at_utc, link_method) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`)
      .run(linkId, sessionId, info.test_id, info.run_id, info.recording_uuid ?? null, info.recording_start_utc ?? null,
        info.recording_end_utc ?? null, info.recording_status ?? null, clockNote, iso(now), method);
    const offset = session.started_at_utc && info.recording_start_utc
      ? Date.parse(info.recording_start_utc) - Date.parse(session.started_at_utc)
      : null;
    audit(ctx, { actor, type: 'recording_linked', sessionId, entityId: linkId,
      detail: { test_id: info.test_id, run_id: info.run_id, recording_start_minus_session_start_ms: offset,
        clock_note: clockNote, link_method: method } });
    return { link: ctx.db.prepare('SELECT * FROM recording_links WHERE link_id = ?').get(linkId), already_linked: false };
  });
}

// ---------- Opsi A (DEC-23): deteksi run di folder pilot lokal, tanpa menulis ke pilot/ ----------

/** clock_note untuk run yang dibaca dari folder pilot di mesin server. */
const LOCAL_CLOCK_NOTE = 'local_results_dir';
const MAX_RUNS = 500;

/**
 * Daftar run di <pilotResultsDir>/<testId>/<runId>/meta.json. Run yang rusak dilewati dan dilaporkan.
 * Hanya nama folder yang lolos SAFE_ID yang dibaca (tidak mengikuti path aneh).
 */
function listRuns(ctx) {
  const dir = ctx.config.pilotResultsDir;
  if (!dir || !fs.existsSync(dir)) {
    return { available: false, runs: [], errors: [] };
  }
  const runs = [];
  const errors = [];
  for (const testId of safeSubdirs(dir)) {
    for (const runId of safeSubdirs(path.join(dir, testId))) {
      const runDir = path.join(dir, testId, runId);
      if (!fs.existsSync(path.join(runDir, 'meta.json'))) {
        continue;
      }
      try {
        const info = readRunDir(runDir);
        if (info.test_id !== testId || info.run_id !== runId || !isIsoUtc(info.recording_start_utc)) {
          errors.push({ test_id: testId, run_id: runId, error: 'meta_mismatch_or_no_start' });
          continue;
        }
        runs.push(info);
      } catch (error) {
        errors.push({ test_id: testId, run_id: runId, error: error.code || 'unreadable' });
      }
    }
  }
  runs.sort((a, b) => b.recording_start_utc.localeCompare(a.recording_start_utc));
  return { available: true, runs: runs.slice(0, MAX_RUNS), errors };
}

function safeSubdirs(dir) {
  try {
    return fs.readdirSync(dir, { withFileTypes: true })
      .filter((d) => d.isDirectory() && SAFE_ID.test(d.name))
      .map((d) => d.name);
  } catch {
    return [];
  }
}

/**
 * Run yang waktunya beririsan dengan sesi [started_at, ended_at || sekarang].
 * Run tanpa end_utc dianggap masih berjalan (berakhir = sekarang) dan tidak pernah ditautkan otomatis.
 * auto_eligible: run sudah selesai, belum tertaut, dan LEBIH DARI 50% durasinya jatuh di dalam sesi ini.
 * Aturan > 50% mencegah satu run yang melintasi dua sesi berurutan tertaut ke sesi yang salah.
 */
function recordingCandidates(ctx, sessionId) {
  const session = ctx.db.prepare('SELECT * FROM sessions WHERE session_id = ?').get(sessionId);
  if (!session) {
    throw new AppError(404, 'session_not_found', 'Sesi tidak ditemukan');
  }
  const scan = listRuns(ctx);
  if (!session.started_at_utc) {
    return { ...scan, candidates: [] };
  }
  const now = ctx.clock.now();
  const sStart = Date.parse(session.started_at_utc);
  const sEnd = session.ended_at_utc ? Date.parse(session.ended_at_utc) : now;
  const links = new Map(ctx.db.prepare('SELECT test_id, run_id, session_id FROM recording_links').all()
    .map((l) => [`${l.test_id}/${l.run_id}`, l.session_id]));
  const candidates = [];
  for (const run of scan.runs) {
    const rStart = Date.parse(run.recording_start_utc);
    const finished = isIsoUtc(run.recording_end_utc);
    const rEnd = finished ? Date.parse(run.recording_end_utc) : Math.max(now, rStart);
    const overlapMs = Math.min(rEnd, sEnd) - Math.max(rStart, sStart);
    if (overlapMs <= 0) {
      continue;
    }
    const runMs = Math.max(1, rEnd - rStart);
    const linkedSession = links.get(`${run.test_id}/${run.run_id}`) || null;
    const ratio = overlapMs / runMs;
    candidates.push({
      ...run,
      finished,
      overlap_ms: overlapMs,
      overlap_ratio_of_run: Math.round(ratio * 1000) / 1000,
      linked_session_id: linkedSession,
      auto_eligible: finished && !linkedSession && ratio > 0.5
    });
  }
  return { ...scan, candidates };
}

/** Tautan dari dashboard: peneliti memilih run berdasarkan test_id/run_id (bukan path bebas). */
function linkRunById(ctx, sessionId, { test_id: testId, run_id: runId } = {}, { method = 'dashboard', actor = 'researcher' } = {}) {
  if (typeof testId !== 'string' || typeof runId !== 'string' || !SAFE_ID.test(testId) || !SAFE_ID.test(runId)) {
    throw new AppError(400, 'invalid_input', 'test_id/run_id tidak valid');
  }
  const dir = ctx.config.pilotResultsDir;
  if (!dir || !fs.existsSync(dir)) {
    throw new AppError(409, 'pilot_results_unavailable', 'Folder hasil pilot tidak ditemukan di server (PILOT_RESULTS_DIR)');
  }
  const runDir = path.join(dir, testId, runId);
  if (!fs.existsSync(path.join(runDir, 'meta.json'))) {
    throw new AppError(404, 'run_not_found', `Run ${testId}/${runId} tidak ditemukan`);
  }
  return linkRecording(ctx, sessionId, readRunDir(runDir), { clockNote: LOCAL_CLOCK_NOTE, method, actor });
}

/** Tautkan otomatis semua kandidat auto_eligible. Tidak pernah melempar error ke pemanggil. */
function autoLinkForSession(ctx, sessionId) {
  const linked = [];
  try {
    for (const c of recordingCandidates(ctx, sessionId).candidates) {
      if (!c.auto_eligible) {
        continue;
      }
      const out = linkRecording(ctx, sessionId, c, { clockNote: LOCAL_CLOCK_NOTE, method: 'auto', actor: 'scheduler' });
      if (!out.already_linked) {
        linked.push(`${c.test_id}/${c.run_id}`);
      }
    }
  } catch (error) {
    audit(ctx, { actor: 'scheduler', type: 'recording_autolink_failed', sessionId,
      detail: { error: error.code || 'error', message: String(error.message).slice(0, 200) } });
  }
  return linked;
}

/**
 * Dipanggil scheduler (dibatasi ctx.config.autoLinkScanMs): coba tautkan otomatis untuk sesi yang baru ditutup,
 * karena run sering baru selesai (end_utc tertulis) beberapa saat SETELAH sesi ditutup.
 */
function autoLinkRecentSessions(ctx, now) {
  const since = new Date(now - ctx.config.autoLinkWindowMs).toISOString();
  const sessions = ctx.db.prepare(`SELECT session_id FROM sessions WHERE status = 'CLOSED' AND ended_at_utc >= ?`).all(since);
  let count = 0;
  for (const s of sessions) {
    count += autoLinkForSession(ctx, s.session_id).length;
  }
  return count;
}

module.exports = { readRunDir, linkRecording, listRuns, recordingCandidates, linkRunById, autoLinkForSession,
  autoLinkRecentSessions, LOCAL_CLOCK_NOTE };
