'use strict';

/**
 * Penghapusan PERMANEN subject_id dan sesi (DEC-24). Tidak dapat dibatalkan.
 *
 * Aturan:
 *  - Sesi ACTIVE tidak boleh dihapus (akhiri dulu), supaya peserta yang sedang mengisi tidak kehilangan data.
 *  - subject_id yang masih menjadi peserta di sesi mana pun tidak boleh dihapus (hapus sesinya dulu); tidak ada cascade
 *    diam-diam dari subjek ke sesi.
 *  - Konfirmasi wajib: body.confirm harus sama persis dengan ID yang dihapus (menahan klik/permintaan tak sengaja).
 *  - audit_events milik sesi ikut dihapus karena detailnya memuat skor KSS/SP-7. Sebagai gantinya ditulis SATU catatan
 *    `*_deleted` tanpa skor (hanya ID, label, status, dan jumlah baris), supaya penghapusan tetap terlacak.
 *  - HANYA menghapus baris database. File rekaman di pilot/ tidak pernah disentuh (recording_links hanya penunjuk).
 */

const { transaction } = require('../db');
const { AppError, iso } = require('../util');
const { audit } = require('./audit');
const { requireSession, getSubject } = require('./sessions');

function requireConfirm(body, expected) {
  if (!body || body.confirm !== expected) {
    throw new AppError(400, 'confirmation_required', `Konfirmasi tidak cocok: kirim { "confirm": "${expected}" }`);
  }
}

function count(ctx, sql, ...params) {
  return ctx.db.prepare(sql).get(...params).n;
}

function deleteSession(ctx, sessionId, body) {
  requireConfirm(body, sessionId);
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const session = requireSession(ctx, sessionId);
    if (session.status === 'ACTIVE') {
      throw new AppError(409, 'session_active', 'Sesi masih ACTIVE. Akhiri sesi terlebih dahulu sebelum menghapus.');
    }
    if (session.shift_id) {
      throw new AppError(409, 'session_in_shift', 'Sesi ini bagian dari shift. Hapus shift-nya di halaman Shift.');
    }
    const removed = purgeSession(ctx, session);
    audit(ctx, { actor: 'researcher', type: 'session_deleted', entityId: sessionId,
      detail: { label: session.label, status: session.status, shift_code: session.shift_code, shift_seq: session.shift_seq,
        started_at_utc: session.started_at_utc, ended_at_utc: session.ended_at_utc, test_mode: Boolean(session.test_mode),
        deleted_at_utc: iso(now), removed } });
    return { deleted: true, session_id: sessionId, removed };
  });
}

/** Hapus semua baris milik satu sesi (anak dulu, mengikuti foreign key). Harus dipanggil di dalam transaksi. */
function purgeSession(ctx, session) {
  const sessionId = session.session_id;
  const spIds = 'SELECT session_participant_id FROM session_participants WHERE session_id = ?';
  const asmIds = `SELECT assessment_id FROM assessments WHERE session_participant_id IN (${spIds})`;
  const removed = {
    participants: count(ctx, 'SELECT COUNT(*) AS n FROM session_participants WHERE session_id = ?', sessionId),
    assessments: count(ctx, `SELECT COUNT(*) AS n FROM assessments WHERE session_participant_id IN (${spIds})`, sessionId),
    reminders: count(ctx, `SELECT COUNT(*) AS n FROM reminders WHERE assessment_id IN (${asmIds})`, sessionId),
    pvt_results: count(ctx, 'SELECT COUNT(*) AS n FROM pvt_results WHERE session_id = ?', sessionId),
    pvt_rejections: count(ctx, 'SELECT COUNT(*) AS n FROM integration_rejections WHERE session_id = ?', sessionId),
    recording_links: count(ctx, 'SELECT COUNT(*) AS n FROM recording_links WHERE session_id = ?', sessionId),
    audit_events: count(ctx, 'SELECT COUNT(*) AS n FROM audit_events WHERE session_id = ?', sessionId)
  };

  // Urutan mengikuti foreign key (anak dulu).
  ctx.db.prepare('DELETE FROM pvt_trials WHERE pvt_result_id IN (SELECT pvt_result_id FROM pvt_results WHERE session_id = ?)').run(sessionId);
  ctx.db.prepare('DELETE FROM pvt_results WHERE session_id = ?').run(sessionId);
  ctx.db.prepare('DELETE FROM integration_rejections WHERE session_id = ?').run(sessionId);
  ctx.db.prepare(`DELETE FROM reminders WHERE assessment_id IN (${asmIds})`).run(sessionId);
  ctx.db.prepare(`DELETE FROM assessments WHERE session_participant_id IN (${spIds})`).run(sessionId);
  ctx.db.prepare(`DELETE FROM participant_tokens WHERE session_participant_id IN (${spIds})`).run(sessionId);
  ctx.db.prepare('DELETE FROM recording_links WHERE session_id = ?').run(sessionId);
  ctx.db.prepare('DELETE FROM session_participants WHERE session_id = ?').run(sessionId);
  ctx.db.prepare('DELETE FROM audit_events WHERE session_id = ?').run(sessionId);
  ctx.db.prepare('DELETE FROM sessions WHERE session_id = ?').run(sessionId);
  return removed;
}

