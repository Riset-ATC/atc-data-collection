'use strict';

const { transaction } = require('../db');
const { AppError, iso, parseIso, isIsoUtc, cleanShortText } = require('../util');
const { audit } = require('./audit');
const { nextDueAt, markIncomplete } = require('./scheduler');

const DEFER_REASONS = new Set(['tugas_operasional', 'lainnya']);
const IDEMPOTENCY_KEY = /^[A-Za-z0-9_-]{8,128}$/;

function loadContext(ctx, sessionParticipantId) {
  const participant = ctx.db.prepare('SELECT * FROM session_participants WHERE session_participant_id = ?').get(sessionParticipantId);
  const session = ctx.db.prepare('SELECT * FROM sessions WHERE session_id = ?').get(participant.session_id);
  return { participant, session };
}

/** Assessment hanya bisa diakses oleh pemiliknya. Milik peserta lain → 404 (tidak membocorkan keberadaan). */
function requireOwnAssessment(ctx, sessionParticipantId, assessmentId) {
  const row = typeof assessmentId === 'string'
    ? ctx.db.prepare('SELECT * FROM assessments WHERE assessment_id = ?').get(assessmentId)
    : null;
  if (!row || row.session_participant_id !== sessionParticipantId) {
    throw new AppError(404, 'assessment_not_found', 'Kuesioner tidak ditemukan');
  }
  return row;
}

function publicAssessment(row) {
  if (!row) {
    return null;
  }
  return {
    assessment_id: row.assessment_id,
    kind: row.kind,
    slot_index: row.slot_index,
    status: row.status,
    status_reason: row.status_reason,
    scheduled_at_utc: row.scheduled_at_utc,
    available_at_utc: row.available_at_utc,
    started_at_utc: row.started_at_utc,
    submitted_at_utc: row.submitted_at_utc,
    deferred_at_utc: row.deferred_at_utc,
    deferred_reason: row.deferred_reason,
    reminder_count: row.reminder_count,
    kss_score: row.kss_score,
    sp7_score: row.sp7_score,
    submitted_after_session_end: Boolean(row.submitted_after_session_end)
  };
}

/** Status dari sisi server untuk website peserta; sekaligus heartbeat. */
function participantStatus(ctx, sessionParticipantId) {
  const now = ctx.clock.now();
  ctx.db.prepare('UPDATE session_participants SET last_seen_at_utc = ? WHERE session_participant_id = ?')
    .run(iso(now), sessionParticipantId);
  const { participant, session } = loadContext(ctx, sessionParticipantId);
  const current = ctx.db.prepare(`SELECT * FROM assessments WHERE session_participant_id = ?
      AND status IN ('DUE', 'DEFERRED', 'IN_PROGRESS')`).get(sessionParticipantId);
  // DUE → pengingat terlambat-mulai; DEFERRED → pengingat penundaan (DEC-22). Jenis lain tidak ditampilkan.
  const reminderKind = current && current.status === 'DUE' ? 'LATE_START' : current && current.status === 'DEFERRED' ? 'DEFER' : null;
  const reminder = reminderKind
    ? ctx.db.prepare('SELECT * FROM reminders WHERE assessment_id = ? AND kind = ? ORDER BY reminder_no DESC LIMIT 1')
      .get(current.assessment_id, reminderKind)
    : null;
  const lastSubmitted = ctx.db.prepare(`SELECT submitted_at_utc, kind FROM assessments WHERE session_participant_id = ?
      AND status = 'SUBMITTED' ORDER BY submitted_at_utc DESC LIMIT 1`).get(sessionParticipantId);
  const baseline = ctx.db.prepare(`SELECT status FROM assessments WHERE session_participant_id = ? AND kind = 'BASELINE'`)
    .get(sessionParticipantId);
  return {
    server_time_utc: iso(now),
    session: {
      session_id: session.session_id,
      label: session.label,
      status: session.status,
      started_at_utc: session.started_at_utc,
      ended_at_utc: session.ended_at_utc,
      test_mode: Boolean(session.test_mode),
      period_ms: session.period_ms,
      reminder_interval_ms: session.reminder_interval_ms,
      close_grace_ms: session.close_grace_ms,
      defer_reminder_ms: session.defer_reminder_ms,
      planned_end_at_utc: session.planned_end_at_utc,
      grace_until_utc: session.ended_at_utc ? iso(parseIso(session.ended_at_utc) + session.close_grace_ms) : null
    },
    participant: {
      session_participant_id: participant.session_participant_id,
      slot_code: participant.slot_code,
      subject_id: participant.subject_id,
      baseline_status: baseline ? baseline.status : 'NOT_AVAILABLE',
      schedule_anchor_at_utc: participant.schedule_anchor_at_utc
    },
    current: publicAssessment(current),
    reminder: reminder ? {
      reminder_id: reminder.reminder_id,
      reminder_no: reminder.reminder_no,
      kind: reminder.kind,
      reminder_due_at_utc: reminder.reminder_due_at_utc
    } : null,
    next_due_at_utc: current ? null : nextDueAt(session, participant, now),
    last_submitted_at_utc: lastSubmitted ? lastSubmitted.submitted_at_utc : null
  };
}

