'use strict';

const { transaction } = require('../db');
const { AppError, newId, newToken, sha256, iso, parseIso, cleanShortText } = require('../util');
const { PROTOCOL_DEFAULTS, SESSION_DURATION } = require('../config');
const { audit } = require('./audit');
const recordings = require('./recordings');
const tablets = require('./tablets');

const SLOT_CODE = /^[A-Z0-9][A-Z0-9-]{1,15}$/;
// Kode shift sengaja dibatasi huruf besar/angka/tanda hubung agar tidak dipakai untuk menulis nama orang.
const SHIFT_CODE = /^[A-Z0-9][A-Z0-9-]{0,19}$/;

// ---------- Subjects (identitas anonim permanen, DEC-20) ----------

function createSubject(ctx, { note } = {}) {
  const cleanNote = cleanShortText(note, { field: 'note', max: 80 });
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const subjectId = uniqueId(ctx, 'SUB', 6, 'SELECT 1 FROM subjects WHERE subject_id = ?');
    ctx.db.prepare('INSERT INTO subjects (subject_id, created_at_utc, note) VALUES (?, ?, ?)')
      .run(subjectId, iso(now), cleanNote);
    audit(ctx, { actor: 'researcher', type: 'subject_created', entityId: subjectId, detail: { note: cleanNote } });
    return getSubject(ctx, subjectId);
  });
}

function getSubject(ctx, subjectId) {
  return ctx.db.prepare('SELECT * FROM subjects WHERE subject_id = ?').get(subjectId) || null;
}

function listSubjects(ctx) {
  return ctx.db.prepare(`SELECT s.*, (SELECT COUNT(*) FROM session_participants sp WHERE sp.subject_id = s.subject_id)
      AS session_count,
      (SELECT tablet_code FROM tablets WHERE subject_id = s.subject_id) AS tablet_code FROM subjects s ORDER BY created_at_utc`).all();
}

// ---------- Sessions ----------

function createSession(ctx, { label, intervals, duration_minutes: durationMinutes, shift_code: shiftCode,
  shift_seq: shiftSeq, shift_sessions: shiftSessions } = {}) {
  const cleanLabel = cleanShortText(label, { field: 'label', max: 60, required: true });
  const resolved = resolveIntervals(ctx, intervals);
  const durationMs = resolveDuration(ctx, durationMinutes, intervals);
  const shift = resolveShift(shiftCode, shiftSeq, shiftSessions);
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const sessionId = uniqueId(ctx, 'S', 8, 'SELECT 1 FROM sessions WHERE session_id = ?');
    ctx.db.prepare(`INSERT INTO sessions (session_id, label, status, period_ms, reminder_interval_ms,
        close_grace_ms, defer_reminder_ms, test_mode, created_at_utc, duration_ms, shift_code, shift_seq, shift_sessions)
        VALUES (?, ?, 'DRAFT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`)
      .run(sessionId, cleanLabel, resolved.periodMs, resolved.reminderIntervalMs, resolved.closeGraceMs,
        resolved.deferReminderMs, resolved.testMode ? 1 : 0, iso(now), durationMs, shift.code, shift.seq, shift.total);
    audit(ctx, { actor: 'researcher', type: 'session_created', sessionId,
      detail: { label: cleanLabel, ...resolved, durationMs, shift_code: shift.code, shift_seq: shift.seq, shift_sessions: shift.total } });
    return getSession(ctx, sessionId);
  });
}

/**
 * DEC-23: durasi sesi dalam menit (default 60). Bukan interval protokol, jadi boleh diatur tanpa MODE UJI.
 * Di MODE UJI boleh intervals.session_duration_seconds agar penutupan otomatis dapat diuji cepat.
 */
function resolveDuration(ctx, durationMinutes, intervals) {
  if (intervals && intervals.session_duration_seconds !== undefined) {
    if (!ctx.config.testMode) {
      throw new AppError(403, 'test_mode_disabled', 'session_duration_seconds hanya boleh dipakai dalam MODE UJI');
    }
    return secondsToMs(intervals.session_duration_seconds, 'session_duration_seconds', 5);
  }
  if (durationMinutes === undefined || durationMinutes === null || durationMinutes === '') {
    return SESSION_DURATION.defaultMinutes * 60 * 1000;
  }
  const { minMinutes, maxMinutes } = SESSION_DURATION;
  if (!Number.isInteger(durationMinutes) || durationMinutes < minMinutes || durationMinutes > maxMinutes) {
    throw new AppError(400, 'invalid_input', `duration_minutes harus bilangan bulat ${minMinutes}..${maxMinutes}`);
  }
  return durationMinutes * 60 * 1000;
}

