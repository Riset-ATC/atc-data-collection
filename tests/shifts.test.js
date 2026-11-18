'use strict';

// DEC-27: shift = dua sesi; waktu mulai hanya jadwal; Mulai shift → sesi 1 dari tablet; sesi 2 manual; shift selesai otomatis.

const test = require('node:test');
const assert = require('node:assert/strict');
const sessions = require('../src/services/sessions');
const tablets = require('../src/services/tablets');
const shifts = require('../src/services/shifts');
const deletion = require('../src/services/deletion');
const reporting = require('../src/services/reporting');
const { MIN, RESEARCHER_KEY, makeCtx, runFor, startHttp, completeCurrent } = require('./helpers');

function twoTablets(ctx) {
  const t1 = tablets.addTablet(ctx).tablet_code;
  const t2 = tablets.addTablet(ctx).tablet_code;
  const subA = sessions.createSubject(ctx).subject_id;
  const subB = sessions.createSubject(ctx).subject_id;
  tablets.assignSubject(ctx, t1, subA);
  tablets.assignSubject(ctx, t2, subB);
  return { t1, t2, subA, subB };
}

const sessionOf = (ctx, shift, seq) => sessions.getSession(ctx, shift.sessions[seq - 1].session_id);

test('buat shift: dua sesi DRAFT bernomor 1/2 dengan durasi sama; jadwal disimpan tetapi tidak memulai apa pun', () => {
  const ctx = makeCtx();
  twoTablets(ctx);
  const scheduled = new Date(ctx.clock.now() + 10 * MIN).toISOString();
  const sh = shifts.createShift(ctx, { label: 'Shift Pagi', scheduled_start_at_utc: scheduled, session_duration_minutes: 30 });
  assert.equal(sh.status, 'PLANNED');
  assert.equal(sh.scheduled_start_at_utc, scheduled);
  assert.equal(sh.session_duration_ms, 30 * MIN);
  assert.deepEqual(sh.sessions.map((s) => [s.shift_seq, s.status, s.label]), [[1, 'DRAFT', 'Shift Pagi - Sesi 1'], [2, 'DRAFT', 'Shift Pagi - Sesi 2']]);
  const s1 = sessionOf(ctx, sh, 1);
  assert.equal(s1.shift_id, sh.shift_id);
  assert.equal(s1.shift_sessions, 2);
  runFor(ctx, 20 * MIN, 60 * 1000);                                   // lewat jadwal
  assert.equal(shifts.getShift(ctx, sh.shift_id).status, 'PLANNED', 'jadwal saja: tidak mulai sendiri');
  assert.equal(sessionOf(ctx, sh, 1).status, 'DRAFT');
});

test('validasi shift: label wajib, jadwal ISO UTC, durasi mengikuti aturan sesi', () => {
  const ctx = makeCtx();
  assert.throws(() => shifts.createShift(ctx, {}), { code: 'invalid_input' });
  assert.throws(() => shifts.createShift(ctx, { label: 'x', scheduled_start_at_utc: '2026-11-18 08:00' }), { code: 'invalid_input' });
  assert.throws(() => shifts.createShift(ctx, { label: 'x', session_duration_minutes: 2 }), { code: 'invalid_input' });
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM shifts').get().n, 0, 'gagal → tidak ada shift/sesi setengah jadi');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM sessions').get().n, 0);
});

