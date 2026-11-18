'use strict';

/**
 * Shift (DEC-27): satu shift berisi tepat DUA sesi berurutan. Waktu mulai shift hanyalah JADWAL; shift dimulai saat
 * peneliti menekan "Mulai shift" (sesi 1 dimulai dari isi tablet). Sesi 2 dimulai manual oleh peneliti setelah
 * memastikan operator sudah bertukar tempat. Shift berakhir otomatis saat sesi 2 ditutup (sessions.closeSession),
 * atau lebih awal lewat "Akhiri shift".
 */

const { transaction } = require('../db');
const { AppError, newId, iso, isIsoUtc, cleanShortText } = require('../util');
const { audit } = require('./audit');
const sessions = require('./sessions');
const tablets = require('./tablets');

const SESSIONS_PER_SHIFT = 2;

function getShift(ctx, shiftId) {
  return ctx.db.prepare('SELECT * FROM shifts WHERE shift_id = ?').get(shiftId) || null;
}

function requireShift(ctx, shiftId) {
  const shift = typeof shiftId === 'string' ? getShift(ctx, shiftId) : null;
  if (!shift) {
    throw new AppError(404, 'shift_not_found', 'Shift tidak ditemukan');
  }
  return shift;
}

function shiftSessions(ctx, shiftId) {
  return ctx.db.prepare('SELECT * FROM sessions WHERE shift_id = ? ORDER BY shift_seq').all(shiftId);
}

function createShift(ctx, { label, scheduled_start_at_utc: scheduled, session_duration_minutes: durationMinutes, intervals } = {}) {
  const cleanLabel = cleanShortText(label, { field: 'label', max: 48, required: true });
  if (scheduled !== undefined && scheduled !== null && scheduled !== '' && !isIsoUtc(scheduled)) {
    throw new AppError(400, 'invalid_input', 'scheduled_start_at_utc harus ISO 8601 UTC');
  }
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    let shiftId = newId('SH', 8);
    while (getShift(ctx, shiftId)) {
      shiftId = newId('SH', 8);
    }
    // Sesi dibuat dulu supaya validasi durasi/interval memakai aturan sesi yang sama; baris shift menyusul di transaksi ini.
    ctx.db.prepare(`INSERT INTO shifts (shift_id, label, scheduled_start_at_utc, session_duration_ms, status, created_at_utc)
        VALUES (?, ?, ?, 1, 'PLANNED', ?)`).run(shiftId, cleanLabel, scheduled || null, iso(now));
    const created = [];
    for (let seq = 1; seq <= SESSIONS_PER_SHIFT; seq += 1) {
      const s = sessions.createSession(ctx, { label: `${cleanLabel} - Sesi ${seq}`, intervals, duration_minutes: durationMinutes,
        shift_code: shiftId, shift_seq: seq, shift_sessions: SESSIONS_PER_SHIFT });
      ctx.db.prepare('UPDATE sessions SET shift_id = ? WHERE session_id = ?').run(shiftId, s.session_id);
      created.push(s);
    }
    ctx.db.prepare('UPDATE shifts SET session_duration_ms = ?, test_mode = ? WHERE shift_id = ?')
      .run(created[0].duration_ms, created[0].test_mode, shiftId);
    audit(ctx, { actor: 'researcher', type: 'shift_created', entityId: shiftId,
      detail: { label: cleanLabel, scheduled_start_at_utc: scheduled || null, session_ids: created.map((s) => s.session_id),
        session_duration_ms: created[0].duration_ms, test_mode: Boolean(created[0].test_mode) } });
    return describeShift(ctx, getShift(ctx, shiftId));
  });
}

/** Mulai shift = mulai sesi 1 (peserta diambil dari tablet; ditolak bila ada tablet kosong). */
function startShift(ctx, shiftId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const shift = requireShift(ctx, shiftId);
    if (shift.status !== 'PLANNED') {
      throw new AppError(409, 'invalid_transition', `Shift berstatus ${shift.status}, tidak dapat dimulai`);
    }
    const other = ctx.db.prepare("SELECT shift_id, label FROM shifts WHERE status = 'ACTIVE'").get();
    if (other) {
      throw new AppError(409, 'shift_active_exists', `Shift "${other.label}" masih berjalan. Akhiri shift itu dulu.`, other);
    }
    const first = shiftSessions(ctx, shiftId)[0];
    ctx.db.prepare("UPDATE shifts SET status = 'ACTIVE', started_at_utc = ? WHERE shift_id = ?").run(iso(now), shiftId);
    sessions.startSession(ctx, first.session_id);          // gagal (mis. tablet kosong) → seluruh transaksi dibatalkan
    audit(ctx, { actor: 'researcher', type: 'shift_started', entityId: shiftId,
      detail: { session_id: first.session_id, scheduled_start_at_utc: shift.scheduled_start_at_utc,
        start_delay_ms: shift.scheduled_start_at_utc ? now - Date.parse(shift.scheduled_start_at_utc) : null } });
    return describeShift(ctx, getShift(ctx, shiftId));
  });
}

