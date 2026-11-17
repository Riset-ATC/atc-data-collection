'use strict';

// DEC-23: durasi sesi + tutup otomatis, dan field shift. Fake clock; tidak menunggu 1 jam sungguhan.

const test = require('node:test');
const assert = require('node:assert/strict');
const sessions = require('../src/services/sessions');
const assessments = require('../src/services/assessments');
const reporting = require('../src/services/reporting');
const { MIN, makeCtx, setupTwoParticipants, completeCurrent, current, rows, runFor } = require('./helpers');

const iso = (ms) => new Date(ms).toISOString();

test('default 60 menit: planned_end = mulai + 60m; ditutup otomatis tepat pada batas, bukan sebelumnya', () => {
  const ctx = makeCtx();
  const { sessionId, A, B } = setupTwoParticipants(ctx);
  const t0 = ctx.clock.now();
  const started = sessions.startSession(ctx, sessionId);
  assert.equal(started.duration_ms, 60 * MIN);
  assert.equal(started.planned_end_at_utc, iso(t0 + 60 * MIN));

  completeCurrent(ctx, A.spId, { fillMs: 0 });           // anchor A = t0 → slot ke-4 tepat di t0+60m
  runFor(ctx, 60 * MIN - 1000);                          // t0 + 59:59
  assert.equal(sessions.getSession(ctx, sessionId).status, 'ACTIVE');

  runFor(ctx, 1000);                                     // t0 + 60:00
  const closed = sessions.getSession(ctx, sessionId);
  assert.equal(closed.status, 'CLOSED');
  assert.equal(closed.end_reason, 'duration_elapsed');
  assert.equal(closed.ended_at_utc, iso(t0 + 60 * MIN));

  // Slot yang jatuh tepat pada batas waktu (slot ke-4) tidak pernah dibuat.
  assert.deepEqual(rows(ctx, A.spId).map((r) => r.slot_index), [1, 2, 3]);
  // Baseline B yang belum dimulai → MISSED session_closed.
  const baselineB = ctx.db.prepare("SELECT status, status_reason FROM assessments WHERE session_participant_id = ? AND kind = 'BASELINE'")
    .get(B.spId);
  assert.deepEqual({ ...baselineB }, { status: 'MISSED', status_reason: 'session_closed' });

  const ev = ctx.db.prepare("SELECT actor, detail_json FROM audit_events WHERE type = 'session_closed'").get();
  assert.equal(ev.actor, 'scheduler');
  assert.equal(JSON.parse(ev.detail_json).reason, 'duration_elapsed');

  runFor(ctx, 30 * MIN);                                 // tidak ada apa pun setelah ditutup
  assert.deepEqual(rows(ctx, A.spId).map((r) => r.slot_index), [1, 2, 3]);
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE type = 'session_closed'").get().n, 1);
});

test('tutup otomatis: form IN_PROGRESS tetap boleh disimpan ≤ grace 5 menit (submitted_after_session_end)', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx, { durationMinutes: 30 });
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId);
  runFor(ctx, 15 * MIN);
  const a = current(ctx, A.spId);
  runFor(ctx, 13 * MIN);
  assessments.startAssessment(ctx, A.spId, a.assessment_id);
  runFor(ctx, 3 * MIN);                                  // lewat batas 30 menit
  assert.equal(sessions.getSession(ctx, sessionId).status, 'CLOSED');
  assert.equal(current(ctx, A.spId).status, 'IN_PROGRESS');
  const out = assessments.submitAssessment(ctx, A.spId, a.assessment_id, { kss_score: 6, sp7_score: 4 }, 'grace-auto-1');
  assert.equal(out.assessment.submitted_after_session_end, true);
});

test('next_due_at kosong bila jadwal berikutnya jatuh pada/setelah batas waktu sesi', () => {
  const ctx = makeCtx();
  const { sessionId, A } = setupTwoParticipants(ctx, { durationMinutes: 20 });
  sessions.startSession(ctx, sessionId);
  completeCurrent(ctx, A.spId, { fillMs: 0 });
  assert.notEqual(assessments.participantStatus(ctx, A.spId).next_due_at_utc, null, 'slot 1 (15m) < 20m');
  runFor(ctx, 15 * MIN);
  completeCurrent(ctx, A.spId, { fillMs: 0 });
  assert.equal(assessments.participantStatus(ctx, A.spId).next_due_at_utc, null, 'slot 2 (30m) ≥ batas 20m');
});

