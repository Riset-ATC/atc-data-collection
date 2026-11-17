'use strict';

// CLAUDE.md §10 butir 7 dan 10.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const sessions = require('../src/services/sessions');
const assessments = require('../src/services/assessments');
const scheduler = require('../src/services/scheduler');
const { createFakeClock } = require('../src/clock');
const { MIN, makeCtx, setupTwoParticipants, completeCurrent, current, rows, runFor } = require('./helpers');

function startedBaseline() {
  const ctx = makeCtx();
  const setup = setupTwoParticipants(ctx);
  sessions.startSession(ctx, setup.sessionId);
  return { ctx, ...setup, a: current(ctx, setup.A.spId) };
}

test('[7] started_at dicatat sekali; start ulang idempoten dan tidak menimpa', () => {
  const { ctx, A, a } = startedBaseline();
  const first = assessments.startAssessment(ctx, A.spId, a.assessment_id);
  ctx.clock.advance(45 * 1000);
  const second = assessments.startAssessment(ctx, A.spId, a.assessment_id);
  assert.equal(first.already_started, false);
  assert.equal(second.already_started, true);
  assert.equal(second.assessment.started_at_utc, first.assessment.started_at_utc);
  const n = ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE type = 'assessment_started'").get().n;
  assert.equal(n, 1);
});

test('[7] submitted_at dari jam server, bukan client_time', () => {
  const { ctx, A, a } = startedBaseline();
  assessments.startAssessment(ctx, A.spId, a.assessment_id, { client_time: '2000-01-01T00:00:00.000Z' });
  ctx.clock.advance(30 * 1000);
  const res = assessments.submitAssessment(ctx, A.spId, a.assessment_id,
    { kss_score: 4, sp7_score: 2, client_time: '2000-01-01T00:00:30.000Z' }, 'srv-time-key');
  assert.equal(res.assessment.submitted_at_utc, new Date(ctx.clock.now()).toISOString());
  const row = ctx.db.prepare('SELECT client_submitted_at FROM assessments WHERE assessment_id = ?').get(a.assessment_id);
  assert.equal(row.client_submitted_at, '2000-01-01T00:00:30.000Z', 'client_time disimpan terpisah sebagai metadata');
});

test('[7] skor di luar 1–9 / 1–7 atau bukan bilangan bulat ditolak', () => {
  const { ctx, A, a } = startedBaseline();
  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  const bad = [
    { kss_score: 0, sp7_score: 3 }, { kss_score: 10, sp7_score: 3 }, { kss_score: 5, sp7_score: 0 },
    { kss_score: 5, sp7_score: 8 }, { kss_score: 5.5, sp7_score: 3 }, { kss_score: '5', sp7_score: 3 },
    { kss_score: 5 }, { sp7_score: 3 }, {}
  ];
  for (const body of bad) {
    assert.throws(() => assessments.submitAssessment(ctx, A.spId, a.assessment_id, body, 'bad-score-key'),
      { code: 'invalid_score' }, JSON.stringify(body));
  }
  assert.equal(current(ctx, A.spId).status, 'IN_PROGRESS');
  for (const [kss, sp7] of [[1, 1], [9, 7]]) {
    const ctx2 = startedBaseline();
    assessments.startAssessment(ctx2.ctx, ctx2.A.spId, ctx2.a.assessment_id);
    assert.equal(assessments.submitAssessment(ctx2.ctx, ctx2.A.spId, ctx2.a.assessment_id,
      { kss_score: kss, sp7_score: sp7 }, 'edge-score-key').assessment.status, 'SUBMITTED');
  }
});

test('[7] tidak bisa submit sebelum Mulai Mengisi; Idempotency-Key wajib', () => {
  const { ctx, A, a } = startedBaseline();
  assert.throws(() => assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 5, sp7_score: 3 }, 'no-start-key'),
    { code: 'not_started' });
  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  assert.throws(() => assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 5, sp7_score: 3 }, undefined),
    { code: 'idempotency_key_required' });
});

test('[7] double submit / retry tidak menduplikasi; retry identik mengembalikan hasil yang sama', () => {
  const { ctx, A, a } = startedBaseline();
  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  const first = assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 5, sp7_score: 3 }, 'retry-key-0001');
  ctx.clock.advance(3000);
  const retry = assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 5, sp7_score: 3 }, 'retry-key-0001');
  assert.equal(retry.replayed, true);
  assert.equal(retry.assessment.submitted_at_utc, first.assessment.submitted_at_utc);
  assert.throws(() => assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 6, sp7_score: 3 }, 'retry-key-0001'),
    { code: 'already_submitted' });
  assert.throws(() => assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 5, sp7_score: 3 }, 'other-key-0002'),
    { code: 'already_submitted' });
  const n = ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE type = 'assessment_submitted'").get().n;
  assert.equal(n, 1);
});

test('tidak ada skor default: assessment baru tidak memiliki skor terisi', () => {
  const { ctx, A } = startedBaseline();
  const row = ctx.db.prepare('SELECT kss_score, sp7_score FROM assessments WHERE session_participant_id = ?').get(A.spId);
  assert.equal(row.kss_score, null);
  assert.equal(row.sp7_score, null);
});

test('[10] restart backend: jadwal dan status dipulihkan dari file DB; slot terlewat saat mati → MISSED tanpa backlog', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'q-restart-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, 'q.sqlite');
  const clock = createFakeClock();

  let ctx = makeCtx({ dbPath, clock });
  const { sessionId, A } = setupTwoParticipants(ctx, { durationMinutes: 120 });
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const slot1 = current(ctx, A.spId);
  const anchor = sessions.getParticipant(ctx, A.spId).schedule_anchor_at_utc;
  ctx.db.close();                                            // backend mati

  clock.advance(47 * MIN);                                   // mati melewati slot 2 dan 3
  ctx = makeCtx({ dbPath, clock });                          // backend hidup lagi
  assert.equal(sessions.getParticipant(ctx, A.spId).schedule_anchor_at_utc, anchor, 'anchor tetap');
  scheduler.tick(ctx);
  const all = rows(ctx, A.spId);
  assert.deepEqual(all.map((r) => [r.slot_index, r.status, r.status_reason]), [
    [1, 'MISSED', 'superseded_by_next_slot'],
    [2, 'MISSED', 'not_offered_backend_offline'],
    [3, 'MISSED', 'not_offered_backend_offline'],
    [4, 'DUE', null]
  ]);
  assert.notEqual(current(ctx, A.spId).assessment_id, slot1.assessment_id);
  const reminders = ctx.db.prepare('SELECT * FROM reminders WHERE assessment_id = ?').all(current(ctx, A.spId).assessment_id);
  assert.ok(reminders.length <= 1, 'reminder terlewat tidak ditembakkan beruntun');
  ctx.db.close();
});

test('[10] refresh/reconnect: status IN_PROGRESS dipulihkan dari server', () => {
  const { ctx, A, a } = startedBaseline();
  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  const afterRefresh = assessments.participantStatus(ctx, A.spId);
  assert.equal(afterRefresh.current.assessment_id, a.assessment_id);
  assert.equal(afterRefresh.current.status, 'IN_PROGRESS');
});
