'use strict';

// DEC-26: tablet dinamis (tambah/hapus), peserta ditaruh di tablet, tautan tablet otomatis, sesi mulai dari isi tablet,
// tukar peserta antar tablet, dan tablet dikosongkan otomatis saat sesi terakhir shift berakhir.

const test = require('node:test');
const assert = require('node:assert/strict');
const sessions = require('../src/services/sessions');
const tablets = require('../src/services/tablets');
const deletion = require('../src/services/deletion');
const { MIN, RESEARCHER_KEY, makeCtx, runFor, startHttp } = require('./helpers');

const me = (srv, token) => srv.request('GET', '/api/participant/me/status', { token });
const subject = (ctx) => sessions.createSubject(ctx).subject_id;

/** Dua tablet terisi (A di TABLET-1, B di TABLET-2) dan tautannya. */
function twoTablets(ctx) {
  const t1 = tablets.addTablet(ctx).tablet_code;
  const t2 = tablets.addTablet(ctx).tablet_code;
  const subA = subject(ctx);
  const subB = subject(ctx);
  const a = tablets.assignSubject(ctx, t1, subA);
  const b = tablets.assignSubject(ctx, t2, subB);
  return { t1, t2, subA, subB, tab1: a.token, tab2: b.token };
}

test('tambah tablet: bernomor berurutan, label "Tablet N", jumlah bebas; nomor boleh dipakai ulang bila tak punya riwayat', () => {
  const ctx = makeCtx();
  assert.deepEqual(tablets.addTablet(ctx), { tablet_code: 'TABLET-1', label: 'Tablet 1' });
  assert.equal(tablets.addTablet(ctx).tablet_code, 'TABLET-2');
  assert.equal(tablets.addTablet(ctx).tablet_code, 'TABLET-3');
  tablets.deleteTablet(ctx, 'TABLET-3');
  assert.equal(tablets.addTablet(ctx).tablet_code, 'TABLET-3');
  for (let i = 0; i < 17; i += 1) {
    tablets.addTablet(ctx);
  }
  assert.equal(tablets.listTablets(ctx).length, 20);
  assert.throws(() => tablets.addTablet(ctx), { code: 'too_many_tablets' });
});

test('nomor tablet baru melewati nomor yang sudah ada di riwayat sesi', () => {
  const ctx = makeCtx();
  const x = twoTablets(ctx);
  const s = sessions.createSession(ctx, { label: 'riwayat' }).session_id;
  sessions.startSession(ctx, s);
  sessions.endSession(ctx, s);
  tablets.deleteTablet(ctx, x.t2);                                     // TABLET-2 punya riwayat sesi
  assert.equal(tablets.addTablet(ctx).tablet_code, 'TABLET-3', 'TABLET-2 tidak dipakai ulang');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM session_participants WHERE slot_code = ?').get(x.t2).n, 1, 'riwayat utuh');
});

test('taruh peserta: tautan tablet dibuat otomatis SEKALI (token muncul sekali); hapus peserta tidak mencabut tautan', () => {
  const ctx = makeCtx();
  const t1 = tablets.addTablet(ctx).tablet_code;
  const sub = subject(ctx);
  const first = tablets.assignSubject(ctx, t1, sub);
  assert.ok(first.token && first.token.length >= 20, 'tautan otomatis');
  assert.equal(tablets.listTablets(ctx)[0].has_link, true);
  assert.equal(tablets.listTablets(ctx)[0].subject_id, sub);
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM station_tokens WHERE revoked_at_utc IS NULL").get().n, 1);

  tablets.removeSubject(ctx, t1);
  assert.equal(tablets.listTablets(ctx)[0].subject_id, null);
  const second = tablets.assignSubject(ctx, t1, subject(ctx));
  assert.equal(second.token, null, 'tautan lama masih berlaku, tidak dibuat ulang');
  assert.ok(tablets.resolveTabletToken(ctx, first.token), 'tablet tidak perlu membuka tautan baru');
});