/** Mulai sesi berikutnya (sesi 2). Manual: peneliti memastikan operator sudah bertukar tempat lebih dulu. */
function startNextSession(ctx, shiftId) {
  return transaction(ctx.db, () => {
    const shift = requireShift(ctx, shiftId);
    if (shift.status !== 'ACTIVE') {
      throw new AppError(409, 'shift_not_active', 'Shift belum dimulai atau sudah berakhir');
    }
    const list = shiftSessions(ctx, shiftId);
    if (list.some((s) => s.status === 'ACTIVE')) {
      throw new AppError(409, 'session_running', 'Sesi sebelumnya masih berjalan. Tunggu sampai selesai atau akhiri sesinya.');
    }
    const next = list.find((s) => s.status === 'DRAFT');
    if (!next) {
      throw new AppError(409, 'no_more_sessions', 'Semua sesi dalam shift ini sudah dijalankan');
    }
    sessions.startSession(ctx, next.session_id);
    return describeShift(ctx, getShift(ctx, shiftId));
  });
}

/** Akhiri shift lebih awal: sesi yang berjalan ditutup, sesi yang belum dimulai tidak dijalankan, tablet dikosongkan. */
function endShift(ctx, shiftId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const shift = requireShift(ctx, shiftId);
    if (shift.status !== 'ACTIVE') {
      throw new AppError(409, 'invalid_transition', `Shift berstatus ${shift.status}, tidak dapat diakhiri`);
    }
    const list = shiftSessions(ctx, shiftId);
    const running = list.find((s) => s.status === 'ACTIVE');
    if (running) {
      sessions.closeSession(ctx, running, now, { reason: 'researcher', actor: 'researcher' });
    }
    // closeSession pada sesi terakhir sudah menutup shift; pastikan tertutup juga bila diakhiri lebih awal.
    if (getShift(ctx, shiftId).status === 'ACTIVE') {
      ctx.db.prepare("UPDATE shifts SET status = 'CLOSED', ended_at_utc = ?, end_reason = 'researcher' WHERE shift_id = ?")
        .run(iso(now), shiftId);
      const subjectIds = ctx.db.prepare(`SELECT DISTINCT sp.subject_id FROM session_participants sp JOIN sessions s
          ON s.session_id = sp.session_id WHERE s.shift_id = ?`).all(shiftId).map((r) => r.subject_id);
      tablets.clearTablets(ctx, { subjectIds, actor: 'system', reason: 'shift_ended' });
    }
    audit(ctx, { actor: 'researcher', type: 'shift_ended', entityId: shiftId,
      detail: { reason: 'researcher', sessions_not_run: list.filter((s) => s.status === 'DRAFT').map((s) => s.session_id) } });
    return describeShift(ctx, getShift(ctx, shiftId));
  });
}

function describeShift(ctx, shift) {
  const list = shiftSessions(ctx, shift.shift_id);
  const participants = ctx.db.prepare(`SELECT DISTINCT sp.subject_id FROM session_participants sp JOIN sessions s
      ON s.session_id = sp.session_id WHERE s.shift_id = ? ORDER BY sp.subject_id`).all(shift.shift_id).map((r) => r.subject_id);
  const pvt = ctx.db.prepare(`SELECT subject_id, phase, status FROM pvt_results WHERE shift_id = ? ORDER BY received_at_utc`)
    .all(shift.shift_id);
  return {
    ...shift,
    test_mode: Boolean(shift.test_mode),
    sessions: list.map((s) => ({ session_id: s.session_id, label: s.label, shift_seq: s.shift_seq, status: s.status,
      started_at_utc: s.started_at_utc, ended_at_utc: s.ended_at_utc, planned_end_at_utc: s.planned_end_at_utc,
      end_reason: s.end_reason, duration_ms: s.duration_ms })),
    participants,
    pvt_completed: pvt.filter((r) => r.status === 'COMPLETED').map((r) => ({ subject_id: r.subject_id, phase: r.phase }))
  };
}

function listShifts(ctx) {
  return ctx.db.prepare(`SELECT * FROM shifts ORDER BY CASE status WHEN 'ACTIVE' THEN 0 WHEN 'PLANNED' THEN 1 ELSE 2 END,
      COALESCE(scheduled_start_at_utc, created_at_utc) DESC`).all().map((s) => describeShift(ctx, s));
}

module.exports = { SESSIONS_PER_SHIFT, createShift, startShift, startNextSession, endShift, listShifts, getShift, requireShift,
  shiftSessions, describeShift };
