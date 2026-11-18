'use strict';

/**
 * Sistem PVT (DEC-27, SUPERSEDES DEC-21 sebagian): tes Psychomotor Vigilance di server yang sama tetapi terpisah dari
 * kuesioner (halaman /pvt/, rute /api/pvt/*, token perangkat sendiri). Kuesioner tidak bergantung pada modul ini.
 *
 * Pembagian kerja:
 *  - Browser mengukur waktu reaksi dengan clock monotonic (performance.now) dan mengirim data per trial.
 *  - Server MENGHITUNG ULANG klasifikasi trial (VALID/LAPSE/FALSE_START/TIMEOUT) dan ringkasan dari protokol yang sama,
 *    sehingga hasil konsisten walau klien keliru. Waktu terima server adalah sumber kebenaran; jam perangkat hanya metadata.
 *  - Peserta memilih SHIFT lalu ATC (DEC-30). PRE hanya selama shift belum dimulai, POST hanya setelah shift diakhiri.
 *  - Hasil disimpan di pvt_results/pvt_trials (shift_id + subject_id) dan TIDAK dipakai untuk keputusan kelayakan bertugas.
 */

const { transaction } = require('../db');
const crypto = require('node:crypto');
const { AppError, newId, newToken, sha256, iso, parseIso, isIsoUtc, canonicalJson, safeEqual } = require('../util');
const { audit } = require('./audit');

const RUN_ID = /^[A-Za-z0-9._:-]{8,128}$/;
const OUTCOMES = new Set(['VALID', 'LAPSE', 'FALSE_START', 'TIMEOUT']);
const MAX_TRIALS = 1000;
const DURATION_TOLERANCE_S = 5;

/**
 * Protokol PVT-B (DEC-29), mengikuti Basner, Mollicone & Dinges (2011) Acta Astronautica 69:949–959:
 *  - durasi 3 menit;
 *  - ISI acak 1–4 dtk TERMASUK 1 dtk tampilan RT (umpan balik), jadi setelah umpan balik jedanya 0–3 dtk;
 *  - respons valid bila RT ≥ 100 ms; respons tanpa stimulus atau RT < 100 ms = false start;
 *  - lapse bila RT ≥ 355 ms; tidak merespons 30 dtk = lapse dengan RT 30 dtk.
 * Durasi lain hanya di MODE UJI (protokol diberi label -TEST). Versi 1.0.0 (3 menit, ISI 2–10 dtk, lapse 500 ms) tidak dipakai lagi.
 */
function protocol(ctx) {
  const testDuration = ctx.config.testMode ? ctx.config.pvtTestDurationS : null;
  return {
    name: testDuration ? 'pvt-b-web-TEST' : 'pvt-b-web',
    version: '2.0.0',
    reference: 'Basner M, Mollicone D, Dinges DF (2011) Acta Astronautica 69:949-959 (PVT-B)',
    duration_s: testDuration || 180,
    isi_ms: { min: 1000, max: 4000, distribution: 'uniform', includes_feedback: true },
    feedback_ms: 1000,
    lapse_threshold_ms: 355,
    false_start_threshold_ms: 100,
    timeout_ms: 30000,
    timeout_counts_as_lapse: true,
    simulation_duration_s: testDuration || 30,
    test_mode: Boolean(testDuration)
  };
}

// ---------- Akses PVT dengan kode (DEC-28): perangkat bebas, banyak perangkat bersamaan ----------

// Tanpa huruf yang mudah tertukar (I, L, O, U); masukan pengguna dinormalkan (O→0, I/L→1).
const CODE_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
const CODE_LENGTH = 6;

function newAccessCode() {
  let code = '';
  for (let i = 0; i < CODE_LENGTH; i += 1) {
    code += CODE_ALPHABET[crypto.randomInt(CODE_ALPHABET.length)];
  }
  return code;
}

function normalizeCode(input) {
  return typeof input === 'string'
    ? input.toUpperCase().replace(/[\s-]/g, '').replace(/O/g, '0').replace(/[IL]/g, '1')
    : '';
}

function activeCode(ctx) {
  const now = ctx.clock.now();
  const row = ctx.db.prepare('SELECT * FROM pvt_access_codes WHERE revoked_at_utc IS NULL ORDER BY created_at_utc DESC LIMIT 1').get();
  return row && parseIso(row.expires_at_utc) > now ? row : null;
}