test('peneliti menutup lebih awal → end_reason researcher; scheduler tidak menutup ulang', () => {
  const ctx = makeCtx();
  const { sessionId } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  runFor(ctx, 10 * MIN);
  sessions.endSession(ctx, sessionId);
  runFor(ctx, 60 * MIN, 60 * 1000);
  const s = sessions.getSession(ctx, sessionId);
  assert.equal(s.end_reason, 'researcher');
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE type = 'session_closed'").get().n, 1);
});

test('sesi lama tanpa planned_end_at_utc (sebelum migrasi) tidak ditutup otomatis', () => {
  const ctx = makeCtx();
  const { sessionId } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  ctx.db.prepare('UPDATE sessions SET planned_end_at_utc = NULL WHERE session_id = ?').run(sessionId);
  runFor(ctx, 120 * MIN, 60 * 1000);
  assert.equal(sessions.getSession(ctx, sessionId).status, 'ACTIVE');
});

test('validasi durasi dan shift; MODE UJI boleh durasi dalam detik', () => {
  const ctx = makeCtx();
  for (const d of [0, 4, 721, 1.5, '60']) {
    assert.throws(() => sessions.createSession(ctx, { label: 'x', duration_minutes: d }), { code: 'invalid_input' }, `durasi ${d}`);
  }
  assert.equal(sessions.createSession(ctx, { label: 'x', duration_minutes: 90 }).duration_ms, 90 * MIN);
  assert.throws(() => sessions.createSession(ctx, { label: 'x', intervals: { session_duration_seconds: 30 } }),
    { code: 'test_mode_disabled' });

  for (const code of ['Budi', 'shift 1', 'SHIFT_1', 'A'.repeat(21)]) {
    assert.throws(() => sessions.createSession(ctx, { label: 'x', shift_code: code }), { code: 'invalid_input' }, code);
  }
  assert.throws(() => sessions.createSession(ctx, { label: 'x', shift_seq: 1 }), { code: 'invalid_input' }, 'seq tanpa code');
  assert.throws(() => sessions.createSession(ctx, { label: 'x', shift_code: 'SHIFT-1', shift_seq: 0 }), { code: 'invalid_input' });

  const testCtx = makeCtx({ testMode: true });
  const fast = sessions.createSession(testCtx, { label: 'cepat', intervals: { period_seconds: 30, reminder_interval_seconds: 5,
    close_grace_seconds: 10, session_duration_seconds: 90 } });
  assert.equal(fast.duration_ms, 90 * 1000);
});

test('shift (SHIFT-1 sesi 1 & 2, operator bertukar slot) tercatat di ekspor participants/assessments', () => {
  const ctx = makeCtx();
  const subA = sessions.createSubject(ctx).subject_id;
  const subB = sessions.createSubject(ctx).subject_id;
  const s1 = sessions.createSession(ctx, { label: 'Pagi', shift_code: 'SHIFT-1', shift_seq: 1 });
  sessions.addParticipant(ctx, s1.session_id, { subject_id: subA, slot_code: 'ATC-01' });
  sessions.addParticipant(ctx, s1.session_id, { subject_id: subB, slot_code: 'ATC-02' });
  const s2 = sessions.createSession(ctx, { label: 'Pagi', shift_code: 'SHIFT-1', shift_seq: 2 });
  sessions.addParticipant(ctx, s2.session_id, { subject_id: subA, slot_code: 'ATC-02' });
  sessions.addParticipant(ctx, s2.session_id, { subject_id: subB, slot_code: 'ATC-01' });

  sessions.startSession(ctx, s1.session_id);
  runFor(ctx, 60 * MIN, 60 * 1000);
  assert.equal(sessions.getSession(ctx, s1.session_id).status, 'CLOSED');
  sessions.startSession(ctx, s2.session_id);

  const csv = reporting.exportSessionCsv(ctx, s2.session_id, 'participants');
  const [header, ...lines] = csv.trim().split('\r\n');
  assert.ok(header.startsWith('session_participant_id,session_id,shift_code,shift_seq,subject_id,slot_code'));
  assert.ok(lines.every((l) => l.includes(',SHIFT-1,2,')));
  assert.ok(lines.some((l) => l.includes(`${subA},ATC-02`)), 'subjek A di slot ATC-02 pada sesi 2');
  assert.ok(reporting.exportSessionCsv(ctx, s1.session_id, 'assessments').includes('SHIFT-1,1'));
  assert.equal(reporting.exportSessionJson(ctx, s1.session_id).session.end_reason, 'duration_elapsed');
});