/**
 * Hapus shift (DEC-27) beserta kedua sesinya, hasil PVT shift itu, dan audit sesinya. Shift ACTIVE ditolak.
 * Konfirmasi: body.confirm = shift_id. Tablet tidak disentuh (isi tablet bukan milik shift).
 */
function deleteShift(ctx, shiftId, body) {
  requireConfirm(body, shiftId);
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const shift = ctx.db.prepare('SELECT * FROM shifts WHERE shift_id = ?').get(shiftId);
    if (!shift) {
      throw new AppError(404, 'shift_not_found', 'Shift tidak ditemukan');
    }
    if (shift.status === 'ACTIVE') {
      throw new AppError(409, 'shift_active', 'Shift masih berjalan. Akhiri shift terlebih dahulu sebelum menghapus.');
    }
    const removed = { sessions: 0, assessments: 0, pvt_results: 0 };
    for (const session of ctx.db.prepare('SELECT * FROM sessions WHERE shift_id = ?').all(shiftId)) {
      const r = purgeSession(ctx, session);
      removed.sessions += 1;
      removed.assessments += r.assessments;
      removed.pvt_results += r.pvt_results;
    }
    removed.pvt_results += count(ctx, 'SELECT COUNT(*) AS n FROM pvt_results WHERE shift_id = ?', shiftId);
    ctx.db.prepare('DELETE FROM pvt_trials WHERE pvt_result_id IN (SELECT pvt_result_id FROM pvt_results WHERE shift_id = ?)').run(shiftId);
    ctx.db.prepare('DELETE FROM pvt_results WHERE shift_id = ?').run(shiftId);
    ctx.db.prepare('DELETE FROM audit_events WHERE entity_id = ? AND session_id IS NULL').run(shiftId);
    ctx.db.prepare(`DELETE FROM audit_events WHERE session_id IS NULL AND type = 'pvt_result_recorded'
        AND json_extract(detail_json, '$.shift_id') = ?`).run(shiftId);
    ctx.db.prepare('DELETE FROM shifts WHERE shift_id = ?').run(shiftId);
    audit(ctx, { actor: 'researcher', type: 'shift_deleted', entityId: shiftId,
      detail: { label: shift.label, status: shift.status, started_at_utc: shift.started_at_utc, ended_at_utc: shift.ended_at_utc,
        deleted_at_utc: iso(now), removed } });
    return { deleted: true, shift_id: shiftId, removed };
  });
}

function deleteSubject(ctx, subjectId, body) {
  requireConfirm(body, subjectId);
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const subject = getSubject(ctx, subjectId);
    if (!subject) {
      throw new AppError(404, 'subject_not_found', 'subject_id tidak ditemukan');
    }
    const onTablet = ctx.db.prepare('SELECT tablet_code FROM tablets WHERE subject_id = ?').get(subjectId);
    if (onTablet) {
      throw new AppError(409, 'subject_on_tablet', `subject_id masih berada di ${onTablet.tablet_code}. Hapus peserta dari tablet terlebih dahulu.`, onTablet);
    }
    const sessionRows = ctx.db.prepare(`SELECT DISTINCT session_id FROM session_participants WHERE subject_id = ? ORDER BY session_id`)
      .all(subjectId).map((r) => r.session_id);
    if (sessionRows.length > 0) {
      throw new AppError(409, 'subject_in_use',
        `subject_id masih menjadi peserta di ${sessionRows.length} sesi (${sessionRows.slice(0, 5).join(', ')}${sessionRows.length > 5 ? ', …' : ''}). Hapus sesi tersebut terlebih dahulu.`,
        { sessions: sessionRows });
    }
    const pvtCount = count(ctx, 'SELECT COUNT(*) AS n FROM pvt_results WHERE subject_id = ?', subjectId);
    if (pvtCount > 0) {
      throw new AppError(409, 'subject_has_pvt', `subject_id masih punya ${pvtCount} hasil PVT. Hapus shift terkait terlebih dahulu.`);
    }
    const rejections = count(ctx, 'SELECT COUNT(*) AS n FROM integration_rejections WHERE subject_id = ?', subjectId);
    ctx.db.prepare('DELETE FROM integration_rejections WHERE subject_id = ?').run(subjectId);
    ctx.db.prepare('DELETE FROM audit_events WHERE entity_id = ? AND session_id IS NULL').run(subjectId);
    ctx.db.prepare('DELETE FROM subjects WHERE subject_id = ?').run(subjectId);
    audit(ctx, { actor: 'researcher', type: 'subject_deleted', entityId: subjectId,
      detail: { created_at_utc: subject.created_at_utc, deleted_at_utc: iso(now), removed: { pvt_rejections: rejections } } });
    return { deleted: true, subject_id: subjectId };
  });
}

module.exports = { deleteSession, deleteSubject, deleteShift };