/** Buat kode baru. Kode lama dan SEMUA perangkat yang masuk dengannya dicabut. */
function rotateAccessCode(ctx) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    ctx.db.prepare('UPDATE pvt_access_codes SET revoked_at_utc = ? WHERE revoked_at_utc IS NULL').run(iso(now));
    const revokedDevices = ctx.db.prepare("UPDATE device_tokens SET revoked_at_utc = ? WHERE kind = 'PVT' AND revoked_at_utc IS NULL")
      .run(iso(now)).changes;
    const codeId = newId('PC', 8);
    const expires = iso(now + ctx.config.stationTokenTtlMs);
    ctx.db.prepare('INSERT INTO pvt_access_codes (code_id, code, created_at_utc, expires_at_utc) VALUES (?, ?, ?, ?)')
      .run(codeId, newAccessCode(), iso(now), expires);
    audit(ctx, { actor: 'researcher', type: 'pvt_access_code_rotated', detail: { code_id: codeId, expires_at_utc: expires, revoked_devices: revokedDevices } });
    return accessStatus(ctx);
  });
}

/** Untuk dashboard peneliti: kode yang berlaku dan jumlah perangkat yang masuk dengannya. */
function accessStatus(ctx) {
  const now = ctx.clock.now();
  const code = activeCode(ctx);
  const devices = code
    ? ctx.db.prepare("SELECT last_seen_at_utc FROM device_tokens WHERE kind = 'PVT' AND access_code_id = ? AND revoked_at_utc IS NULL").all(code.code_id)
    : [];
  const expired = !code && Boolean(ctx.db.prepare('SELECT 1 FROM pvt_access_codes WHERE revoked_at_utc IS NULL').get());
  return {
    code: code ? code.code : null,
    created_at_utc: code ? code.created_at_utc : null,
    expires_at_utc: code ? code.expires_at_utc : null,
    expired,
    devices: devices.length,
    devices_online: devices.filter((d) => d.last_seen_at_utc && now - parseIso(d.last_seen_at_utc) <= ctx.config.onlineWindowMs).length
  };
}

/** Perangkat memasukkan kode → mendapat token perangkat sendiri (berlaku sampai kode diganti/kedaluwarsa). */
function openDeviceSession(ctx, codeInput, { onFailure } = {}) {
  const code = activeCode(ctx);
  if (!code || !safeEqual(normalizeCode(codeInput), code.code)) {
    if (onFailure) {
      onFailure();                                      // dihitung oleh pembatas percobaan login per IP
    }
    throw new AppError(401, 'invalid_code', 'Kode PVT salah, sudah diganti, atau belum dibuat. Minta kode terbaru kepada peneliti.');
  }
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const token = newToken();
    ctx.db.prepare(`INSERT INTO device_tokens (token_hash, kind, created_at_utc, expires_at_utc, access_code_id, last_seen_at_utc)
        VALUES (?, 'PVT', ?, ?, ?, ?)`).run(sha256(token), iso(now), code.expires_at_utc, code.code_id, iso(now));
    audit(ctx, { actor: 'participant', type: 'pvt_device_opened', detail: { code_id: code.code_id } });
    return { token, expires_at_utc: code.expires_at_utc };
  });
}

function resolveDeviceToken(ctx, token) {
  if (typeof token !== 'string' || token.length < 20 || token.length > 100) {
    return null;
  }
  const now = ctx.clock.now();
  const hash = sha256(token);
  const row = ctx.db.prepare(`SELECT t.*, c.revoked_at_utc AS code_revoked, c.expires_at_utc AS code_expires FROM device_tokens t
      JOIN pvt_access_codes c ON c.code_id = t.access_code_id WHERE t.token_hash = ? AND t.kind = 'PVT'`).get(hash);
  if (!row || row.revoked_at_utc || row.code_revoked || parseIso(row.expires_at_utc) <= now || parseIso(row.code_expires) <= now) {
    return null;
  }
  ctx.db.prepare('UPDATE device_tokens SET last_seen_at_utc = ? WHERE token_hash = ?').run(iso(now), hash);
  return { kind: 'pvt_device' };
}

