'use strict';

const { transaction } = require('../db');
const { newId, iso, parseIso } = require('../util');
const { audit } = require('./audit');
const sessions = require('./sessions');
const recordings = require('./recordings');

/**
 * Satu langkah scheduler. Idempoten: dipanggil berkali-kali pada waktu yang sama tidak membuat data ganda.
 * Semua keputusan dihitung dari timestamp absolut di DB, sehingga pulih setelah restart.
 *
 * Aturan (CLAUDE.md §4):
 *  - Slot periodik ke-k jatuh tempo pada anchor + k × period (k ≥ 1), fixed terhadap anchor.
 *  - Slot baru tiba saat slot lama DUE/DEFERRED → slot lama MISSED (superseded_by_next_slot).
 *  - Slot baru tiba saat slot lama IN_PROGRESS → slot baru MISSED (overlap_with_in_progress); form lama dipertahankan.
 *  - Slot yang terlewat karena backend mati → MISSED (not_offered_backend_offline); tidak ada backlog form.
 *  - Reminder ke-n pada due + n × interval selama status DUE (bukan DEFERRED/IN_PROGRESS/SUBMITTED).
 *  - DEC-22: satu pengingat penundaan pada deferred_at + 5 menit; status tetap DEFERRED.
 *  - DEC-23: sesi ACTIVE ditutup otomatis pada planned_end_at_utc (started_at + duration_ms).
 *  - Sesi CLOSED: IN_PROGRESS yang melewati grace → INCOMPLETE (not_submitted_within_grace).
 */
function tick(ctx) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const summary = { created: 0, missed: 0, reminders: 0, incomplete: 0, closed: 0, linked: 0 };
    const activeSessions = ctx.db.prepare("SELECT * FROM sessions WHERE status = 'ACTIVE'").all();
    for (const session of activeSessions) {
      // DEC-23: durasi habis → tutup DULU, sehingga tidak ada slot/reminder baru pada atau setelah batas waktu.
      if (session.planned_end_at_utc && now >= parseIso(session.planned_end_at_utc)) {
        sessions.closeSession(ctx, session, now, { reason: 'duration_elapsed', actor: 'scheduler' });
        summary.closed += 1;
        continue;
      }
      const participants = ctx.db.prepare('SELECT * FROM session_participants WHERE session_id = ?').all(session.session_id);
      for (const participant of participants) {
        if (participant.schedule_anchor_at_utc) {
          advanceSlots(ctx, session, participant, now, summary);
          issueReminders(ctx, session, participant, now, summary);
        }
        // Baseline (belum ada anchor) juga bisa ditunda.
        issueDeferReminders(ctx, session, participant, now, summary);
      }
    }
    expireGrace(ctx, now, summary);
    // Opsi A: run rekaman sering baru selesai setelah sesi ditutup; coba tautkan berkala (dibatasi).
    if (ctx.lastAutoLinkScanAt === undefined || now - ctx.lastAutoLinkScanAt >= ctx.config.autoLinkScanMs) {
      ctx.lastAutoLinkScanAt = now;
      summary.linked = recordings.autoLinkRecentSessions(ctx, now);
    }
    return summary;
  });
}