/** DUE/DEFERRED → IN_PROGRESS. started_at dicatat tepat sekali; panggilan ulang idempoten. */
function startAssessment(ctx, spId, assessmentId, { client_time: clientTime } = {}) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const a = requireOwnAssessment(ctx, spId, assessmentId);
    const { session } = loadContext(ctx, spId);
    if (a.status === 'IN_PROGRESS') {
      return { assessment: publicAssessment(a), already_started: true };
    }
    if (session.status !== 'ACTIVE') {
      throw new AppError(409, 'session_not_active', 'Sesi tidak aktif; kuesioner tidak dapat dimulai');
    }
    if (a.status !== 'DUE' && a.status !== 'DEFERRED') {
      throw new AppError(409, 'invalid_transition', `Kuesioner berstatus ${a.status}`);
    }
    ctx.db.prepare(`UPDATE assessments SET status = 'IN_PROGRESS', started_at_utc = ?, client_started_at = ?
        WHERE assessment_id = ? AND started_at_utc IS NULL`).run(iso(now), clientIso(clientTime), a.assessment_id);
    audit(ctx, { actor: 'participant', type: 'assessment_started', sessionId: session.session_id, sessionParticipantId: spId,
      entityId: a.assessment_id, detail: { kind: a.kind, slot_index: a.slot_index, from_status: a.status,
        start_delay_ms: now - parseIso(a.scheduled_at_utc), reminder_count: a.reminder_count } });
    return { assessment: publicAssessment(requireOwnAssessment(ctx, spId, assessmentId)), already_started: false };
  });
}

function validateScore(value, max, field) {
  if (!Number.isInteger(value) || value < 1 || value > max) {
    throw new AppError(400, 'invalid_score', `${field} harus bilangan bulat 1..${max}`);
  }
  return value;
}