// ---------- Shift dan ATC terdaftar (DEC-30): peserta memilih shift, lalu ATC; PRE/POST mengikuti status shift ----------

const SHIFT_STATUS_TEXT = { PLANNED: 'belum dimulai', ACTIVE: 'sedang berjalan', CLOSED: 'sudah selesai' };
const MAX_CLOSED_SHIFTS = 20;

function shiftView(sh) {
  return { shift_id: sh.shift_id, label: sh.label, status: sh.status, scheduled_start_at_utc: sh.scheduled_start_at_utc,
    started_at_utc: sh.started_at_utc, ended_at_utc: sh.ended_at_utc, test_mode: Boolean(sh.test_mode) };
}

/** Halaman awal PVT: shift terdaftar. Belum dimulai/berjalan lebih dulu (jadwal terdekat), lalu yang selesai (terbaru). */
function listShifts(ctx) {
  const open = ctx.db.prepare(`SELECT * FROM shifts WHERE status IN ('PLANNED', 'ACTIVE')
      ORDER BY status = 'PLANNED', scheduled_start_at_utc IS NULL, scheduled_start_at_utc, created_at_utc`).all();
  const closed = ctx.db.prepare(`SELECT * FROM shifts WHERE status = 'CLOSED' ORDER BY ended_at_utc DESC LIMIT ${MAX_CLOSED_SHIFTS}`).all();
  return [...open, ...closed].map(shiftView);
}

function requireShift(ctx, shiftId) {
  const shift = typeof shiftId === 'string' ? ctx.db.prepare('SELECT * FROM shifts WHERE shift_id = ?').get(shiftId) : null;
  if (!shift) {
    throw new AppError(404, 'shift_not_found', 'Shift tidak ditemukan');
  }
  return shift;
}

/**
 * ATC terdaftar pada shift:
 *  - shift belum dimulai: peserta yang sedang ditaruh di tablet (merekalah yang akan menjadi peserta saat shift dimulai);
 *  - shift berjalan/selesai: peserta sesi-sesi shift itu.
 */
function registeredSubjects(ctx, shift) {
  const rows = shift.status === 'PLANNED'
    ? ctx.db.prepare(`SELECT s.subject_id, s.note, t.tablet_code FROM tablets t JOIN subjects s ON s.subject_id = t.subject_id`).all()
    : ctx.db.prepare(`SELECT DISTINCT s.subject_id, s.note, NULL AS tablet_code FROM session_participants sp
        JOIN sessions se ON se.session_id = sp.session_id JOIN subjects s ON s.subject_id = sp.subject_id WHERE se.shift_id = ?`).all(shift.shift_id);
  const done = ctx.db.prepare(`SELECT subject_id, phase FROM pvt_results WHERE shift_id = ? AND status = 'COMPLETED'`).all(shift.shift_id);
  return rows
    .map((r) => ({ subject_id: r.subject_id, display_name: r.note || r.subject_id, tablet_code: r.tablet_code,
      pre_done: done.some((d) => d.subject_id === r.subject_id && d.phase === 'PRE'),
      post_done: done.some((d) => d.subject_id === r.subject_id && d.phase === 'POST') }))
    .sort((a, b) => a.display_name.localeCompare(b.display_name, 'id', { sensitivity: 'base' }));
}

function shiftSubjects(ctx, shiftId) {
  const shift = requireShift(ctx, shiftId);
  return { shift: shiftView(shift), subjects: registeredSubjects(ctx, shift) };
}

function requireRegistered(ctx, shift, subjectId) {
  const subject = registeredSubjects(ctx, shift).find((s) => s.subject_id === subjectId);
  if (!subject) {
    throw new AppError(404, 'subject_not_in_shift', 'ATC ini tidak terdaftar pada shift tersebut');
  }
  return subject;
}

/** PRE hanya selama shift BELUM dimulai; POST hanya setelah shift DIAKHIRI; masing-masing sekali (COMPLETED). */
function phaseInfo(ctx, shift, subject, phase) {
  const done = phase === 'PRE' ? subject.pre_done : subject.post_done;
  const open = phase === 'PRE' ? shift.status === 'PLANNED' : shift.status === 'CLOSED';
  let reason = null;
  if (done) {
    reason = `Sudah dikerjakan untuk shift "${shift.label}".`;
  } else if (!open) {
    reason = phase === 'PRE'
      ? `Shift ${SHIFT_STATUS_TEXT[shift.status]}. PVT sebelum shift hanya bisa dikerjakan sebelum shift dimulai.`
      : `Shift ${SHIFT_STATUS_TEXT[shift.status]}. PVT sesudah shift bisa dikerjakan setelah shift diakhiri.`;
  }
  return { available: open && !done, done, reason };
}