function resolveShift(shiftCode, shiftSeq, shiftSessions) {
  const code = shiftCode === undefined || shiftCode === null || shiftCode === '' ? null : shiftCode;
  const seq = shiftSeq === undefined || shiftSeq === null || shiftSeq === '' ? null : shiftSeq;
  if (code !== null && (typeof code !== 'string' || !SHIFT_CODE.test(code))) {
    throw new AppError(400, 'invalid_input', 'shift_code harus seperti SHIFT-1 (huruf besar/angka/tanda hubung, maks. 20)');
  }
  if (seq !== null && (!Number.isInteger(seq) || seq < 1 || seq > 50)) {
    throw new AppError(400, 'invalid_input', 'shift_seq harus bilangan bulat 1..50');
  }
  if (seq !== null && code === null) {
    throw new AppError(400, 'invalid_input', 'shift_seq memerlukan shift_code');
  }
  const total = shiftSessions === undefined || shiftSessions === null || shiftSessions === '' ? null : shiftSessions;
  if (total !== null && (!Number.isInteger(total) || total < 1 || total > 50)) {
    throw new AppError(400, 'invalid_input', 'shift_sessions harus bilangan bulat 1..50');
  }
  if (total !== null && (code === null || seq === null)) {
    throw new AppError(400, 'invalid_input', 'shift_sessions memerlukan shift_code dan shift_seq');
  }
  if (total !== null && seq > total) {
    throw new AppError(400, 'invalid_input', 'shift_seq tidak boleh lebih besar dari shift_sessions');
  }
  return { code, seq, total };
}

/** Interval protokol 15/2/5 menit. Override hanya bila server dijalankan dalam MODE UJI. */
function resolveIntervals(ctx, intervals) {
  if (!intervals) {
    return { ...PROTOCOL_DEFAULTS, testMode: false };
  }
  if (!ctx.config.testMode) {
    throw new AppError(403, 'test_mode_disabled', 'Interval khusus hanya boleh dipakai saat server berjalan dalam MODE UJI');
  }
  const periodMs = secondsToMs(intervals.period_seconds, 'period_seconds', 5);
  const reminderIntervalMs = secondsToMs(intervals.reminder_interval_seconds, 'reminder_interval_seconds', 1);
  const closeGraceMs = secondsToMs(intervals.close_grace_seconds, 'close_grace_seconds', 1);
  if (reminderIntervalMs >= periodMs) {
    throw new AppError(400, 'invalid_input', 'reminder_interval_seconds harus lebih kecil dari period_seconds');
  }
  // Opsional di MODE UJI; bila kosong dipakai min(5 menit, setengah periode) agar tetap bisa teruji pada interval cepat.
  const deferReminderMs = intervals.defer_reminder_seconds === undefined
    ? Math.min(PROTOCOL_DEFAULTS.deferReminderMs, Math.floor(periodMs / 2))
    : secondsToMs(intervals.defer_reminder_seconds, 'defer_reminder_seconds', 1);
  if (deferReminderMs >= periodMs) {
    throw new AppError(400, 'invalid_input', 'defer_reminder_seconds harus lebih kecil dari period_seconds');
  }
  return { periodMs, reminderIntervalMs, closeGraceMs, deferReminderMs, testMode: true };
}

function secondsToMs(value, field, min) {
  if (!Number.isInteger(value) || value < min || value > 24 * 3600) {
    throw new AppError(400, 'invalid_input', `${field} harus bilangan bulat ${min}..86400`);
  }
  return value * 1000;
}

function getSession(ctx, sessionId) {
  return ctx.db.prepare('SELECT * FROM sessions WHERE session_id = ?').get(sessionId) || null;
}

function requireSession(ctx, sessionId) {
  const session = getSession(ctx, sessionId);
  if (!session) {
    throw new AppError(404, 'session_not_found', 'Sesi tidak ditemukan');
  }
  return session;
}

function listSessions(ctx) {
  return ctx.db.prepare('SELECT * FROM sessions ORDER BY created_at_utc DESC').all();
}