/** IN_PROGRESS → SUBMITTED. Wajib Idempotency-Key; retry identik mengembalikan hasil yang sama. */
function submitAssessment(ctx, spId, assessmentId, { kss_score: kss, sp7_score: sp7, client_time: clientTime } = {}, idempotencyKey) {
  if (typeof idempotencyKey !== 'string' || !IDEMPOTENCY_KEY.test(idempotencyKey)) {
    throw new AppError(400, 'idempotency_key_required', 'Header Idempotency-Key wajib (8–128 karakter A-Z a-z 0-9 _ -)');
  }
  const now = ctx.clock.now();
  const result = transaction(ctx.db, () => {
    const a = requireOwnAssessment(ctx, spId, assessmentId);
    const { participant, session } = loadContext(ctx, spId);
    if (a.status === 'SUBMITTED') {
      if (a.submit_idempotency_key === idempotencyKey && a.kss_score === kss && a.sp7_score === sp7) {
        return { assessment: publicAssessment(a), replayed: true };
      }
      throw new AppError(409, 'already_submitted', 'Kuesioner ini sudah tersimpan sebelumnya');
    }
    validateScore(kss, 9, 'kss_score');
    validateScore(sp7, 7, 'sp7_score');
    if (a.status !== 'IN_PROGRESS') {
      throw new AppError(409, 'not_started', `Tekan "Mulai Mengisi" terlebih dahulu (status ${a.status})`);
    }
    let afterEnd = 0;
    if (session.status === 'CLOSED') {
      const graceUntil = parseIso(session.ended_at_utc) + session.close_grace_ms;
      if (now > graceUntil) {
        markIncomplete(ctx, { ...a, session_id: session.session_id }, now);
        // Commit status INCOMPLETE lalu laporkan penolakan di luar transaksi.
        return { rejected: new AppError(409, 'grace_expired', 'Batas waktu pengisian setelah sesi berakhir sudah lewat') };
      }
      afterEnd = 1;
    }
    ctx.db.prepare(`UPDATE assessments SET status = 'SUBMITTED', submitted_at_utc = ?, closed_at_utc = ?, kss_score = ?, sp7_score = ?,
        submit_idempotency_key = ?, submitted_after_session_end = ?, client_submitted_at = ? WHERE assessment_id = ?`)
      .run(iso(now), iso(now), kss, sp7, idempotencyKey, afterEnd, clientIso(clientTime), a.assessment_id);
    const detail = {
      kind: a.kind,
      slot_index: a.slot_index,
      kss_score: kss,
      sp7_score: sp7,
      fill_duration_ms: now - parseIso(a.started_at_utc),
      submit_delay_from_schedule_ms: now - parseIso(a.scheduled_at_utc),
      submitted_after_session_end: Boolean(afterEnd)
    };
    audit(ctx, { actor: 'participant', type: 'assessment_submitted', sessionId: session.session_id, sessionParticipantId: spId,
      entityId: a.assessment_id, detail });
    if (a.kind === 'BASELINE' && !participant.baseline_submitted_at_utc) {
      const anchor = Math.max(parseIso(session.started_at_utc), now);
      ctx.db.prepare(`UPDATE session_participants SET baseline_submitted_at_utc = ?, schedule_anchor_at_utc = ?
          WHERE session_participant_id = ?`).run(iso(now), session.status === 'ACTIVE' ? iso(anchor) : null, spId);
      audit(ctx, { actor: 'system', type: 'schedule_anchored', sessionId: session.session_id, sessionParticipantId: spId,
        detail: { schedule_anchor_at_utc: session.status === 'ACTIVE' ? iso(anchor) : null, first_periodic_due_at_utc:
          session.status === 'ACTIVE' ? iso(anchor + session.period_ms) : null } });
    }
    return { assessment: publicAssessment(requireOwnAssessment(ctx, spId, assessmentId)), replayed: false };
  });
  if (result.rejected) {
    throw result.rejected;
  }
  return result;
}