function subjectOverview(ctx, shiftId, subjectId) {
  const shift = requireShift(ctx, shiftId);
  const subject = requireRegistered(ctx, shift, subjectId);
  return {
    shift: shiftView(shift),
    subject: { subject_id: subject.subject_id, display_name: subject.display_name },
    PRE: phaseInfo(ctx, shift, subject, 'PRE'),
    POST: phaseInfo(ctx, shift, subject, 'POST'),
    protocol: protocol(ctx)
  };
}

// ---------- Simpan hasil ----------

/** Klasifikasi resmi dihitung di server dari rt_ms dan protokol. */
function classify(trial, proto) {
  if (trial.stimulus_onset_ms === null) {
    return 'FALSE_START';                           // menekan sebelum stimulus muncul
  }
  if (trial.rt_ms === null) {
    return 'TIMEOUT';
  }
  if (trial.rt_ms < proto.false_start_threshold_ms) {
    return 'FALSE_START';
  }
  return trial.rt_ms >= proto.lapse_threshold_ms ? 'LAPSE' : 'VALID';
}

const numOrNull = (v, min, max) => v === null || (typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max);

function validate(body) {
  const errors = [];
  const req = (cond, msg) => {
    if (!cond) {
      errors.push(msg);
    }
  };
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    return ['body harus objek JSON'];
  }
  req(typeof body.pvt_run_id === 'string' && RUN_ID.test(body.pvt_run_id), 'pvt_run_id tidak valid');
  req(typeof body.subject_id === 'string', 'subject_id wajib');
  req(typeof body.shift_id === 'string', 'shift_id wajib');
  req(body.phase === 'PRE' || body.phase === 'POST', 'phase harus PRE atau POST');
  req(body.status === 'COMPLETED' || body.status === 'ABORTED', 'status harus COMPLETED atau ABORTED');
  req(isIsoUtc(body.test_started_at_utc), 'test_started_at_utc harus ISO 8601 UTC');
  req(isIsoUtc(body.test_ended_at_utc), 'test_ended_at_utc harus ISO 8601 UTC');
  req(numOrNull(body.elapsed_ms, 0, 3600 * 1000) && body.elapsed_ms !== null, 'elapsed_ms wajib (0..3600000)');
  req(body.device === undefined || (body.device && typeof body.device === 'object' && !Array.isArray(body.device)
    && JSON.stringify(body.device).length <= 2000), 'device harus objek kecil');
  if (!Array.isArray(body.trials) || body.trials.length > MAX_TRIALS) {
    errors.push(`trials harus array maks. ${MAX_TRIALS}`);
    return errors;
  }
  body.trials.forEach((t, i) => {
    const ok = t && typeof t === 'object' && Number.isInteger(t.index) && t.index === i + 1
      && numOrNull(t.stimulus_onset_ms, 0, 3600 * 1000) && numOrNull(t.response_ms, 0, 3600 * 1000) && numOrNull(t.rt_ms, -1000, 60000)
      && (t.outcome === undefined || OUTCOMES.has(t.outcome));
    if (!ok) {
      errors.push(`trials[${i}] tidak valid (index harus berurutan mulai 1; angka dalam ms; outcome ${[...OUTCOMES].join('/')})`);
    }
  });
  return errors.slice(0, 20);
}

/**
 * Ringkasan PVT-B (Basner dkk. 2011):
 *  - stimulus valid = respons RT ≥ 100 ms (VALID/LAPSE) atau tidak merespons (TIMEOUT);
 *  - TIMEOUT dihitung lapse dengan RT = timeout (30 dtk) pada semua metrik RT;
 *  - mean 1/RT dan slowest 10% 1/RT dalam satuan 1/detik; fastest 10% RT dalam ms;
 *  - performance score = 100% × (1 − (lapses + false starts) / (stimulus valid + false starts)).
 */
