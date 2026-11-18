'use strict';

/**
 * Integrasi hasil PVT dari sistem PVT terpisah (DEC-21). Modul ini TIDAK menjalankan tes PVT
 * dan TIDAK menghitung ulang reaction time — hanya memvalidasi struktur, mengaitkan identitas,
 * menyimpan payload utuh, dan menandai ketidakcocokan waktu.
 */

const { transaction } = require('../db');
const { AppError, newId, iso, parseIso, isIsoUtc, sha256, canonicalJson } = require('../util');
const { audit } = require('./audit');

const SCHEMA_VERSION = 'pvt-result.v1';
const PHASES = new Set(['PRE', 'POST']);
const STATUSES = new Set(['COMPLETED', 'INTERRUPTED', 'ABORTED', 'FAILED']);
const OUTCOMES = new Set(['VALID', 'LAPSE', 'FALSE_START', 'OMISSION', 'TIMEOUT']);
const RUN_ID = /^[A-Za-z0-9._:-]{1,128}$/;
const MAX_TRIALS = 5000;
const DURATION_TOLERANCE_S = 5;

/** Mengembalikan daftar error validasi (kosong = valid). */
function validatePvtPayload(p) {
  const errors = [];
  const req = (cond, msg) => {
    if (!cond) {
      errors.push(msg);
    }
  };
  if (!p || typeof p !== 'object' || Array.isArray(p)) {
    return ['payload harus berupa objek JSON'];
  }
  req(p.schema_version === SCHEMA_VERSION, `schema_version harus "${SCHEMA_VERSION}"`);
  req(isText(p.source_system, 64), 'source_system wajib (teks ≤ 64)');
  req(typeof p.pvt_run_id === 'string' && RUN_ID.test(p.pvt_run_id), 'pvt_run_id wajib (A-Z a-z 0-9 . _ : -, ≤ 128)');
  req(isText(p.subject_id, 32), 'subject_id wajib');
  req(isText(p.session_id, 32), 'session_id wajib');
  req(PHASES.has(p.phase), 'phase harus PRE atau POST');
  req(STATUSES.has(p.status), 'status harus COMPLETED, INTERRUPTED, ABORTED, atau FAILED');
  req(isIsoUtc(p.test_started_at_utc), 'test_started_at_utc wajib (ISO 8601 UTC, akhiran Z)');
  if (p.test_ended_at_utc !== undefined && p.test_ended_at_utc !== null) {
    req(isIsoUtc(p.test_ended_at_utc), 'test_ended_at_utc harus ISO 8601 UTC');
    if (isIsoUtc(p.test_ended_at_utc) && isIsoUtc(p.test_started_at_utc)) {
      req(Date.parse(p.test_ended_at_utc) >= Date.parse(p.test_started_at_utc), 'test_ended_at_utc sebelum test_started_at_utc');
    }
  }
  if (p.duration_s !== undefined && p.duration_s !== null) {
    req(isNum(p.duration_s) && p.duration_s >= 0 && p.duration_s <= 3600, 'duration_s harus angka 0..3600');
  }
  if (p.status === 'COMPLETED') {
    req(isIsoUtc(p.test_ended_at_utc), 'COMPLETED wajib memiliki test_ended_at_utc');
    req(isNum(p.duration_s), 'COMPLETED wajib memiliki duration_s');
    req(p.summary && typeof p.summary === 'object', 'COMPLETED wajib memiliki summary (hasil reaction time)');
  }
  req(p.protocol && typeof p.protocol === 'object' && isText(p.protocol.name, 64) && isText(p.protocol.version, 32),
    'protocol.name dan protocol.version wajib');
  req(p.device && typeof p.device === 'object' && !Array.isArray(p.device), 'device wajib (objek informasi perangkat)');
  if (p.validation_status !== undefined) {
    req(isText(p.validation_status, 32), 'validation_status harus teks ≤ 32');
  }
  if (p.summary !== undefined && p.summary !== null) {
    const s = p.summary;
    req(typeof s === 'object' && !Array.isArray(s), 'summary harus objek');
    for (const key of ['n_trials', 'lapses', 'false_starts', 'omissions', 'n_valid']) {
      if (s && s[key] !== undefined && s[key] !== null) {
        req(Number.isInteger(s[key]) && s[key] >= 0, `summary.${key} harus bilangan bulat ≥ 0`);
      }
    }
    for (const key of ['median_rt_ms', 'mean_rt_ms']) {
      if (s && s[key] !== undefined && s[key] !== null) {
        req(isNum(s[key]) && s[key] >= 0, `summary.${key} harus angka ≥ 0`);
      }
    }
  }
  if (p.trials !== undefined && p.trials !== null) {
    if (!Array.isArray(p.trials) || p.trials.length > MAX_TRIALS) {
      errors.push(`trials harus array (maks ${MAX_TRIALS})`);
    } else {
      const seen = new Set();
      p.trials.forEach((t, i) => {
        if (!t || typeof t !== 'object' || !Number.isInteger(t.index) || seen.has(t.index)) {
          errors.push(`trials[${i}].index wajib bilangan bulat unik`);
          return;
        }
        seen.add(t.index);
        if (!OUTCOMES.has(t.outcome)) {
          errors.push(`trials[${i}].outcome harus salah satu ${[...OUTCOMES].join('/')}`);
        }
        for (const key of ['stimulus_onset_ms', 'response_ms', 'rt_ms']) {
          if (t[key] !== undefined && t[key] !== null && !isNum(t[key])) {
            errors.push(`trials[${i}].${key} harus angka atau null`);
          }
        }
      });
    }
  }
  return errors.slice(0, 20);
}