function advanceSlots(ctx, session, participant, now, summary) {
  const anchor = parseIso(participant.schedule_anchor_at_utc);
  const period = session.period_ms;
  const k = Math.floor((now - anchor) / period);
  if (k < 1) {
    return;
  }
  const spId = participant.session_participant_id;
  const last = ctx.db.prepare(`SELECT COALESCE(MAX(slot_index), 0) AS last FROM assessments
      WHERE session_participant_id = ? AND kind = 'PERIODIC'`).get(spId).last;
  if (k <= last) {
    return;
  }
  const active = ctx.db.prepare(`SELECT * FROM assessments WHERE session_participant_id = ?
      AND status IN ('DUE', 'DEFERRED', 'IN_PROGRESS')`).get(spId);
  const base = { sessionId: session.session_id, sessionParticipantId: spId };

  if (active && active.status === 'IN_PROGRESS') {
    // Pertahankan form yang sedang dikerjakan; slot baru dicatat MISSED, tidak ditampilkan.
    for (let j = last + 1; j <= k; j += 1) {
      insertSlot(ctx, spId, j, anchor + j * period, 'MISSED', 'overlap_with_in_progress', now);
      audit(ctx, { actor: 'scheduler', type: 'assessment_missed', ...base,
        detail: { kind: 'PERIODIC', slot_index: j, reason: 'overlap_with_in_progress', in_progress_assessment_id: active.assessment_id } });
      summary.missed += 1;
    }
    return;
  }

  if (active) {
    ctx.db.prepare(`UPDATE assessments SET status = 'MISSED', status_reason = 'superseded_by_next_slot', closed_at_utc = ?
        WHERE assessment_id = ?`).run(iso(now), active.assessment_id);
    audit(ctx, { actor: 'scheduler', type: 'assessment_missed', ...base, entityId: active.assessment_id,
      detail: { kind: active.kind, slot_index: active.slot_index, reason: 'superseded_by_next_slot', previous_status: active.status } });
    summary.missed += 1;
  }
  for (let j = last + 1; j < k; j += 1) {
    insertSlot(ctx, spId, j, anchor + j * period, 'MISSED', 'not_offered_backend_offline', now);
    audit(ctx, { actor: 'scheduler', type: 'assessment_missed', ...base,
      detail: { kind: 'PERIODIC', slot_index: j, reason: 'not_offered_backend_offline' } });
    summary.missed += 1;
  }
  const scheduledAt = anchor + k * period;
  const assessmentId = insertSlot(ctx, spId, k, scheduledAt, 'DUE', null, now);
  audit(ctx, { actor: 'scheduler', type: 'assessment_available', ...base, entityId: assessmentId,
    detail: { kind: 'PERIODIC', slot_index: k, scheduled_at_utc: iso(scheduledAt), available_lag_ms: now - scheduledAt } });
  summary.created += 1;
}

function insertSlot(ctx, spId, slotIndex, scheduledAtMs, status, reason, now) {
  const assessmentId = newId('A', 10);
  const available = status === 'DUE' ? iso(now) : null;
  const closed = status === 'MISSED' ? iso(now) : null;
  ctx.db.prepare(`INSERT INTO assessments (assessment_id, session_participant_id, kind, slot_index, scheduled_at_utc,
      available_at_utc, status, status_reason, closed_at_utc) VALUES (?, ?, 'PERIODIC', ?, ?, ?, ?, ?, ?)`)
    .run(assessmentId, spId, slotIndex, iso(scheduledAtMs), available, status, reason, closed);
  return assessmentId;
}

function issueReminders(ctx, session, participant, now, summary) {
  const due = ctx.db.prepare(`SELECT * FROM assessments WHERE session_participant_id = ?
      AND kind = 'PERIODIC' AND status = 'DUE'`).get(participant.session_participant_id);
  if (!due) {
    return;
  }  const dueAt = parseIso(due.scheduled_at_utc);
  const n = Math.floor((now - dueAt) / session.reminder_interval_ms);
  if (n < 1 || n <= due.last_reminder_no) {
    return;
  }
  // Hanya reminder terbaru yang dibuat; reminder yang terlewat (backend mati) tidak ditembakkan beruntun.
  const reminderDueAt = dueAt + n * session.reminder_interval_ms;
  const reminderId = newId('R', 10);
  ctx.db.prepare(`INSERT INTO reminders (reminder_id, assessment_id, reminder_no, reminder_due_at_utc, created_at_utc)
      VALUES (?, ?, ?, ?, ?)`).run(reminderId, due.assessment_id, n, iso(reminderDueAt), iso(now));
  ctx.db.prepare('UPDATE assessments SET reminder_count = reminder_count + 1, last_reminder_no = ? WHERE assessment_id = ?')
    .run(n, due.assessment_id);
  audit(ctx, { actor: 'scheduler', type: 'reminder_issued', sessionId: session.session_id,
    sessionParticipantId: participant.session_participant_id, entityId: due.assessment_id,
    detail: { reminder_id: reminderId, reminder_no: n, reminder_due_at_utc: iso(reminderDueAt), skipped_before: n - due.last_reminder_no - 1 } });
  summary.reminders += 1;
}