test('ALUR SHIFT: Mulai shift → sesi 1 dari tablet; sesi 2 manual setelah tukar; sesi 2 selesai → shift selesai & tablet kosong', () => {
  const ctx = makeCtx();
  const x = twoTablets(ctx);
  const sh = shifts.createShift(ctx, { label: 'Shift 1', session_duration_minutes: 60 });
  const started = shifts.startShift(ctx, sh.shift_id);
  assert.equal(started.status, 'ACTIVE');
  assert.deepEqual(started.sessions.map((s) => s.status), ['ACTIVE', 'DRAFT']);
  const s1 = sessionOf(ctx, started, 1);
  const p1 = ctx.db.prepare('SELECT slot_code, subject_id FROM session_participants WHERE session_id = ? ORDER BY slot_code').all(s1.session_id);
  assert.deepEqual(p1.map((r) => [r.slot_code, r.subject_id]), [[x.t1, x.subA], [x.t2, x.subB]]);

  assert.throws(() => shifts.startNextSession(ctx, sh.shift_id), { code: 'session_running' });
  assert.throws(() => sessions.startSession(ctx, started.sessions[1].session_id), { code: 'previous_session_open' });

  runFor(ctx, 60 * MIN, 30 * 1000);                                   // sesi 1 ditutup otomatis
  let now = shifts.describeShift(ctx, shifts.getShift(ctx, sh.shift_id));
  assert.equal(now.status, 'ACTIVE', 'shift tetap berjalan di antara sesi');
  assert.deepEqual(now.sessions.map((s) => s.status), ['CLOSED', 'DRAFT']);
  runFor(ctx, 10 * MIN, 60 * 1000);
  assert.equal(sessionOf(ctx, now, 2).status, 'DRAFT', 'sesi 2 tidak mulai sendiri');
  assert.equal(tablets.listTablets(ctx)[0].subject_id, x.subA, 'tablet belum dikosongkan setelah sesi 1');

  tablets.swapSubjects(ctx, x.t1, x.t2);                              // operator bertukar tempat
  now = shifts.startNextSession(ctx, sh.shift_id);
  assert.deepEqual(now.sessions.map((s) => s.status), ['CLOSED', 'ACTIVE']);
  const p2 = ctx.db.prepare('SELECT slot_code, subject_id FROM session_participants WHERE session_id = ? ORDER BY slot_code')
    .all(now.sessions[1].session_id);
  assert.deepEqual(p2.map((r) => [r.slot_code, r.subject_id]), [[x.t1, x.subB], [x.t2, x.subA]]);
  assert.deepEqual(now.participants.sort(), [x.subA, x.subB].sort());

  runFor(ctx, 60 * MIN, 30 * 1000);                                   // sesi 2 ditutup otomatis → shift selesai
  const done = shifts.getShift(ctx, sh.shift_id);
  assert.equal(done.status, 'CLOSED');
  assert.equal(done.end_reason, 'completed');
  assert.deepEqual(tablets.listTablets(ctx).map((t) => t.subject_id), [null, null], 'tablet kosong di akhir shift');
  assert.throws(() => shifts.startNextSession(ctx, sh.shift_id), { code: 'shift_not_active' });
});

test('Mulai shift ditolak bila tablet kosong (shift tetap PLANNED) atau bila ada shift lain yang berjalan', () => {
  const ctx = makeCtx();
  const t1 = tablets.addTablet(ctx).tablet_code;
  tablets.addTablet(ctx);
  tablets.assignSubject(ctx, t1, sessions.createSubject(ctx).subject_id);
  const a = shifts.createShift(ctx, { label: 'A' });
  assert.throws(() => shifts.startShift(ctx, a.shift_id), { code: 'tablets_not_ready' });
  assert.equal(shifts.getShift(ctx, a.shift_id).status, 'PLANNED', 'transaksi dibatalkan');
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM sessions WHERE status = 'ACTIVE'").get().n, 0);

  tablets.assignSubject(ctx, 'TABLET-2', sessions.createSubject(ctx).subject_id);
  shifts.startShift(ctx, a.shift_id);
  const b = shifts.createShift(ctx, { label: 'B' });
  assert.throws(() => shifts.startShift(ctx, b.shift_id), { code: 'shift_active_exists' });
  assert.throws(() => sessions.startSession(ctx, b.sessions[0].session_id), { code: 'shift_not_active' }, 'sesi shift tidak bisa dimulai langsung');
});

test('Akhiri shift lebih awal: sesi berjalan ditutup, sesi 2 tidak dijalankan, tablet dikosongkan', () => {
  const ctx = makeCtx();
  twoTablets(ctx);
  const sh = shifts.createShift(ctx, { label: 'Pendek' });
  shifts.startShift(ctx, sh.shift_id);
  runFor(ctx, 5 * MIN, 60 * 1000);
  const ended = shifts.endShift(ctx, sh.shift_id);
  assert.equal(ended.status, 'CLOSED');
  assert.equal(ended.end_reason, 'researcher');
  assert.deepEqual(ended.sessions.map((s) => s.status), ['CLOSED', 'DRAFT']);
  assert.equal(sessionOf(ctx, ended, 1).end_reason, 'researcher');
  assert.deepEqual(tablets.listTablets(ctx).map((t) => t.subject_id), [null, null]);
  assert.throws(() => sessions.startSession(ctx, ended.sessions[1].session_id), { code: 'shift_not_active' });
  assert.throws(() => shifts.endShift(ctx, sh.shift_id), { code: 'invalid_transition' });
});