function isText(v, max) {
  return typeof v === 'string' && v.trim().length > 0 && v.length <= max;
}

function isNum(v) {
  return typeof v === 'number' && Number.isFinite(v);
}

/**
 * Impor satu hasil PVT. Mengembalikan { outcome: 'created'|'duplicate'|'rejected', ... }.
 * Penolakan dicatat di integration_rejections dan tidak pernah memengaruhi sesi/kuesioner.
 */
function importPvtResult(ctx, payload, { via, sourceFile = null } = {}) {
  const now = ctx.clock.now();
  const errors = validatePvtPayload(payload);
  if (errors.length > 0) {
    return reject(ctx, payload, { via, sourceFile, now, status: 400, code: 'invalid_schema', detail: errors });
  }
  return transaction(ctx.db, () => {
    const hash = sha256(canonicalJson(payload));
    const existing = ctx.db.prepare('SELECT * FROM pvt_results WHERE pvt_run_id = ?').get(payload.pvt_run_id);
    if (existing) {
      if (existing.payload_sha256 === hash) {
        return { outcome: 'duplicate', status: 200, pvt_result_id: existing.pvt_result_id, pvt_run_id: payload.pvt_run_id };
      }
      return reject(ctx, payload, { via, sourceFile, now, status: 409, code: 'pvt_run_id_conflict',
        detail: ['pvt_run_id sudah ada dengan isi berbeda'] });
    }
    const session = ctx.db.prepare('SELECT * FROM sessions WHERE session_id = ?').get(payload.session_id);
    if (!session) {
      return reject(ctx, payload, { via, sourceFile, now, status: 422, code: 'unknown_session', detail: ['session_id tidak dikenal'] });
    }
    const participant = ctx.db.prepare('SELECT * FROM session_participants WHERE session_id = ? AND subject_id = ?')
      .get(payload.session_id, payload.subject_id);
    if (!participant) {
      return reject(ctx, payload, { via, sourceFile, now, status: 422, code: 'subject_not_in_session',
        detail: ['subject_id tidak terdaftar pada session_id tersebut'] });
    }
    if (payload.status === 'COMPLETED') {
      const completed = ctx.db.prepare(`SELECT pvt_run_id FROM pvt_results WHERE session_participant_id = ? AND phase = ?
          AND status = 'COMPLETED'`).get(participant.session_participant_id, payload.phase);
      if (completed) {
        return reject(ctx, payload, { via, sourceFile, now, status: 409, code: 'completed_exists',
          detail: [`Sudah ada hasil COMPLETED ${payload.phase} (pvt_run_id ${completed.pvt_run_id}); peneliti perlu memutuskan`] });
      }
    }
    const flags = timingFlags(payload, session);
    const summary = payload.summary || {};
    const pvtResultId = newId('PV', 10);
    ctx.db.prepare(`INSERT INTO pvt_results (pvt_result_id, pvt_run_id, source_system, session_id, subject_id,
        session_participant_id, phase, status, test_started_at_utc, test_ended_at_utc, duration_s, protocol_name,
        protocol_version, validation_status, n_trials, median_rt_ms, mean_rt_ms, lapses, false_starts, flags_json,
        payload_sha256, payload_json, received_at_utc, received_via, source_file)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`)
      .run(pvtResultId, payload.pvt_run_id, payload.source_system, payload.session_id, payload.subject_id,
        participant.session_participant_id, payload.phase, payload.status, payload.test_started_at_utc,
        payload.test_ended_at_utc ?? null, payload.duration_s ?? null, payload.protocol.name, payload.protocol.version,
        payload.validation_status || 'UNVALIDATED', summary.n_trials ?? null, summary.median_rt_ms ?? null,
        summary.mean_rt_ms ?? null, summary.lapses ?? null, summary.false_starts ?? null, JSON.stringify(flags),
        hash, JSON.stringify(payload), iso(now), via, sourceFile);
    const insertTrial = ctx.db.prepare(`INSERT INTO pvt_trials (pvt_result_id, trial_index, stimulus_onset_ms, response_ms, rt_ms, outcome)
        VALUES (?, ?, ?, ?, ?, ?)`);
    for (const t of payload.trials || []) {
      insertTrial.run(pvtResultId, t.index, t.stimulus_onset_ms ?? null, t.response_ms ?? null, t.rt_ms ?? null, t.outcome);
    }
    audit(ctx, { actor: 'import', type: 'pvt_result_imported', sessionId: payload.session_id,
      sessionParticipantId: participant.session_participant_id, entityId: pvtResultId,
      detail: { pvt_run_id: payload.pvt_run_id, phase: payload.phase, status: payload.status, flags, via, source_file: sourceFile } });
    return { outcome: 'created', status: 201, pvt_result_id: pvtResultId, pvt_run_id: payload.pvt_run_id, flags };
  });
}