function summarize(trials, proto) {
  const rts = trials.filter((t) => t.outcome === 'VALID' || t.outcome === 'LAPSE' || t.outcome === 'TIMEOUT')
    .map((t) => (t.outcome === 'TIMEOUT' ? proto.timeout_ms : t.rt_ms)).sort((a, b) => a - b);
  const countOf = (o) => trials.filter((t) => t.outcome === o).length;
  const r1 = (v) => (v === null ? null : Math.round(v * 10) / 10);
  const r3 = (v) => (v === null ? null : Math.round(v * 1000) / 1000);
  const meanOf = (list) => (list.length === 0 ? null : list.reduce((a, b) => a + b, 0) / list.length);
  const tenth = Math.max(1, Math.round(rts.length * 0.1));
  const median = rts.length === 0 ? null
    : (rts.length % 2 ? rts[(rts.length - 1) / 2] : (rts[rts.length / 2 - 1] + rts[rts.length / 2]) / 2);
  const falseStarts = countOf('FALSE_START');
  const timeouts = countOf('TIMEOUT');
  const lapses = countOf('LAPSE') + timeouts;
  const denominator = rts.length + falseStarts;
  return {
    n_trials: trials.length,
    n_valid: countOf('VALID'),
    median_rt_ms: r1(median),
    mean_rt_ms: r1(meanOf(rts)),
    mean_inv_rt: rts.length ? r3(meanOf(rts.map((rt) => 1000 / rt))) : null,
    slowest10_inv_rt: rts.length ? r3(meanOf(rts.slice(-tenth).map((rt) => 1000 / rt))) : null,
    fastest10_rt_ms: rts.length ? r1(meanOf(rts.slice(0, tenth))) : null,
    lapses,
    false_starts: falseStarts,
    timeouts,
    performance_score: denominator === 0 ? null : r1(100 * (1 - (lapses + falseStarts) / denominator))
  };
}

