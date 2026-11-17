'use strict';

// Tes aturan scheduler (CLAUDE.md §4, §10 butir 3–6, 8, 9) dengan fake clock.

const test = require('node:test');
const assert = require('node:assert/strict');
const sessions = require('../src/services/sessions');
const assessments = require('../src/services/assessments');
const scheduler = require('../src/services/scheduler');
const { MIN, makeCtx, setupTwoParticipants, completeCurrent, current, rows, runFor } = require('./helpers');

const iso = (ms) => new Date(ms).toISOString();

test('[3] dua peserta: baseline A lebih dulu dari B → anchor dan jadwal berbeda, independen', () => {
  const ctx = makeCtx();
  const { sessionId, A, B } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  const t0 = ctx.clock.now();

  completeCurrent(ctx, A.spId, { fillMs: 30 * 1000 });            // A submit di t0+30s
  ctx.clock.advance(4 * MIN);
  completeCurrent(ctx, B.spId, { fillMs: 30 * 1000 });            // B submit di t0+4m60s

  const pA = sessions.getParticipant(ctx, A.spId);
  const pB = sessions.getParticipant(ctx, B.spId);
  assert.equal(pA.schedule_anchor_at_utc, iso(t0 + 30 * 1000));
  assert.equal(pB.schedule_anchor_at_utc, iso(t0 + 5 * MIN));
  assert.notEqual(pA.schedule_anchor_at_utc, pB.schedule_anchor_at_utc);

  runFor(ctx, (15 * MIN + 30 * 1000) - (5 * MIN), 1000);          // sampai t0 + 15m30s
  assert.equal(current(ctx, A.spId).kind, 'PERIODIC');
  assert.equal(current(ctx, A.spId).scheduled_at_utc, iso(t0 + 15 * MIN + 30 * 1000));
  assert.equal(current(ctx, B.spId), null, 'B belum jatuh tempo');
  runFor(ctx, 4 * MIN + 30 * 1000);                                // sampai t0 + 20m
  assert.equal(current(ctx, B.spId).scheduled_at_utc, iso(t0 + 20 * MIN));
});

test('[4] tidak ada periodik sebelum baseline lengkap; tidak ada apa pun sebelum sesi aktif', () => {
  const ctx = makeCtx();
  const { sessionId, A, B } = setupTwoParticipants(ctx, { durationMinutes: 120 });
  runFor(ctx, 20 * MIN, 10 * 1000);
  assert.equal(current(ctx, A.spId), null, 'sesi DRAFT: tidak ada assessment');
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 61 * MIN, 10 * 1000);
  assert.equal(rows(ctx, B.spId).length, 0, 'B belum submit baseline → tidak ada slot periodik');
  assert.equal(current(ctx, B.spId).kind, 'BASELINE');
  assert.equal(assessments.participantStatus(ctx, B.spId).next_due_at_utc, null);
  assert.ok(rows(ctx, A.spId).length >= 4, 'A tetap berjalan');
});

test('[5] due tepat anchor+15m lalu +30m; submit terlambat tidak menggeser due berikutnya', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  const anchor = Date.parse(sessions.getParticipant(ctx, A.spId).schedule_anchor_at_utc);

  runFor(ctx, 15 * MIN - 1000);
  assert.equal(current(ctx, A.spId), null, '1 detik sebelum due: belum tersedia');
  runFor(ctx, 1000);
  const slot1 = current(ctx, A.spId);
  assert.equal(slot1.scheduled_at_utc, iso(anchor + 15 * MIN));
  assert.equal(slot1.available_at_utc, iso(anchor + 15 * MIN));

  runFor(ctx, 9 * MIN);                                             // submit terlambat 9+ menit
  completeCurrent(ctx, A.spId, { fillMs: 60 * 1000 });
  runFor(ctx, anchor + 30 * MIN - ctx.clock.now());
  const slot2 = current(ctx, A.spId);
  assert.equal(slot2.slot_index, 2);
  assert.equal(slot2.scheduled_at_utc, iso(anchor + 30 * MIN), 'due ke-2 tetap anchor+30m');
});