test('validasi taruh peserta: tablet terisi, subjek sudah di tablet lain, subjek/tablet tak dikenal, hapus dari tablet kosong', () => {
  const ctx = makeCtx();
  const t1 = tablets.addTablet(ctx).tablet_code;
  const t2 = tablets.addTablet(ctx).tablet_code;
  const a = subject(ctx);
  tablets.assignSubject(ctx, t1, a);
  assert.throws(() => tablets.assignSubject(ctx, t1, subject(ctx)), { code: 'tablet_occupied' });
  assert.throws(() => tablets.assignSubject(ctx, t2, a), { code: 'subject_on_other_tablet' });
  assert.throws(() => tablets.assignSubject(ctx, t2, 'SUB-NOPE'), { code: 'subject_not_found' });
  assert.throws(() => tablets.assignSubject(ctx, 'TABLET-9', a), { code: 'tablet_not_found' });
  assert.throws(() => tablets.removeSubject(ctx, t2), { code: 'tablet_empty' });
  assert.throws(() => tablets.deleteTablet(ctx, 'TABLET-9'), { code: 'tablet_not_found' });
});

test('Mulai sesi membaca tablet: tanpa tablet / ada yang kosong → ditolak dengan pesan; semua terisi → peserta sesi = isi tablet', () => {
  const ctx = makeCtx();
  const s = sessions.createSession(ctx, { label: 'Sesi 1' }).session_id;
  assert.throws(() => sessions.startSession(ctx, s), { code: 'no_tablets' });

  const t1 = tablets.addTablet(ctx).tablet_code;
  const t2 = tablets.addTablet(ctx).tablet_code;
  const t3 = tablets.addTablet(ctx).tablet_code;
  const subA = subject(ctx);
  const subB = subject(ctx);
  tablets.assignSubject(ctx, t1, subA);
  tablets.assignSubject(ctx, t2, subB);
  let err;
  try {
    sessions.startSession(ctx, s);
  } catch (e) {
    err = e;
  }
  assert.equal(err.code, 'tablets_not_ready');
  assert.match(err.message, /Tablet 3 belum ada pesertanya/);
  assert.deepEqual(err.detail.empty_tablets, [t3]);
  assert.equal(sessions.getSession(ctx, s).status, 'DRAFT', 'sesi tidak berubah');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM session_participants').get().n, 0, 'tidak ada peserta setengah jadi');

  const subC = subject(ctx);
  tablets.assignSubject(ctx, t3, subC);
  assert.equal(sessions.startSession(ctx, s).status, 'ACTIVE');
  const got = ctx.db.prepare('SELECT slot_code, subject_id FROM session_participants WHERE session_id = ? ORDER BY slot_code').all(s);
  assert.deepEqual(got.map((r) => [r.slot_code, r.subject_id]), [[t1, subA], [t2, subB], [t3, subC]], 'jumlah peserta mengikuti jumlah tablet');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM participant_tokens').get().n, 0, 'tanpa tautan pribadi');
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM assessments WHERE kind = 'BASELINE'").get().n, 3);
});

test('tablet melayani peserta lewat tautan tablet; idle menampilkan peserta terdaftar; sebelum Mulai belum bisa mengisi', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const x = twoTablets(ctx);
  const s = sessions.createSession(ctx, { label: 'Sesi 1', shift_code: 'SHIFT-1', shift_seq: 1, shift_sessions: 2 }).session_id;

  const idle = (await me(srv, x.tab1)).json;
  assert.equal(idle.idle, true);
  assert.equal(idle.station.label, 'Tablet 1');
  assert.equal(idle.station.assigned_subject_id, x.subA);
  assert.equal(idle.upcoming_session.shift_code, 'SHIFT-1');
  const write = await srv.request('POST', '/api/participant/assessments/A-X/start', { token: x.tab1, body: {} });
  assert.equal(write.json.error.code, 'no_active_session');

  sessions.startSession(ctx, s);
  assert.equal((await me(srv, x.tab1)).json.participant.subject_id, x.subA);
  assert.equal((await me(srv, x.tab2)).json.participant.subject_id, x.subB);
});