/** DUE → DEFERRED. Reminder terlambat-mulai berhenti; satu pengingat penundaan datang setelah defer_reminder_ms (DEC-22). */
function deferAssessment(ctx, spId, assessmentId, { reason, note } = {}) {
  if (!DEFER_REASONS.has(reason)) {
    throw new AppError(400, 'invalid_input', 'reason harus "tugas_operasional" atau "lainnya"');
  }
  const cleanNote = cleanShortText(note, { field: 'note', max: 200 });
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const a = requireOwnAssessment(ctx, spId, assessmentId);
    const { session } = loadContext(ctx, spId);
    if (session.status !== 'ACTIVE') {
      throw new AppError(409, 'session_not_active', 'Sesi tidak aktif');
    }
    if (a.status === 'DEFERRED') {
      return { assessment: publicAssessment(a), already_deferred: true };
    }
    if (a.status !== 'DUE') {
      throw new AppError(409, 'invalid_transition', `Kuesioner berstatus ${a.status}, tidak dapat ditunda`);
    }
    ctx.db.prepare(`UPDATE assessments SET status = 'DEFERRED', deferred_at_utc = ?, deferred_reason = ?, deferred_note = ?,
        defer_count = defer_count + 1 WHERE assessment_id = ?`).run(iso(now), reason, cleanNote, a.assessment_id);
    audit(ctx, { actor: 'participant', type: 'assessment_deferred', sessionId: session.session_id, sessionParticipantId: spId,
      entityId: a.assessment_id, detail: { kind: a.kind, slot_index: a.slot_index, reason, note: cleanNote } });
    return { assessment: publicAssessment(requireOwnAssessment(ctx, spId, assessmentId)), already_deferred: false };
  });
}

/**
 * DEFERRED → DUE (batal tunda). Reminder berlanjut pada kelipatan interval BERIKUTNYA dari due_at;
 * reminder yang jatuh selama ditunda tidak ditembakkan.
 */
function resumeAssessment(ctx, spId, assessmentId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const a = requireOwnAssessment(ctx, spId, assessmentId);
    const { session } = loadContext(ctx, spId);
    if (session.status !== 'ACTIVE') {
      throw new AppError(409, 'session_not_active', 'Sesi tidak aktif');
    }
    if (a.status !== 'DEFERRED') {
      throw new AppError(409, 'invalid_transition', `Kuesioner berstatus ${a.status}`);
    }
    const elapsed = Math.floor((now - parseIso(a.scheduled_at_utc)) / session.reminder_interval_ms);
    ctx.db.prepare(`UPDATE assessments SET status = 'DUE', resumed_at_utc = ?, last_reminder_no = MAX(last_reminder_no, ?)
        WHERE assessment_id = ?`).run(iso(now), Math.max(0, elapsed), a.assessment_id);
    audit(ctx, { actor: 'participant', type: 'assessment_resumed', sessionId: session.session_id, sessionParticipantId: spId,
      entityId: a.assessment_id, detail: { kind: a.kind, slot_index: a.slot_index } });
    return { assessment: publicAssessment(requireOwnAssessment(ctx, spId, assessmentId)) };
  });
}

/** Banner reminder benar-benar dirender di browser. Bukan bukti peserta membacanya. */
function ackReminder(ctx, spId, reminderId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const r = typeof reminderId === 'string'
      ? ctx.db.prepare(`SELECT r.*, a.session_participant_id FROM reminders r JOIN assessments a
          ON a.assessment_id = r.assessment_id WHERE r.reminder_id = ?`).get(reminderId)
      : null;
    if (!r || r.session_participant_id !== spId) {
      throw new AppError(404, 'reminder_not_found', 'Reminder tidak ditemukan');
    }
    if (!r.displayed_ack_at_utc) {
      ctx.db.prepare('UPDATE reminders SET displayed_ack_at_utc = ? WHERE reminder_id = ?').run(iso(now), reminderId);
      const { session } = loadContext(ctx, spId);
      audit(ctx, { actor: 'participant', type: 'reminder_displayed', sessionId: session.session_id, sessionParticipantId: spId,
        entityId: r.assessment_id, detail: { reminder_id: reminderId, reminder_no: r.reminder_no,
          display_lag_ms: now - parseIso(r.reminder_due_at_utc) } });
    }
    return { ok: true };
  });
}

function clientIso(value) {
  return isIsoUtc(value) ? value : null;
}

module.exports = {
  participantStatus,
  startAssessment,
  submitAssessment,
  deferAssessment,
  resumeAssessment,
  ackReminder,
  publicAssessment
};
