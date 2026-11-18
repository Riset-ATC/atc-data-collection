'use strict';

const { AppError, iso, parseIso } = require('../util');
const { requireSession, listParticipants } = require('./sessions');
const { publicAssessment } = require('./assessments');
const { nextDueAt } = require('./scheduler');
const { pvtStatusFor } = require('./pvt');
const { listEvents } = require('./audit');

/** Status sesi untuk dashboard peneliti: dua panel peserta terpisah. */
function sessionStatus(ctx, sessionId) {
  const now = ctx.clock.now();
  const session = requireSession(ctx, sessionId);
  const participants = listParticipants(ctx, sessionId).map((p) => {
    const assessments = ctx.db.prepare('SELECT * FROM assessments WHERE session_participant_id = ? ORDER BY kind, slot_index')
      .all(p.session_participant_id);
    const current = assessments.find((a) => ['DUE', 'DEFERRED', 'IN_PROGRESS'].includes(a.status)) || null;
    const counts = {};
    for (const a of assessments) {
      counts[a.status] = (counts[a.status] || 0) + 1;
    }
    const baseline = assessments.find((a) => a.kind === 'BASELINE');
    const lastSeen = parseIso(p.last_seen_at_utc);
    let scheduleState = 'WAITING_SESSION';
    if (session.status === 'ACTIVE') {
      scheduleState = p.schedule_anchor_at_utc ? 'SCHEDULED' : 'WAITING_BASELINE';
    } else if (session.status === 'CLOSED') {
      scheduleState = 'CLOSED';
    }
    return {
      session_participant_id: p.session_participant_id,
      subject_id: p.subject_id,
      slot_code: p.slot_code,
      online: lastSeen !== null && now - lastSeen <= ctx.config.onlineWindowMs,
      last_seen_at_utc: p.last_seen_at_utc,
      baseline_status: baseline ? baseline.status : 'NOT_AVAILABLE',
      baseline_submitted_at_utc: p.baseline_submitted_at_utc,
      schedule_state: scheduleState,
      schedule_anchor_at_utc: p.schedule_anchor_at_utc,
      next_due_at_utc: current ? null : nextDueAt(session, p, now),
      current: publicAssessment(current),
      counts,
      recent: assessments.filter((a) => a.status !== 'DUE').slice(-6).map(publicAssessment),
      pvt: pvtStatusFor(ctx, p.session_participant_id)
    };
  });
  const rejections = ctx.db.prepare('SELECT COUNT(*) AS n FROM integration_rejections WHERE session_id = ?').get(sessionId).n;
  return {
    server_time_utc: iso(now),
    session: { ...session, test_mode: Boolean(session.test_mode),
      grace_until_utc: session.ended_at_utc ? iso(parseIso(session.ended_at_utc) + session.close_grace_ms) : null },
    participants,
    pvt_rejections: rejections,
    recordings: ctx.db.prepare('SELECT * FROM recording_links WHERE session_id = ? ORDER BY linked_at_utc').all(sessionId),
    shift: session.shift_id ? ctx.db.prepare(`SELECT shift_id, label, status, scheduled_start_at_utc, started_at_utc, ended_at_utc
        FROM shifts WHERE shift_id = ?`).get(session.shift_id) || null : null
  };
}