test('Hapus shift: konfirmasi wajib, ACTIVE ditolak, kedua sesi + data ikut terhapus; sesi shift tidak bisa dihapus sendiri', () => {
  const ctx = makeCtx();
  twoTablets(ctx);
  const sh = shifts.createShift(ctx, { label: 'Hapus' });
  shifts.startShift(ctx, sh.shift_id);
  const s1 = sh.sessions[0].session_id;
  assert.throws(() => deletion.deleteShift(ctx, sh.shift_id, { confirm: sh.shift_id }), { code: 'shift_active' });
  assert.throws(() => deletion.deleteSession(ctx, s1, { confirm: s1 }), { code: 'session_active' });
  completeCurrent(ctx, ctx.db.prepare('SELECT session_participant_id FROM session_participants WHERE session_id = ? LIMIT 1').get(s1).session_participant_id);
  shifts.endShift(ctx, sh.shift_id);
  assert.throws(() => deletion.deleteSession(ctx, s1, { confirm: s1 }), { code: 'session_in_shift' });
  assert.throws(() => deletion.deleteShift(ctx, sh.shift_id, { confirm: 'x' }), { code: 'confirmation_required' });
  const out = deletion.deleteShift(ctx, sh.shift_id, { confirm: sh.shift_id });
  assert.equal(out.removed.sessions, 2);
  assert.ok(out.removed.assessments >= 2);
  for (const t of ['shifts', 'sessions', 'session_participants', 'assessments']) {
    assert.equal(ctx.db.prepare(`SELECT COUNT(*) n FROM ${t}`).get().n, 0, t);
  }
  assert.ok(ctx.db.prepare("SELECT 1 FROM audit_events WHERE type = 'shift_deleted' AND entity_id = ?").get(sh.shift_id));
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM audit_events WHERE detail_json LIKE '%kss_score%'").get().n, 0);
  assert.equal(ctx.db.prepare('PRAGMA foreign_key_check').all().length, 0);
});

test('status sesi (Monitoring) memuat info shift', () => {
  const ctx = makeCtx();
  twoTablets(ctx);
  const sh = shifts.createShift(ctx, { label: 'Info' });
  shifts.startShift(ctx, sh.shift_id);
  const st = reporting.sessionStatus(ctx, sh.sessions[0].session_id);
  assert.equal(st.shift.shift_id, sh.shift_id);
  assert.equal(st.shift.label, 'Info');
  assert.equal(st.shift.status, 'ACTIVE');
});

test('HTTP: rute shift hanya untuk peneliti; alur buat → mulai → sesi 2 → akhiri', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const R = { token: RESEARCHER_KEY };
  for (const [m, u] of [['GET', '/api/shifts'], ['POST', '/api/shifts'], ['POST', '/api/shifts/SH-X/start'], ['POST', '/api/shifts/SH-X/next'],
    ['POST', '/api/shifts/SH-X/end'], ['POST', '/api/shifts/SH-X/delete']]) {
    assert.equal((await srv.request(m, u, { body: m === 'POST' ? {} : undefined })).status, 401, u);
  }
  const x = twoTablets(ctx);
  const created = await srv.request('POST', '/api/shifts', { ...R, body: { label: 'HTTP', session_duration_minutes: 30 } });
  assert.equal(created.status, 201);
  const id = created.json.shift.shift_id;
  assert.equal((await srv.request('POST', `/api/shifts/${id}/start`, { ...R, body: {} })).json.shift.status, 'ACTIVE');
  const busy = await srv.request('POST', `/api/shifts/${id}/next`, { ...R, body: {} });
  assert.equal(busy.status, 409);
  assert.equal(busy.json.error.code, 'session_running');
  const list = (await srv.request('GET', '/api/shifts', R)).json.shifts;
  assert.equal(list[0].shift_id, id);
  assert.equal((await srv.request('POST', `/api/shifts/${id}/end`, { ...R, body: {} })).json.shift.status, 'CLOSED');
  assert.ok(x);
});
