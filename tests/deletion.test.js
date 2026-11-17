'use strict';

// DEC-24: hapus permanen subject_id dan sesi. Memastikan tidak ada data yatim dan skor tidak tersisa di audit log.

const test = require('node:test');
const assert = require('node:assert/strict');
const sessions = require('../src/services/sessions');
const deletion = require('../src/services/deletion');
const pvt = require('../src/services/pvt');
const fs = require('node:fs');
const path = require('node:path');
const { MIN, FIXTURES, RESEARCHER_KEY, makeCtx, setupTwoParticipants, completeCurrent, runFor, startHttp } = require('./helpers');

const n = (ctx, table) => ctx.db.prepare(`SELECT COUNT(*) AS n FROM ${table}`).get().n;

/** Sesi CLOSED berisi baseline+periodik+reminder, PVT (diterima dan ditolak), dan tautan rekaman. */
function seedClosedSession(ctx) {
  const s = setupTwoParticipants(ctx);
  sessions.startSession(ctx, s.sessionId);
  completeCurrent(ctx, s.A.spId);
  completeCurrent(ctx, s.B.spId);
  runFor(ctx, 18 * MIN, 5000);
  sessions.endSession(ctx, s.sessionId);

  const tpl = fs.readFileSync(path.join(FIXTURES, 'pvt-template.json'), 'utf8');
  const started = new Date(ctx.clock.now() - 5 * MIN).toISOString();
  const ended = new Date(ctx.clock.now() - 2 * MIN).toISOString();
  const payload = (subject, runId) => JSON.parse(tpl.replace('{{RUN_ID}}', runId).replace('{{SUBJECT_ID}}', subject)
    .replace('{{SESSION_ID}}', s.sessionId).replace('{{PHASE}}', 'PRE').replace('{{STARTED}}', started).replace('{{ENDED}}', ended));
  pvt.importPvtResult(ctx, payload(s.A.subjectId, 'run-a'), { via: 'test' });
  pvt.importPvtResult(ctx, { ...payload('SUB-TIDAKADA', 'run-x') }, { via: 'test' });   // ditolak → integration_rejections
  ctx.db.prepare(`INSERT INTO recording_links (link_id, session_id, test_id, run_id, clock_note, linked_at_utc)
      VALUES ('RL-1', ?, 'manual', 'r1', 'x', ?)`).run(s.sessionId, new Date(ctx.clock.now()).toISOString());
  return s;
}

test('hapus sesi CLOSED: semua baris terkait hilang, subjek tetap ada, skor tidak tersisa di audit, tombstone ditulis', () => {
  const ctx = makeCtx();
  const s = seedClosedSession(ctx);
  const other = setupTwoParticipants(ctx, { label: 'Sesi lain' });
  assert.ok(n(ctx, 'assessments') > 0 && n(ctx, 'pvt_results') === 1 && n(ctx, 'integration_rejections') === 1);
  assert.ok(ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE detail_json LIKE '%kss_score%'").get().n > 0);

  const out = deletion.deleteSession(ctx, s.sessionId, { confirm: s.sessionId });
  assert.equal(out.deleted, true);
  assert.equal(out.removed.pvt_results, 1);
  assert.ok(out.removed.assessments >= 4);

  assert.equal(sessions.getSession(ctx, s.sessionId), null);
  for (const t of ['pvt_results', 'pvt_trials', 'integration_rejections', 'recording_links', 'reminders']) {
    assert.equal(n(ctx, t), 0, t);
  }
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM session_participants WHERE session_id = ?').get(s.sessionId).n, 0);
  assert.ok(sessions.getSession(ctx, other.sessionId), 'sesi lain utuh');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM session_participants WHERE session_id = ?').get(other.sessionId).n, 2);
  assert.ok(sessions.getSubject(ctx, s.A.subjectId), 'subject_id tidak ikut terhapus');

  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM audit_events WHERE session_id = ?').get(s.sessionId).n, 0);
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE detail_json LIKE '%kss_score%'").get().n, 0, 'tidak ada skor tersisa');
  const tomb = ctx.db.prepare("SELECT * FROM audit_events WHERE type = 'session_deleted'").get();
  assert.equal(tomb.entity_id, s.sessionId);
  assert.equal(tomb.session_id, null);
  assert.ok(!tomb.detail_json.includes('kss_score'));
  assert.equal(JSON.parse(tomb.detail_json).removed.pvt_results, 1);
  assert.equal(ctx.db.prepare('PRAGMA foreign_key_check').all().length, 0, 'tidak ada baris yatim');
});

test('hapus sesi: wajib konfirmasi yang cocok; ACTIVE ditolak; tak dikenal 404; DRAFT boleh', () => {
  const ctx = makeCtx();
  const { sessionId } = setupTwoParticipants(ctx);
  for (const body of [undefined, {}, { confirm: 'S-SALAH' }, { confirm: true }]) {
    assert.throws(() => deletion.deleteSession(ctx, sessionId, body), { code: 'confirmation_required' });
  }
  sessions.startSession(ctx, sessionId);
  assert.throws(() => deletion.deleteSession(ctx, sessionId, { confirm: sessionId }), { code: 'session_active' });
  assert.ok(sessions.getSession(ctx, sessionId), 'sesi ACTIVE tetap ada');
  assert.throws(() => deletion.deleteSession(ctx, 'S-NOPE', { confirm: 'S-NOPE' }), { code: 'session_not_found' });

  const draft = setupTwoParticipants(ctx, { label: 'draft' });
  assert.equal(deletion.deleteSession(ctx, draft.sessionId, { confirm: draft.sessionId }).deleted, true);
  assert.equal(n(ctx, 'sessions'), 1);
});

test('token peserta dari sesi terhapus tidak berlaku lagi', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  sessions.startSession(ctx, s.sessionId);
  sessions.endSession(ctx, s.sessionId);
  assert.ok(sessions.resolveToken(ctx, s.A.token));
  deletion.deleteSession(ctx, s.sessionId, { confirm: s.sessionId });
  assert.equal(sessions.resolveToken(ctx, s.A.token), null);
});