const TABLES = {
  participants: (ctx, id) => ctx.db.prepare(`SELECT sp.session_participant_id, sp.session_id, s.shift_code, s.shift_seq,
      sp.subject_id, sp.slot_code, sp.added_at_utc, sp.baseline_submitted_at_utc, sp.schedule_anchor_at_utc, sp.last_seen_at_utc,
      s.started_at_utc AS session_started_at_utc, s.planned_end_at_utc AS session_planned_end_at_utc,
      s.ended_at_utc AS session_ended_at_utc, s.end_reason AS session_end_reason, s.duration_ms AS session_duration_ms
      FROM session_participants sp JOIN sessions s ON s.session_id = sp.session_id
      WHERE sp.session_id = ? ORDER BY sp.slot_code`).all(id),
  assessments: (ctx, id) => ctx.db.prepare(`SELECT s.session_id, s.shift_code, s.shift_seq, sp.subject_id, a.session_participant_id, sp.slot_code,
      a.assessment_id, a.kind, a.slot_index, sp.schedule_anchor_at_utc, a.scheduled_at_utc, a.available_at_utc, a.status,
      a.status_reason, a.started_at_utc, a.submitted_at_utc, a.closed_at_utc, a.kss_score, a.sp7_score, a.reminder_count,
      a.deferred_at_utc, a.deferred_reason, a.deferred_note, a.defer_count, a.resumed_at_utc, a.submitted_after_session_end,
      CASE WHEN a.submitted_at_utc IS NOT NULL AND a.started_at_utc IS NOT NULL
        THEN CAST(ROUND((julianday(a.submitted_at_utc) - julianday(a.started_at_utc)) * 86400000) AS INTEGER) END AS fill_duration_ms,
      CASE WHEN a.started_at_utc IS NOT NULL
        THEN CAST(ROUND((julianday(a.started_at_utc) - julianday(a.scheduled_at_utc)) * 86400000) AS INTEGER) END AS start_delay_ms,
      a.client_started_at, a.client_submitted_at, s.test_mode
      FROM assessments a JOIN session_participants sp ON sp.session_participant_id = a.session_participant_id
      JOIN sessions s ON s.session_id = sp.session_id WHERE sp.session_id = ?
      ORDER BY sp.slot_code, a.kind, a.slot_index`).all(id),
  reminders: (ctx, id) => ctx.db.prepare(`SELECT sp.session_id, sp.subject_id, sp.slot_code, r.assessment_id, r.reminder_id,
      r.kind, r.reminder_no, r.reminder_due_at_utc, r.created_at_utc, r.displayed_ack_at_utc
      FROM reminders r JOIN assessments a ON a.assessment_id = r.assessment_id
      JOIN session_participants sp ON sp.session_participant_id = a.session_participant_id
      WHERE sp.session_id = ? ORDER BY sp.slot_code, r.reminder_due_at_utc`).all(id),
  pvt_results: (ctx, id) => ctx.db.prepare(`SELECT r.pvt_result_id, r.pvt_run_id, r.source_system, r.shift_id, r.session_id, r.subject_id,
      r.session_participant_id, r.phase, r.status, r.test_started_at_utc, r.test_ended_at_utc, r.duration_s, r.protocol_name,
      r.protocol_version, r.validation_status, r.n_trials, r.median_rt_ms, r.mean_rt_ms, r.lapses, r.false_starts, r.timeouts,
      r.mean_inv_rt, r.slowest10_inv_rt, r.fastest10_rt_ms, r.performance_score, r.flags_json,
      r.received_at_utc, r.received_via, r.source_file FROM pvt_results r WHERE (r.session_id = ? OR (r.shift_id IS NOT NULL AND r.shift_id = (SELECT shift_id FROM sessions WHERE session_id = ?)
        AND r.subject_id IN (SELECT subject_id FROM session_participants WHERE session_id = ?)))
      ORDER BY r.subject_id, r.phase, r.received_at_utc`).all(id, id, id),
  pvt_trials: (ctx, id) => ctx.db.prepare(`SELECT r.shift_id, r.session_id, r.subject_id, r.phase, r.pvt_run_id, t.trial_index,
      t.stimulus_onset_ms, t.response_ms, t.rt_ms, t.outcome FROM pvt_trials t
      JOIN pvt_results r ON r.pvt_result_id = t.pvt_result_id WHERE (r.session_id = ? OR (r.shift_id IS NOT NULL AND r.shift_id = (SELECT shift_id FROM sessions WHERE session_id = ?)
        AND r.subject_id IN (SELECT subject_id FROM session_participants WHERE session_id = ?)))
      ORDER BY r.subject_id, r.phase, t.trial_index`).all(id, id, id),
  pvt_rejections: (ctx, id) => ctx.db.prepare(`SELECT * FROM integration_rejections WHERE session_id = ? ORDER BY rejection_id`).all(id),
  recordings: (ctx, id) => ctx.db.prepare('SELECT * FROM recording_links WHERE session_id = ? ORDER BY linked_at_utc').all(id),
  events: (ctx, id) => ctx.db.prepare(`SELECT event_id, at_utc, actor, session_id, session_participant_id, entity_id, type, detail_json
      FROM audit_events WHERE session_id = ? ORDER BY event_id`).all(id)
};

function exportSessionJson(ctx, sessionId) {
  const session = requireSession(ctx, sessionId);
  const out = {
    export_format: 'atc-questionnaire-export.v1',
    exported_at_utc: iso(ctx.clock.now()),
    notes: [
      'Semua timestamp *_utc adalah waktu server (UTC). client_* adalah jam perangkat peserta dan tidak tepercaya.',
      'submitted_at_utc = saat server menyimpan jawaban, bukan saat layar disentuh.',
      'Data PVT berasal dari sistem PVT terpisah dan disimpan apa adanya; tidak divalidasi oleh sistem ini.',
      session.test_mode ? 'MODE UJI: interval sesi ini dipercepat dan TIDAK sesuai protokol 15/2/5 menit.' : 'Interval protokol: 15 menit / reminder 2 menit / grace 5 menit.'
    ],
    session: { ...session, test_mode: Boolean(session.test_mode) }
  };
  for (const [name, query] of Object.entries(TABLES)) {
    out[name] = query(ctx, sessionId);
  }
  out.events = out.events.map((e) => ({ ...e, detail: JSON.parse(e.detail_json), detail_json: undefined }));
  out.pvt_results = out.pvt_results.map((r) => ({ ...r, flags: JSON.parse(r.flags_json), flags_json: undefined }));
  return out;
}

function exportSessionCsv(ctx, sessionId, table) {
  requireSession(ctx, sessionId);
  const query = TABLES[table];
  if (!query) {
    throw new AppError(400, 'invalid_input', `table harus salah satu: ${Object.keys(TABLES).join(', ')}`);
  }
  return toCsv(query(ctx, sessionId));
}

function toCsv(rows) {
  if (rows.length === 0) {
    return '';
  }
  const headers = Object.keys(rows[0]);
  const lines = [headers.join(',')];
  for (const row of rows) {
    lines.push(headers.map((h) => csvCell(row[h])).join(','));
  }
  return `${lines.join('\r\n')}\r\n`;
}

function csvCell(value) {
  if (value === null || value === undefined) {
    return '';
  }
  let text = String(value);
  // Cegah formula injection di spreadsheet.
  if (typeof value === 'string' && /^[=+@\t\r-]/.test(text) && !/^-?\d/.test(text)) {
    text = `'${text}`;
  }
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

module.exports = { sessionStatus, exportSessionJson, exportSessionCsv, listEvents, CSV_TABLES: Object.keys(TABLES) };