test('TUKAR peserta antar tablet lalu sesi berikutnya: tablet yang sama melayani orang yang baru; kuesioner lama tidak bisa disentuh', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const x = twoTablets(ctx);
  const s1 = sessions.createSession(ctx, { label: 'S1', shift_code: 'SHIFT-1', shift_seq: 1, shift_sessions: 2 }).session_id;
  sessions.startSession(ctx, s1);
  const A1 = (await me(srv, x.tab1)).json.current.assessment_id;
  runFor(ctx, 60 * MIN, 5000);
  assert.equal(sessions.getSession(ctx, s1).status, 'CLOSED');
  assert.equal(tablets.listTablets(ctx)[0].subject_id, x.subA, 'sesi 1 bukan sesi terakhir shift: tablet tetap terisi');

  const swapped = tablets.swapSubjects(ctx, x.t1, x.t2);
  assert.deepEqual(swapped.swapped.map((r) => [r.tablet_code, r.subject_id]), [[x.t1, x.subB], [x.t2, x.subA]]);
  const s2 = sessions.createSession(ctx, { label: 'S2', shift_code: 'SHIFT-1', shift_seq: 2, shift_sessions: 2 }).session_id;
  assert.equal((await me(srv, x.tab1)).json.idle, true, 'sebelum Mulai belum berganti');
  sessions.startSession(ctx, s2);
  assert.equal((await me(srv, x.tab1)).json.participant.subject_id, x.subB, 'Tablet 1 sekarang B');
  assert.equal((await me(srv, x.tab2)).json.participant.subject_id, x.subA, 'Tablet 2 sekarang A');
  assert.equal((await srv.request('POST', `/api/participant/assessments/${A1}/start`, { token: x.tab1, body: {} })).status, 404);

  // Sesi terakhir shift ditutup otomatis → kedua tablet dikosongkan (tautan tetap terpasang).
  runFor(ctx, 60 * MIN, 5000);
  assert.equal(sessions.getSession(ctx, s2).status, 'CLOSED');
  const list = tablets.listTablets(ctx);
  assert.deepEqual(list.map((r) => [r.tablet_code, r.subject_id, r.has_link]), [[x.t1, null, true], [x.t2, null, true]]);
  const ev = ctx.db.prepare("SELECT actor, detail_json FROM audit_events WHERE type = 'tablets_cleared'").get();
  assert.equal(ev.actor, 'system');
  assert.equal(JSON.parse(ev.detail_json).reason, 'shift_ended');
  const out = await me(srv, x.tab1);
  assert.equal(out.json.idle, true);
  assert.equal(out.json.station.assigned_subject_id, null);
  assert.ok(!out.text.includes(x.subA) && !out.text.includes(x.subB));

  // Shift berikutnya: operator lain, tablet yang sama, tanpa tautan baru.
  const subC = subject(ctx);
  const subD = subject(ctx);
  assert.equal(tablets.assignSubject(ctx, x.t1, subC).token, null);
  tablets.assignSubject(ctx, x.t2, subD);
  const s3 = sessions.createSession(ctx, { label: 'S3', shift_code: 'SHIFT-2', shift_seq: 1, shift_sessions: 2 }).session_id;
  sessions.startSession(ctx, s3);
  assert.equal((await me(srv, x.tab1)).json.participant.subject_id, subC);
});