/**
 * issue_token (default true, kompatibel lama): false = jangan membuat tautan pribadi. Dipakai saat slot sudah punya tablet
 * (DEC-25), supaya peneliti tidak perlu membuat/membuka tautan lagi untuk setiap sesi.
 */
function addParticipant(ctx, sessionId, { subject_id: subjectId, slot_code: slotCode, issue_token: issueTokenFlag = true } = {}) {
  if (typeof issueTokenFlag !== 'boolean') {
    throw new AppError(400, 'invalid_input', 'issue_token harus true atau false');
  }
  if (typeof slotCode !== 'string' || !SLOT_CODE.test(slotCode)) {
    throw new AppError(400, 'invalid_input', 'slot_code harus seperti ATC-01 (huruf besar/angka/tanda hubung)');
  }
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const session = requireSession(ctx, sessionId);
    if (session.status === 'CLOSED') {
      throw new AppError(409, 'session_closed', 'Sesi sudah ditutup');
    }
    if (typeof subjectId !== 'string' || !getSubject(ctx, subjectId)) {
      throw new AppError(404, 'subject_not_found', 'subject_id tidak ditemukan');
    }
    const clash = ctx.db.prepare('SELECT subject_id, slot_code FROM session_participants WHERE session_id = ? AND (subject_id = ? OR slot_code = ?)')
      .get(sessionId, subjectId, slotCode);
    if (clash) {
      throw new AppError(409, 'participant_conflict',
        clash.subject_id === subjectId ? 'Subject ini sudah terdaftar di sesi' : `Slot ${slotCode} sudah dipakai di sesi ini`);
    }
    const spId = uniqueId(ctx, 'SP', 8, 'SELECT 1 FROM session_participants WHERE session_participant_id = ?');
    ctx.db.prepare(`INSERT INTO session_participants (session_participant_id, session_id, subject_id, slot_code, added_at_utc)
        VALUES (?, ?, ?, ?, ?)`).run(spId, sessionId, subjectId, slotCode, iso(now));
    audit(ctx, { actor: 'researcher', type: 'participant_added', sessionId, sessionParticipantId: spId,
      detail: { subject_id: subjectId, slot_code: slotCode } });
    if (session.status === 'ACTIVE') {
      createBaseline(ctx, session, spId, now);
    }
    const token = issueTokenFlag ? issueToken(ctx, sessionId, spId, now) : null;
    return { participant: getParticipant(ctx, spId), token };
  });
}

function reissueToken(ctx, sessionId, spId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const participant = getParticipant(ctx, spId);
    if (!participant || participant.session_id !== sessionId) {
      throw new AppError(404, 'participant_not_found', 'Peserta tidak ditemukan di sesi ini');
    }
    ctx.db.prepare('UPDATE participant_tokens SET revoked_at_utc = ? WHERE session_participant_id = ? AND revoked_at_utc IS NULL')
      .run(iso(now), spId);
    return { participant, token: issueToken(ctx, sessionId, spId, now) };
  });
}

function issueToken(ctx, sessionId, spId, now) {
  const token = newToken();
  ctx.db.prepare(`INSERT INTO participant_tokens (token_hash, session_participant_id, created_at_utc, expires_at_utc)
      VALUES (?, ?, ?, ?)`).run(sha256(token), spId, iso(now), iso(now + ctx.config.tokenTtlMs));
  audit(ctx, { actor: 'researcher', type: 'participant_token_issued', sessionId, sessionParticipantId: spId, detail: {} });
  return token;
}

/** Menurunkan identitas peserta dari token. Peserta tidak pernah mengirim ID-nya sendiri. */
function resolveToken(ctx, token) {
  if (typeof token !== 'string' || token.length < 20 || token.length > 100) {
    return null;
  }
  const row = ctx.db.prepare(`SELECT t.*, sp.session_id FROM participant_tokens t
      JOIN session_participants sp ON sp.session_participant_id = t.session_participant_id
      WHERE t.token_hash = ?`).get(sha256(token));
  if (!row || row.revoked_at_utc || parseIso(row.expires_at_utc) <= ctx.clock.now()) {
    return null;
  }
  return { sessionId: row.session_id, sessionParticipantId: row.session_participant_id };
}

function getParticipant(ctx, spId) {
  return ctx.db.prepare('SELECT * FROM session_participants WHERE session_participant_id = ?').get(spId) || null;
}

function listParticipants(ctx, sessionId) {
  return ctx.db.prepare('SELECT * FROM session_participants WHERE session_id = ? ORDER BY slot_code').all(sessionId);
}