test('[6] reminder tepat due+2m, +4m, +6m selama belum START; berhenti setelah START', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  const anchor = Date.parse(sessions.getParticipant(ctx, A.spId).schedule_anchor_at_utc);
  const due = anchor + 15 * MIN;
  runFor(ctx, due - ctx.clock.now());
  const a = current(ctx, A.spId);

  runFor(ctx, 2 * MIN - 1000);
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM reminders').get().n, 0, 'belum ada reminder sebelum due+2m');
  runFor(ctx, 1000);
  runFor(ctx, 4 * MIN);
  const reminders = ctx.db.prepare('SELECT * FROM reminders WHERE assessment_id = ? ORDER BY reminder_no').all(a.assessment_id);
  assert.deepEqual(reminders.map((r) => r.reminder_due_at_utc), [iso(due + 2 * MIN), iso(due + 4 * MIN), iso(due + 6 * MIN)]);
  assert.deepEqual(reminders.map((r) => r.created_at_utc), [iso(due + 2 * MIN), iso(due + 4 * MIN), iso(due + 6 * MIN)]);

  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  runFor(ctx, 6 * MIN);
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM reminders WHERE assessment_id = ?').get(a.assessment_id).n, 3,
    'tidak ada reminder setelah START');
  assert.equal(ctx.db.prepare('SELECT reminder_count FROM assessments WHERE assessment_id = ?').get(a.assessment_id).reminder_count, 3);
});

test('[8a] slot lama belum dimulai saat slot baru tiba → MISSED superseded_by_next_slot, satu form saja', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const first = current(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const all = rows(ctx, A.spId);
  assert.equal(all[0].assessment_id, first.assessment_id);
  assert.equal(all[0].status, 'MISSED');
  assert.equal(all[0].status_reason, 'superseded_by_next_slot');
  assert.equal(all[1].status, 'DUE');
  const active = ctx.db.prepare(`SELECT COUNT(*) n FROM assessments WHERE session_participant_id = ?
      AND status IN ('DUE','DEFERRED','IN_PROGRESS')`).get(A.spId).n;
  assert.equal(active, 1);
  const remindersOld = ctx.db.prepare('SELECT MAX(reminder_no) m FROM reminders WHERE assessment_id = ?').get(first.assessment_id).m;
  runFor(ctx, 5 * MIN);
  assert.equal(ctx.db.prepare('SELECT MAX(reminder_no) m FROM reminders WHERE assessment_id = ?').get(first.assessment_id).m,
    remindersOld, 'reminder slot lama berhenti');
});

test('[8b] slot lama IN_PROGRESS saat slot baru tiba → form dipertahankan, slot baru MISSED overlap, tidak ada backlog', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const first = current(ctx, A.spId);
  assessments.startAssessment(ctx, A.spId, first.assessment_id);
  runFor(ctx, 16 * MIN);
  assert.equal(current(ctx, A.spId).assessment_id, first.assessment_id, 'form yang sedang dikerjakan tetap tampil');
  const all = rows(ctx, A.spId);
  assert.equal(all[1].status, 'MISSED');
  assert.equal(all[1].status_reason, 'overlap_with_in_progress');

  assessments.submitAssessment(ctx, A.spId, first.assessment_id, { kss_score: 6, sp7_score: 4 }, 'overlap-key-1');
  assert.equal(current(ctx, A.spId), null, 'setelah submit tidak muncul form tertunggak');
  const anchor = Date.parse(sessions.getParticipant(ctx, A.spId).schedule_anchor_at_utc);
  runFor(ctx, anchor + 45 * MIN - ctx.clock.now());
  assert.equal(current(ctx, A.spId).slot_index, 3);
});