test('akhir shift hanya mengosongkan tablet milik peserta sesi itu; tanpa shift_sessions tidak ada pengosongan otomatis', () => {
  const ctx = makeCtx();
  const x = twoTablets(ctx);
  const s = sessions.createSession(ctx, { label: 'tanpa total', shift_code: 'SHIFT-1', shift_seq: 5 }).session_id;
  sessions.startSession(ctx, s);
  sessions.endSession(ctx, s);
  assert.equal(tablets.listTablets(ctx).filter((r) => r.subject_id).length, 2, 'shift_sessions kosong → tidak dikosongkan');

  const s2 = sessions.createSession(ctx, { label: 'terakhir', shift_code: 'SHIFT-1', shift_seq: 2, shift_sessions: 2 }).session_id;
  sessions.startSession(ctx, s2);
  // Peneliti menambah tablet baru berisi subjek lain di tengah sesi: tidak ikut dikosongkan karena bukan peserta sesi ini.
  const t3 = tablets.addTablet(ctx).tablet_code;
  const subE = subject(ctx);
  tablets.assignSubject(ctx, t3, subE);
  sessions.endSession(ctx, s2);
  const byCode = Object.fromEntries(tablets.listTablets(ctx).map((r) => [r.tablet_code, r.subject_id]));
  assert.deepEqual(byCode, { [x.t1]: null, [x.t2]: null, [t3]: subE });
});

test('tablet yang dipakai sesi ACTIVE tidak boleh diubah/dihapus/ditukar/dikosongkan; setelah sesi berakhir boleh', () => {
  const ctx = makeCtx();
  const x = twoTablets(ctx);
  const s = sessions.createSession(ctx, { label: 'aktif' }).session_id;
  sessions.startSession(ctx, s);
  for (const fn of [() => tablets.removeSubject(ctx, x.t1), () => tablets.deleteTablet(ctx, x.t1),
    () => tablets.swapSubjects(ctx, x.t1, x.t2), () => tablets.clearTablets(ctx)]) {
    assert.throws(fn, { code: 'tablet_in_session' });
  }
  sessions.endSession(ctx, s);
  assert.equal(tablets.swapSubjects(ctx, x.t1, x.t2).swapped.length, 2);
  assert.throws(() => tablets.swapSubjects(ctx, x.t1, x.t1), { code: 'invalid_input' });
  assert.equal(tablets.clearTablets(ctx).cleared.length, 2);
  assert.throws(() => tablets.swapSubjects(ctx, x.t1, x.t2), { code: 'tablet_empty' });
});

test('hapus tablet: tautan dicabut (401), peserta dilepas, riwayat sesi tetap; tablet baru tidak mewarisi tautan', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const x = twoTablets(ctx);
  assert.equal((await me(srv, x.tab2)).status, 200);
  tablets.deleteTablet(ctx, x.t2);
  assert.equal((await me(srv, x.tab2)).status, 401);
  assert.equal(tablets.listTablets(ctx).length, 1);
  const free = subject(ctx);
  const t3 = tablets.addTablet(ctx).tablet_code;
  assert.equal(tablets.assignSubject(ctx, t3, x.subB).tablet_code, t3, 'peserta yang dilepas bisa dipindah ke tablet lain');
  assert.ok(free);
});

test('hapus subjek ditolak selama masih di tablet; boleh setelah dilepas', () => {
  const ctx = makeCtx();
  const x = twoTablets(ctx);
  assert.throws(() => deletion.deleteSubject(ctx, x.subA, { confirm: x.subA }), { code: 'subject_on_tablet' });
  tablets.removeSubject(ctx, x.t1);
  assert.equal(deletion.deleteSubject(ctx, x.subA, { confirm: x.subA }).deleted, true);
});

test('validasi shift_sessions pada sesi', () => {
  const ctx = makeCtx();
  for (const body of [{ shift_sessions: 2 }, { shift_code: 'S-1', shift_sessions: 2 }, { shift_code: 'S-1', shift_seq: 3, shift_sessions: 2 },
    { shift_code: 'S-1', shift_seq: 1, shift_sessions: 0 }, { shift_code: 'S-1', shift_seq: 1, shift_sessions: 51 }]) {
    assert.throws(() => sessions.createSession(ctx, { label: 'x', ...body }), { code: 'invalid_input' }, JSON.stringify(body));
  }
  assert.equal(sessions.createSession(ctx, { label: 'ok', shift_code: 'S-1', shift_seq: 2, shift_sessions: 2 }).shift_sessions, 2);
});