function startSession(ctx, sessionId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const session = requireSession(ctx, sessionId);
    if (session.status !== 'DRAFT') {
      throw new AppError(409, 'invalid_transition', `Sesi berstatus ${session.status}, tidak dapat dimulai`);
    }
    // DEC-27: sesi milik shift hanya dimulai saat shift ACTIVE dan berurutan (sesi sebelumnya harus sudah ditutup).
    if (session.shift_id) {
      const shift = ctx.db.prepare('SELECT status FROM shifts WHERE shift_id = ?').get(session.shift_id);
      if (!shift || shift.status !== 'ACTIVE') {
        throw new AppError(409, 'shift_not_active', 'Sesi ini bagian dari shift. Mulai lewat tombol "Mulai shift" pada halaman Shift.');
      }
      const earlierOpen = ctx.db.prepare(`SELECT session_id FROM sessions WHERE shift_id = ? AND shift_seq < ? AND status != 'CLOSED'`)
        .get(session.shift_id, session.shift_seq);
      if (earlierOpen) {
        throw new AppError(409, 'previous_session_open', 'Sesi sebelumnya dalam shift ini belum selesai.');
      }
    }
    let participants = listParticipants(ctx, sessionId);
    if (participants.length === 0) {
      // DEC-26: peserta sesi = isi tablet saat ini. Semua tablet harus terisi; yang kosong harus diisi dulu.
      const all = ctx.db.prepare('SELECT * FROM tablets').all()
        .sort((x, y) => Number(x.tablet_code.slice(7)) - Number(y.tablet_code.slice(7)));
      if (all.length === 0) {
        throw new AppError(409, 'no_tablets', 'Belum ada tablet. Tambahkan tablet dan isi pesertanya terlebih dahulu.');
      }
      const empty = all.filter((t) => !t.subject_id);
      if (empty.length > 0) {
        const names = empty.map((t) => tablets.labelOf(t.tablet_code));
        throw new AppError(409, 'tablets_not_ready',
          `${names.join(', ')} belum ada pesertanya. Tambahkan peserta ke tablet terlebih dahulu.`,
          { empty_tablets: empty.map((t) => t.tablet_code) });
      }
      for (const t of all) {
        addParticipant(ctx, sessionId, { subject_id: t.subject_id, slot_code: t.tablet_code, issue_token: false });
      }
      participants = listParticipants(ctx, sessionId);
    }
    const plannedEnd = iso(now + session.duration_ms);
    // DEC-25: satu stasiun (slot_code) hanya boleh dilayani satu sesi ACTIVE; kalau tidak, tablet punya dua pemilik.
    const busy = ctx.db.prepare(`SELECT sp.slot_code, s.session_id FROM session_participants sp JOIN sessions s ON s.session_id = sp.session_id
        WHERE s.status = 'ACTIVE' AND s.session_id != ? AND sp.slot_code IN (SELECT slot_code FROM session_participants WHERE session_id = ?)`)
      .get(sessionId, sessionId);
    if (busy) {
      throw new AppError(409, 'station_busy', `Slot ${busy.slot_code} masih dipakai sesi ${busy.session_id} yang ACTIVE. Akhiri sesi itu dulu.`, busy);
    }
    ctx.db.prepare("UPDATE sessions SET status = 'ACTIVE', started_at_utc = ?, planned_end_at_utc = ? WHERE session_id = ?")
      .run(iso(now), plannedEnd, sessionId);
    audit(ctx, { actor: 'researcher', type: 'session_started', sessionId,
      detail: { duration_ms: session.duration_ms, planned_end_at_utc: plannedEnd } });
    const active = getSession(ctx, sessionId);
    for (const p of participants) {
      createBaseline(ctx, active, p.session_participant_id, now);
    }
    return active;
  });
}

function createBaseline(ctx, session, spId, now) {
  const assessmentId = newId('A', 10);
  ctx.db.prepare(`INSERT INTO assessments (assessment_id, session_participant_id, kind, slot_index, scheduled_at_utc,
      available_at_utc, status) VALUES (?, ?, 'BASELINE', 0, ?, ?, 'DUE')`)
    .run(assessmentId, spId, iso(now), iso(now));
  audit(ctx, { actor: 'system', type: 'assessment_available', sessionId: session.session_id, sessionParticipantId: spId,
    entityId: assessmentId, detail: { kind: 'BASELINE', slot_index: 0 } });
}