test('[9] DEFERRED menghentikan reminder; resume → DUE tanpa rentetan reminder; transisi tercatat di audit', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const a = current(ctx, A.spId);
  const due = Date.parse(a.scheduled_at_utc);
  runFor(ctx, 2 * MIN);                                       // reminder #1
  assessments.deferAssessment(ctx, A.spId, a.assessment_id, { reason: 'tugas_operasional' });
  runFor(ctx, 7 * MIN);                                       // due+9m
  let count = ctx.db.prepare("SELECT COUNT(*) n FROM reminders WHERE assessment_id = ? AND kind = 'LATE_START'").get(a.assessment_id).n;
  assert.equal(count, 1, 'tidak ada reminder selama DEFERRED');

  assessments.resumeAssessment(ctx, A.spId, a.assessment_id); // DEFERRED → DUE pada due+9m
  scheduler.tick(ctx);
  count = ctx.db.prepare("SELECT COUNT(*) n FROM reminders WHERE assessment_id = ? AND kind = 'LATE_START'").get(a.assessment_id).n;
  assert.equal(count, 1, 'resume tidak menembakkan reminder tertunggak');
  runFor(ctx, 1 * MIN);                                       // due+10m → reminder no 5
  const last = ctx.db.prepare("SELECT * FROM reminders WHERE assessment_id = ? AND kind = 'LATE_START' ORDER BY reminder_no DESC").get(a.assessment_id);
  assert.equal(last.reminder_no, 5);
  assert.equal(last.reminder_due_at_utc, iso(due + 10 * MIN));

  assessments.deferAssessment(ctx, A.spId, a.assessment_id, { reason: 'lainnya', note: 'traffic padat' });
  assessments.startAssessment(ctx, A.spId, a.assessment_id); // DEFERRED → IN_PROGRESS
  assert.equal(current(ctx, A.spId).status, 'IN_PROGRESS');
  const types = ctx.db.prepare('SELECT type, detail_json FROM audit_events WHERE entity_id = ? ORDER BY event_id').all(a.assessment_id);
  const deferred = types.filter((t) => t.type === 'assessment_deferred').map((t) => JSON.parse(t.detail_json).reason);
  assert.deepEqual(deferred, ['tugas_operasional', 'lainnya']);
  assert.ok(types.some((t) => t.type === 'assessment_resumed'));
});

test('[9c] DEC-22: pengingat penundaan sekali pada deferred+5m, status tetap DEFERRED; lalu start dan submit', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);                                      // 10.15 DUE
  const a = current(ctx, A.spId);
  runFor(ctx, 1 * MIN);                                       // 10.16
  assessments.deferAssessment(ctx, A.spId, a.assessment_id, { reason: 'tugas_operasional' });
  const deferredAt = ctx.clock.now();
  const defers = () => ctx.db.prepare("SELECT * FROM reminders WHERE assessment_id = ? AND kind = 'DEFER'").all(a.assessment_id);

  runFor(ctx, 5 * MIN - 1000);                                // 10.20:59
  assert.equal(defers().length, 0, 'belum ada pengingat sebelum 5 menit');
  assert.equal(assessments.participantStatus(ctx, A.spId).reminder, null);

  runFor(ctx, 1000);                                          // 10.21
  assert.equal(defers().length, 1);
  assert.equal(defers()[0].reminder_due_at_utc, iso(deferredAt + 5 * MIN));
  assert.equal(current(ctx, A.spId).status, 'DEFERRED', 'status tetap DEFERRED');
  const st = assessments.participantStatus(ctx, A.spId);
  assert.equal(st.reminder.kind, 'DEFER');

  runFor(ctx, 3 * MIN);                                       // 10.24: tidak ada pengingat kedua
  assert.equal(defers().length, 1, 'hanya satu pengingat per penundaan');
  assert.equal(current(ctx, A.spId).status, 'DEFERRED');
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM reminders WHERE kind = 'LATE_START' AND assessment_id = ?").get(a.assessment_id).n, 0,
    'tidak ada reminder terlambat-mulai setelah ditunda sejak due+1m');

  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  assert.equal(current(ctx, A.spId).status, 'IN_PROGRESS');
  assert.equal(assessments.participantStatus(ctx, A.spId).reminder, null, 'tidak ada pengingat setelah start');
  runFor(ctx, 1 * MIN);
  const res = assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 5, sp7_score: 3 }, 'defer-flow-1');
  assert.equal(res.assessment.status, 'SUBMITTED');
  assert.ok(ctx.db.prepare("SELECT 1 FROM audit_events WHERE type = 'defer_reminder_issued' AND entity_id = ?").get(a.assessment_id));
});