test('hapus subject_id: ditolak bila masih di sesi; boleh setelah sesinya dihapus; subjek lain tidak terpengaruh', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  assert.throws(() => deletion.deleteSubject(ctx, s.A.subjectId, {}), { code: 'confirmation_required' });
  assert.throws(() => deletion.deleteSubject(ctx, s.A.subjectId, { confirm: s.A.subjectId }), { code: 'subject_in_use' });
  assert.ok(sessions.getSubject(ctx, s.A.subjectId));

  const free = sessions.createSubject(ctx, { note: 'kelompok A' }).subject_id;
  assert.equal(deletion.deleteSubject(ctx, free, { confirm: free }).deleted, true);
  assert.equal(sessions.getSubject(ctx, free), null);
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE type = 'subject_created' AND entity_id = ?").get(free).n, 0,
    'catatan subjek ikut terhapus dari audit');
  assert.ok(ctx.db.prepare("SELECT 1 FROM audit_events WHERE type = 'subject_deleted' AND entity_id = ?").get(free));
  assert.throws(() => deletion.deleteSubject(ctx, free, { confirm: free }), { code: 'subject_not_found' });

  sessions.startSession(ctx, s.sessionId);
  sessions.endSession(ctx, s.sessionId);
  deletion.deleteSession(ctx, s.sessionId, { confirm: s.sessionId });
  assert.equal(deletion.deleteSubject(ctx, s.A.subjectId, { confirm: s.A.subjectId }).deleted, true);
  assert.ok(sessions.getSubject(ctx, s.B.subjectId), 'subjek B utuh');
  assert.equal(ctx.db.prepare('PRAGMA foreign_key_check').all().length, 0);
});

test('HTTP: hanya peneliti yang boleh menghapus; token peserta dan tanpa kunci ditolak', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const s = setupTwoParticipants(ctx);
  sessions.startSession(ctx, s.sessionId);
  sessions.endSession(ctx, s.sessionId);
  const R = { token: RESEARCHER_KEY };

  for (const url of [`/api/sessions/${s.sessionId}/delete`, `/api/subjects/${s.A.subjectId}/delete`]) {
    assert.equal((await srv.request('POST', url, { body: { confirm: 'x' } })).status, 401, 'tanpa kunci');
    assert.equal((await srv.request('POST', url, { token: s.A.token, body: { confirm: 'x' } })).status, 401, 'token peserta');
  }
  assert.equal((await srv.request('POST', `/api/sessions/${s.sessionId}/delete`, { ...R, body: { confirm: 'salah' } })).status, 400);
  const inUse = await srv.request('POST', `/api/subjects/${s.A.subjectId}/delete`, { ...R, body: { confirm: s.A.subjectId } });
  assert.equal(inUse.status, 409);
  assert.equal(inUse.json.error.code, 'subject_in_use');
  assert.ok(sessions.getSession(ctx, s.sessionId), 'belum ada yang terhapus');

  const ok = await srv.request('POST', `/api/sessions/${s.sessionId}/delete`, { ...R, body: { confirm: s.sessionId } });
  assert.equal(ok.status, 200);
  assert.equal(sessions.getSession(ctx, s.sessionId), null);
  assert.equal((await srv.request('POST', `/api/subjects/${s.A.subjectId}/delete`, { ...R, body: { confirm: s.A.subjectId } })).status, 200);
});