/** Peneliti menutup sesi (ACTIVE → CLOSED). */
function endSession(ctx, sessionId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const session = requireSession(ctx, sessionId);
    if (session.status !== 'ACTIVE') {
      throw new AppError(409, 'invalid_transition', `Sesi berstatus ${session.status}, tidak dapat diakhiri`);
    }
    return closeSession(ctx, session, now, { reason: 'researcher', actor: 'researcher' });
  });
}

/**
 * ACTIVE → CLOSED, dipakai peneliti (endSession) dan scheduler (durasi habis, DEC-23).
 * Tidak ada slot/reminder baru. DUE/DEFERRED → MISSED (session_closed).
 * IN_PROGRESS dibiarkan agar dapat disubmit dalam grace period (close_grace_ms).
 * Harus dipanggil di dalam transaksi.
 */
function closeSession(ctx, session, now, { reason, actor }) {
  const sessionId = session.session_id;
  ctx.db.prepare("UPDATE sessions SET status = 'CLOSED', ended_at_utc = ?, end_reason = ? WHERE session_id = ?")
    .run(iso(now), reason, sessionId);
  const pending = ctx.db.prepare(`SELECT a.* FROM assessments a JOIN session_participants sp
      ON sp.session_participant_id = a.session_participant_id
      WHERE sp.session_id = ? AND a.status IN ('DUE', 'DEFERRED')`).all(sessionId);
  for (const a of pending) {
    ctx.db.prepare(`UPDATE assessments SET status = 'MISSED', status_reason = 'session_closed', closed_at_utc = ?
        WHERE assessment_id = ?`).run(iso(now), a.assessment_id);
    audit(ctx, { actor: 'system', type: 'assessment_missed', sessionId, sessionParticipantId: a.session_participant_id,
      entityId: a.assessment_id, detail: { reason: 'session_closed', previous_status: a.status, kind: a.kind } });
  }
  const inProgress = ctx.db.prepare(`SELECT COUNT(*) AS n FROM assessments a JOIN session_participants sp
      ON sp.session_participant_id = a.session_participant_id
      WHERE sp.session_id = ? AND a.status = 'IN_PROGRESS'`).get(sessionId).n;
  audit(ctx, { actor, type: 'session_closed', sessionId,
    detail: { reason, planned_end_at_utc: session.planned_end_at_utc, missed_on_close: pending.length,
      in_progress_grace: inProgress, grace_until_utc: iso(now + session.close_grace_ms) } });
  // DEC-26: sesi terakhir dalam shift (shift_seq >= shift_sessions) ditutup → tablet milik pesertanya dikosongkan.
  if (session.shift_code && session.shift_seq && session.shift_sessions && session.shift_seq >= session.shift_sessions) {
    const subjectIds = listParticipants(ctx, sessionId).map((p) => p.subject_id);
    tablets.clearTablets(ctx, { subjectIds, actor: 'system', reason: 'shift_ended' });
    // DEC-27: sesi terakhir entitas shift selesai → shift selesai.
    if (session.shift_id) {
      const changed = ctx.db.prepare(`UPDATE shifts SET status = 'CLOSED', ended_at_utc = ?, end_reason = 'completed'
          WHERE shift_id = ? AND status = 'ACTIVE'`).run(iso(now), session.shift_id).changes;
      if (changed) {
        audit(ctx, { actor, type: 'shift_ended', entityId: session.shift_id, detail: { reason: 'completed', last_session_id: sessionId } });
      }
    }
  }
  // Opsi A: tautkan run rekaman yang sudah selesai. Tidak pernah menggagalkan penutupan sesi.
  recordings.autoLinkForSession(ctx, sessionId);
  return getSession(ctx, sessionId);
}

function uniqueId(ctx, prefix, length, existsSql) {
  for (let attempt = 0; attempt < 10; attempt += 1) {
    const id = newId(prefix, length);
    if (!ctx.db.prepare(existsSql).get(id)) {
      return id;
    }
  }
  throw new AppError(500, 'id_generation_failed', 'Gagal membuat ID unik');
}

module.exports = {
  SLOT_CODE,
  createSubject,
  getSubject,
  listSubjects,
  createSession,
  getSession,
  requireSession,
  listSessions,
  addParticipant,
  reissueToken,
  resolveToken,
  getParticipant,
  listParticipants,
  startSession,
  endSession,
  closeSession
};