/** Ketidakcocokan waktu ditandai, bukan ditolak, agar data tidak hilang. */
function timingFlags(p, session) {
  const flags = [];
  const startedAt = Date.parse(p.test_started_at_utc);
  if (p.phase === 'PRE' && session.started_at_utc && startedAt > parseIso(session.started_at_utc)) {
    flags.push('pre_after_session_start');
  }
  if (p.phase === 'POST' && (!session.ended_at_utc || startedAt < parseIso(session.ended_at_utc))) {
    flags.push('post_before_session_end');
  }
  if (isNum(p.duration_s) && isIsoUtc(p.test_ended_at_utc)) {
    const wall = (Date.parse(p.test_ended_at_utc) - startedAt) / 1000;
    if (Math.abs(wall - p.duration_s) > DURATION_TOLERANCE_S) {
      flags.push('duration_mismatch');
    }
  }
  return flags;
}

function reject(ctx, payload, { via, sourceFile, now, status, code, detail }) {
  const safe = payload && typeof payload === 'object' ? payload : {};
  const str = (v) => (typeof v === 'string' ? v.slice(0, 128) : null);
  ctx.db.prepare(`INSERT INTO integration_rejections (received_at_utc, received_via, source_file, pvt_run_id, session_id,
      subject_id, reason_code, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)`)
    .run(iso(now), via, sourceFile, str(safe.pvt_run_id), str(safe.session_id), str(safe.subject_id), code, JSON.stringify(detail));
  return { outcome: 'rejected', status, code, errors: detail, pvt_run_id: str(safe.pvt_run_id) };
}

/** Teks file .json (objek atau array) atau .jsonl (satu objek per baris). */
function parsePvtFile(text, fileName = '') {
  const trimmed = text.replace(/^﻿/, '').trim();
  if (fileName.toLowerCase().endsWith('.jsonl')) {
    return trimmed.split(/\r?\n/).filter((line) => line.trim()).map((line, i) => {
      try {
        return JSON.parse(line);
      } catch {
        throw new AppError(400, 'invalid_json', `Baris ${i + 1} bukan JSON valid`);
      }
    });
  }
  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new AppError(400, 'invalid_json', 'File bukan JSON valid');
  }
  return Array.isArray(parsed) ? parsed : [parsed];
}

function importPvtItems(ctx, items, opts) {
  if (!Array.isArray(items) || items.length === 0 || items.length > 500) {
    throw new AppError(400, 'invalid_input', 'Impor harus berisi 1..500 hasil');
  }
  const results = items.map((item) => importPvtResult(ctx, item, opts));
  const count = (o) => results.filter((r) => r.outcome === o).length;
  return { created: count('created'), duplicate: count('duplicate'), rejected: count('rejected'), results };
}

/** Status PVT per peserta & fase untuk dashboard (informasi saja). */
/** Status PVT per fase untuk satu peserta-sesi: hasil impor file (sesi) dan hasil halaman PVT pada shift sesi itu (DEC-27). */
function pvtStatusFor(ctx, sessionParticipantId) {
  const sp = ctx.db.prepare(`SELECT sp.subject_id, s.shift_id FROM session_participants sp JOIN sessions s ON s.session_id = sp.session_id
      WHERE sp.session_participant_id = ?`).get(sessionParticipantId) || {};
  const rows = ctx.db.prepare(`SELECT phase, status, pvt_run_id, flags_json, validation_status, median_rt_ms, lapses, performance_score FROM pvt_results
      WHERE session_participant_id = ? OR (shift_id IS NOT NULL AND shift_id = ? AND subject_id = ?) ORDER BY received_at_utc`)
    .all(sessionParticipantId, sp.shift_id || null, sp.subject_id || null);
  const out = {};
  for (const phase of PHASES) {
    const forPhase = rows.filter((r) => r.phase === phase);
    const completed = forPhase.find((r) => r.status === 'COMPLETED');
    const latest = completed || forPhase[forPhase.length - 1];
    out[phase] = latest
      ? { state: completed ? 'DITERIMA' : latest.status, attempts: forPhase.length, pvt_run_id: latest.pvt_run_id,
        validation_status: latest.validation_status, flags: JSON.parse(latest.flags_json),
        median_rt_ms: latest.median_rt_ms, lapses: latest.lapses, performance_score: latest.performance_score }
      : { state: 'BELUM ADA DATA', attempts: 0 };
  }
  return out;
}

module.exports = { SCHEMA_VERSION, validatePvtPayload, importPvtResult, importPvtItems, parsePvtFile, pvtStatusFor };