/**
 * DEC-22: peserta yang berstatus DEFERRED diingatkan SEKALI per penundaan, pada deferred_at + defer_reminder_ms.
 * Status tetap DEFERRED (tidak kembali ke DUE). Hanya berlaku bila slot berikutnya belum tiba (kalau sudah,
 * assessment ini sudah MISSED oleh advanceSlots).
 */
function issueDeferReminders(ctx, session, participant, now, summary) {
  const row = ctx.db.prepare(`SELECT * FROM assessments WHERE session_participant_id = ? AND status = 'DEFERRED'`)
    .get(participant.session_participant_id);
  if (!row || !row.deferred_at_utc) {
    return;
  }
  const remindAt = parseIso(row.deferred_at_utc) + session.defer_reminder_ms;
  if (now < remindAt) {
    return;
  }
  const exists = ctx.db.prepare(`SELECT 1 FROM reminders WHERE assessment_id = ? AND kind = 'DEFER' AND reminder_no = ?`)
    .get(row.assessment_id, row.defer_count);
  if (exists) {
    return;
  }
  const reminderId = newId('R', 10);
  ctx.db.prepare(`INSERT INTO reminders (reminder_id, assessment_id, kind, reminder_no, reminder_due_at_utc, created_at_utc)
      VALUES (?, ?, 'DEFER', ?, ?, ?)`).run(reminderId, row.assessment_id, row.defer_count, iso(remindAt), iso(now));
  audit(ctx, { actor: 'scheduler', type: 'defer_reminder_issued', sessionId: session.session_id,
    sessionParticipantId: participant.session_participant_id, entityId: row.assessment_id,
    detail: { reminder_id: reminderId, defer_no: row.defer_count, deferred_at_utc: row.deferred_at_utc,
      reminder_due_at_utc: iso(remindAt), defer_reminder_ms: session.defer_reminder_ms } });
  summary.reminders += 1;
}

function expireGrace(ctx, now, summary) {
  const rows = ctx.db.prepare(`SELECT a.*, s.session_id, s.ended_at_utc, s.close_grace_ms FROM assessments a
      JOIN session_participants sp ON sp.session_participant_id = a.session_participant_id
      JOIN sessions s ON s.session_id = sp.session_id
      WHERE s.status = 'CLOSED' AND a.status = 'IN_PROGRESS'`).all();
  for (const row of rows) {
    if (now > parseIso(row.ended_at_utc) + row.close_grace_ms) {
      markIncomplete(ctx, row, now);
      summary.incomplete += 1;
    }
  }
}

function markIncomplete(ctx, row, now) {
  ctx.db.prepare(`UPDATE assessments SET status = 'INCOMPLETE', status_reason = 'not_submitted_within_grace', closed_at_utc = ?
      WHERE assessment_id = ? AND status = 'IN_PROGRESS'`).run(iso(now), row.assessment_id);
  audit(ctx, { actor: 'scheduler', type: 'assessment_incomplete', sessionId: row.session_id,
    sessionParticipantId: row.session_participant_id, entityId: row.assessment_id,
    detail: { kind: row.kind, slot_index: row.slot_index, reason: 'not_submitted_within_grace' } });
}

/** Jadwal berikutnya (untuk tampilan countdown saja). */
function nextDueAt(session, participant, now) {
  if (session.status !== 'ACTIVE' || !participant.schedule_anchor_at_utc) {
    return null;
  }
  const anchor = parseIso(participant.schedule_anchor_at_utc);
  const k = Math.max(1, Math.floor((now - anchor) / session.period_ms) + 1);
  const due = anchor + k * session.period_ms;
  // DEC-23: jadwal yang jatuh pada/setelah batas waktu sesi tidak akan pernah ditawarkan.
  if (session.planned_end_at_utc && due >= parseIso(session.planned_end_at_utc)) {
    return null;
  }
  return iso(due);
}

module.exports = { tick, nextDueAt, markIncomplete };