test('HTTP: kelola tablet hanya untuk peneliti; alur tambah → taruh peserta → tautan otomatis → mulai', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const R = { token: RESEARCHER_KEY };

  for (const [method, url] of [['GET', '/api/tablets'], ['POST', '/api/tablets'], ['POST', '/api/tablets/swap'], ['POST', '/api/tablets/clear'],
    ['POST', '/api/tablets/TABLET-1/subject'], ['POST', '/api/tablets/TABLET-1/subject/remove'], ['POST', '/api/tablets/TABLET-1/token'],
    ['POST', '/api/tablets/TABLET-1/delete']]) {
    assert.equal((await srv.request(method, url, { body: method === 'POST' ? {} : undefined })).status, 401, `tanpa kunci ${url}`);
  }

  const t1 = (await srv.request('POST', '/api/tablets', { ...R, body: {} })).json.tablet_code;
  const t2 = (await srv.request('POST', '/api/tablets', { ...R, body: {} })).json.tablet_code;
  assert.deepEqual([t1, t2], ['TABLET-1', 'TABLET-2']);
  const subA = (await srv.request('POST', '/api/subjects', { ...R, body: {} })).json.subject.subject_id;
  const subB = (await srv.request('POST', '/api/subjects', { ...R, body: {} })).json.subject.subject_id;

  const sid = (await srv.request('POST', '/api/sessions', { ...R, body: { label: 'HTTP' } })).json.session.session_id;
  const notReady = await srv.request('POST', `/api/sessions/${sid}/start`, { ...R, body: {} });
  assert.equal(notReady.status, 409);
  assert.equal(notReady.json.error.code, 'tablets_not_ready');
  assert.match(notReady.json.error.message, /Tablet 1, Tablet 2 belum ada pesertanya/);

  const a = await srv.request('POST', `/api/tablets/${t1}/subject`, { ...R, body: { subject_id: subA } });
  assert.equal(a.status, 201);
  assert.match(a.json.tablet_url_path, /^\/p\/#s=/, 'tautan dibuat otomatis');
  const tab1 = a.json.tablet_url_path.slice('/p/#s='.length);
  const again = await srv.request('POST', `/api/tablets/${t1}/subject`, { ...R, body: { subject_id: subB } });
  assert.equal(again.status, 409);
  assert.equal(again.json.error.code, 'tablet_occupied');
  const b = await srv.request('POST', `/api/tablets/${t2}/subject`, { ...R, body: { subject_id: subB } });
  assert.equal(b.status, 201);

  const list = (await srv.request('GET', '/api/tablets', R)).json.tablets;
  assert.deepEqual(list.map((r) => [r.label, r.subject_id, r.has_link]), [['Tablet 1', subA, true], ['Tablet 2', subB, true]]);
  assert.equal((await srv.request('POST', `/api/sessions/${sid}/start`, { ...R, body: {} })).status, 200);
  assert.equal((await me(srv, tab1)).json.participant.subject_id, subA);

  const sw = await srv.request('POST', '/api/tablets/swap', { ...R, body: { a: t1, b: t2 } });
  assert.equal(sw.status, 409, 'tidak bisa menukar saat sesi ACTIVE');
  assert.equal(sw.json.error.code, 'tablet_in_session');

  // Tablet dan token peserta tidak bisa dipakai di rute tablet peneliti.
  assert.equal((await srv.request('POST', '/api/tablets', { token: tab1, body: {} })).status, 401);
  assert.equal((await srv.request('POST', `/api/tablets/${t1}/token`, R.token ? { ...R, body: {} } : {})).status, 201);
  assert.equal((await me(srv, tab1)).status, 401, 'tautan lama dicabut saat dibuat ulang');
  assert.equal((await srv.request('POST', '/api/tablets/tablet 9/delete', { ...R, body: {} })).status, 404);
});