test('[9d] pengingat penundaan tidak muncul bila slot berikutnya sudah tiba (DEFERRED → MISSED)', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const a = current(ctx, A.spId);
  runFor(ctx, 11 * MIN);                                      // due+11m
  assessments.deferAssessment(ctx, A.spId, a.assessment_id, { reason: 'tugas_operasional' });
  runFor(ctx, 5 * MIN);                                       // slot berikutnya (due+15m) tiba sebelum deferred+5m? due+16m
  const row = ctx.db.prepare('SELECT status, status_reason FROM assessments WHERE assessment_id = ?').get(a.assessment_id);
  assert.equal(row.status, 'MISSED');
  assert.equal(row.status_reason, 'superseded_by_next_slot');
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM reminders WHERE assessment_id = ? AND kind = 'DEFER'").get(a.assessment_id).n, 0);
});

test('[9b] DEFERRED → MISSED ketika slot berikutnya tiba', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const a = current(ctx, A.spId);
  assessments.deferAssessment(ctx, A.spId, a.assessment_id, { reason: 'tugas_operasional' });
  runFor(ctx, 15 * MIN);
  const row = ctx.db.prepare('SELECT status, status_reason FROM assessments WHERE assessment_id = ?').get(a.assessment_id);
  assert.deepEqual({ ...row }, { status: 'MISSED', status_reason: 'superseded_by_next_slot' });
});

test('akhir sesi: DUE → MISSED, tidak ada slot baru; IN_PROGRESS boleh submit ≤ 5 menit (ditandai), lewat → INCOMPLETE', () => {
  const ctx = makeCtx();
  const { sessionId, A, B } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  completeCurrent(ctx, B.spId);
  runFor(ctx, 15 * MIN);
  const a = current(ctx, A.spId);
  const b = current(ctx, B.spId);
  assessments.startAssessment(ctx, A.spId, a.assessment_id);  // A sedang mengisi, B belum mulai

  sessions.endSession(ctx, sessionId);
  assert.equal(ctx.db.prepare('SELECT status, status_reason FROM assessments WHERE assessment_id = ?').get(b.assessment_id).status_reason,
    'session_closed');
  runFor(ctx, 4 * MIN);
  const res = assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 7, sp7_score: 5 }, 'grace-key-01');
  assert.equal(res.assessment.status, 'SUBMITTED');
  assert.equal(res.assessment.submitted_after_session_end, true);

  runFor(ctx, 60 * MIN, 10 * 1000);
  const total = ctx.db.prepare("SELECT COUNT(*) n FROM assessments WHERE kind = 'PERIODIC'").get().n;
  assert.equal(total, 2, 'tidak ada slot baru setelah sesi ditutup');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM reminders WHERE created_at_utc > (SELECT ended_at_utc FROM sessions)').get().n, 0);
});

test('akhir sesi: IN_PROGRESS yang tidak disubmit dalam grace → INCOMPLETE; submit sesudahnya ditolak', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const a = current(ctx, A.spId);
  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  sessions.endSession(ctx, sessionId);
  ctx.clock.advance(5 * MIN + 1000);                          // tanpa tick: submit sendiri harus memeriksa grace
  assert.throws(() => assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 3, sp7_score: 2 }, 'late-key-001'),
    { code: 'grace_expired' });
  const row = ctx.db.prepare('SELECT status, status_reason FROM assessments WHERE assessment_id = ?').get(a.assessment_id);
  assert.deepEqual({ ...row }, { status: 'INCOMPLETE', status_reason: 'not_submitted_within_grace' });
});

test('scheduler idempoten: tick berulang pada waktu sama tidak menggandakan slot/reminder', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  ctx.clock.advance(17 * MIN);
  for (let i = 0; i < 5; i += 1) {
    scheduler.tick(ctx);
  }
  assert.equal(rows(ctx, A.spId).length, 1);
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM reminders').get().n, 1);
});