function recordResult(ctx, body) {
  const errors = validate(body);
  if (errors.length > 0) {
    throw new AppError(400, 'invalid_input', 'Data hasil PVT tidak valid', errors);
  }
  const now = ctx.clock.now();
  const proto = protocol(ctx);
  return transaction(ctx.db, () => {
    const hash = sha256(canonicalJson(body));
    const existing = ctx.db.prepare('SELECT * FROM pvt_results WHERE pvt_run_id = ?').get(body.pvt_run_id);
    if (existing) {
      if (existing.payload_sha256 === hash) {
        return { outcome: 'duplicate', result: publicResult(existing) };          // kirim ulang identik (retry jaringan)
      }
      throw new AppError(409, 'pvt_run_id_conflict', 'pvt_run_id sudah dipakai dengan isi berbeda');
    }
    const target = requireShift(ctx, body.shift_id);
    requireRegistered(ctx, target, body.subject_id);
    // PRE hanya sebelum shift dimulai. Tes yang dimulai sebelum shift lalu disimpan sesaat setelah shift dimulai tetap diterima
    // (dengan flag) agar data tidak hilang. POST hanya setelah shift diakhiri.
    const graceMs = (proto.duration_s + proto.timeout_ms / 1000 + 120) * 1000;
    const preLate = body.phase === 'PRE' && target.status === 'ACTIVE' && now - parseIso(target.started_at_utc) <= graceMs;
    if (body.phase === 'PRE' && target.status !== 'PLANNED' && !preLate) {
      throw new AppError(409, 'pvt_phase_closed', 'PVT sebelum shift hanya bisa dikerjakan sebelum shift dimulai.');
    }
    if (body.phase === 'POST' && target.status !== 'CLOSED') {
      throw new AppError(409, 'pvt_phase_not_open', 'PVT sesudah shift bisa dikerjakan setelah shift diakhiri.');
    }
    if (body.status === 'COMPLETED') {
      const done = ctx.db.prepare(`SELECT pvt_run_id FROM pvt_results WHERE shift_id = ? AND subject_id = ? AND phase = ? AND status = 'COMPLETED'`)
        .get(body.shift_id, body.subject_id, body.phase);
      if (done) {
        throw new AppError(409, 'completed_exists', `PVT ${body.phase} untuk shift ini sudah tersimpan.`);
      }
    }
    const trials = body.trials.map((t) => ({ ...t, client_outcome: t.outcome ?? null, outcome: classify(t, proto) }));
    const summary = summarize(trials, proto);
    const durationS = body.elapsed_ms / 1000;
    const flags = [];
    if (preLate) {
      flags.push('pre_after_shift_start');
    }
    // Tes berhenti pada durasi; stimulus terakhir boleh menunggu respons sampai timeout (30 dtk).
    if (body.status === 'COMPLETED' && (durationS < proto.duration_s - DURATION_TOLERANCE_S
      || durationS > proto.duration_s + proto.timeout_ms / 1000 + DURATION_TOLERANCE_S)) {
      flags.push('duration_mismatch');
    }
    if (trials.some((t) => t.client_outcome !== null && t.client_outcome !== t.outcome)) {
      flags.push('outcome_recomputed');
    }
    const payload = { ...body, protocol: proto, summary, server_received_at_utc: iso(now) };
    const pvtResultId = newId('PV', 10);
    ctx.db.prepare(`INSERT INTO pvt_results (pvt_result_id, pvt_run_id, source_system, shift_id, session_id, subject_id,
        session_participant_id, phase, status, test_started_at_utc, test_ended_at_utc, duration_s, protocol_name, protocol_version,
        validation_status, n_trials, median_rt_ms, mean_rt_ms, lapses, false_starts, flags_json, payload_sha256, payload_json,
        received_at_utc, received_via, source_file, mean_inv_rt, slowest10_inv_rt, fastest10_rt_ms, timeouts, performance_score)
        VALUES (?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?, ?, ?, ?, ?, 'UNVALIDATED', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pvt_web', NULL, ?, ?, ?, ?, ?)`)
      .run(pvtResultId, body.pvt_run_id, `${proto.name}@${proto.version}`, target.shift_id, body.subject_id, body.phase,
        body.status === 'COMPLETED' ? 'COMPLETED' : 'ABORTED', body.test_started_at_utc, body.test_ended_at_utc,
        Math.round(durationS * 10) / 10, proto.name, proto.version, summary.n_trials, summary.median_rt_ms, summary.mean_rt_ms,
        summary.lapses, summary.false_starts, JSON.stringify(flags), hash, JSON.stringify(payload), iso(now),
        summary.mean_inv_rt, summary.slowest10_inv_rt, summary.fastest10_rt_ms, summary.timeouts, summary.performance_score);
    const insertTrial = ctx.db.prepare(`INSERT INTO pvt_trials (pvt_result_id, trial_index, stimulus_onset_ms, response_ms, rt_ms, outcome)
        VALUES (?, ?, ?, ?, ?, ?)`);
    for (const t of trials) {
      insertTrial.run(pvtResultId, t.index, t.stimulus_onset_ms, t.response_ms, t.rt_ms, t.outcome);
    }
    audit(ctx, { actor: 'participant', type: 'pvt_result_recorded', entityId: pvtResultId,
      detail: { shift_id: target.shift_id, subject_id: body.subject_id, phase: body.phase, status: body.status, pvt_run_id: body.pvt_run_id,
        flags, summary } });
    return { outcome: 'created', result: publicResult(ctx.db.prepare('SELECT * FROM pvt_results WHERE pvt_result_id = ?').get(pvtResultId)) };
  });
}

function publicResult(r) {
  return { pvt_result_id: r.pvt_result_id, pvt_run_id: r.pvt_run_id, shift_id: r.shift_id, subject_id: r.subject_id, phase: r.phase,
    status: r.status, duration_s: r.duration_s, n_trials: r.n_trials, median_rt_ms: r.median_rt_ms, mean_rt_ms: r.mean_rt_ms,
    lapses: r.lapses, false_starts: r.false_starts, timeouts: r.timeouts, mean_inv_rt: r.mean_inv_rt, slowest10_inv_rt: r.slowest10_inv_rt,
    fastest10_rt_ms: r.fastest10_rt_ms, performance_score: r.performance_score, protocol_name: r.protocol_name,
    protocol_version: r.protocol_version, flags: JSON.parse(r.flags_json), received_at_utc: r.received_at_utc };
}

module.exports = { protocol, rotateAccessCode, accessStatus, openDeviceSession, normalizeCode, resolveDeviceToken,
  listShifts, shiftSubjects, subjectOverview, recordResult, classify, summarize };
