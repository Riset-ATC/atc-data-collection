'use strict';

// DEC-27: sistem PVT di server yang sama (halaman /pvt/, rute /api/pvt/*, token perangkat sendiri).

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const sessions = require('../src/services/sessions');
const tablets = require('../src/services/tablets');
const shifts = require('../src/services/shifts');
const pvtWeb = require('../src/services/pvtWeb');
const reporting = require('../src/services/reporting');
const deletion = require('../src/services/deletion');
const { MIN, RESEARCHER_KEY, makeCtx, runFor, startHttp } = require('./helpers');

function setup(ctx) {
  const t1 = tablets.addTablet(ctx).tablet_code;
  const t2 = tablets.addTablet(ctx).tablet_code;
  const subA = sessions.createSubject(ctx, { note: 'Alfa' }).subject_id;
  const subB = sessions.createSubject(ctx, { note: 'Bravo' }).subject_id;
  tablets.assignSubject(ctx, t1, subA);
  tablets.assignSubject(ctx, t2, subB);
  const sh = shifts.createShift(ctx, { label: 'Shift PVT', session_duration_minutes: 60 });
  return { t1, t2, subA, subB, sh };
}

/** Hasil tes buatan: RT 250, 600 (lapse), 50 (false start <100), satu tekan sebelum stimulus, satu timeout. */
function body(ctx, { subjectId, shiftId, phase, runId = `run-${Math.random().toString(36).slice(2, 12)}`, status = 'COMPLETED', elapsedMs = 180000 }) {
  const start = new Date(ctx.clock.now() - elapsedMs).toISOString();
  return {
    pvt_run_id: runId, subject_id: subjectId, shift_id: shiftId, phase, status,
    test_started_at_utc: start, test_ended_at_utc: new Date(ctx.clock.now()).toISOString(), elapsed_ms: elapsedMs,
    device: { user_agent: 'test', input: 'pointer' },
    trials: [
      { index: 1, stimulus_onset_ms: 3000, response_ms: 3250, rt_ms: 250, outcome: 'VALID' },
      { index: 2, stimulus_onset_ms: 9000, response_ms: 9600, rt_ms: 600, outcome: 'LAPSE' },
      { index: 3, stimulus_onset_ms: 15000, response_ms: 15050, rt_ms: 50, outcome: 'VALID' },
      { index: 4, stimulus_onset_ms: null, response_ms: 17000, rt_ms: null, outcome: 'FALSE_START' },
      { index: 5, stimulus_onset_ms: 22000, response_ms: null, rt_ms: null, outcome: 'TIMEOUT' },
      { index: 6, stimulus_onset_ms: 30000, response_ms: 30300, rt_ms: 300, outcome: 'VALID' }
    ]
  };
}

test('protokol PVT-B (Basner dkk. 2011): 3 menit, ISI 1–4 dtk termasuk 1 dtk umpan balik, lapse ≥ 355 ms, timeout 30 dtk', () => {
  const p = pvtWeb.protocol(makeCtx());
  assert.equal(p.name, 'pvt-b-web');
  assert.equal(p.version, '2.0.0');
  assert.equal(p.duration_s, 180);
  assert.deepEqual(p.isi_ms, { min: 1000, max: 4000, distribution: 'uniform', includes_feedback: true });
  assert.equal(p.feedback_ms, 1000);
  assert.equal(p.lapse_threshold_ms, 355);
  assert.equal(p.false_start_threshold_ms, 100);
  assert.equal(p.timeout_ms, 30000);
  assert.equal(p.timeout_counts_as_lapse, true);
  assert.match(p.reference, /Basner/);
  const ctx = makeCtx();
  ctx.config.pvtTestDurationS = 10;
  assert.equal(pvtWeb.protocol(ctx).duration_s, 180, 'tanpa MODE UJI diabaikan');
  const test2 = makeCtx({ testMode: true });
  test2.config.pvtTestDurationS = 10;
  assert.deepEqual([pvtWeb.protocol(test2).name, pvtWeb.protocol(test2).duration_s], ['pvt-b-web-TEST', 10]);
});

test('klasifikasi PVT-B dan ringkasan (mean 1/RT, slowest/fastest 10%, performance score) dihitung ulang di server', () => {
  const ctx = makeCtx();
  const proto = pvtWeb.protocol(ctx);
  const at = (rt) => pvtWeb.classify({ stimulus_onset_ms: 1000, response_ms: 1000 + rt, rt_ms: rt }, proto);
  assert.deepEqual([at(99), at(100), at(354), at(355), at(499), at(500)], ['FALSE_START', 'VALID', 'VALID', 'LAPSE', 'LAPSE', 'LAPSE'],
    'ambang PVT-B: < 100 ms false start, ≥ 355 ms lapse');
  const trials = body(ctx, { subjectId: 'x', shiftId: 'y', phase: 'PRE' }).trials.map((t) => ({ ...t, outcome: pvtWeb.classify(t, proto) }));
  assert.deepEqual(trials.map((t) => t.outcome), ['VALID', 'LAPSE', 'FALSE_START', 'FALSE_START', 'TIMEOUT', 'VALID']);
  // Stimulus valid: 250, 300, 600, dan tidak merespons (= 30 000 ms). False start: 50 ms dan tekan sebelum stimulus.
  assert.deepEqual(pvtWeb.summarize(trials, proto), {
    n_trials: 6,
    n_valid: 2,
    median_rt_ms: 450,
    mean_rt_ms: 7787.5,
    mean_inv_rt: 2.258,
    slowest10_inv_rt: 0.033,
    fastest10_rt_ms: 250,
    lapses: 2,
    false_starts: 2,
    timeouts: 1,
    performance_score: 33.3
  });
  assert.equal(pvtWeb.summarize([], proto).performance_score, null);
});

test('halaman awal PVT: shift terdaftar; ATC terdaftar = isi tablet (belum dimulai) atau peserta shift (berjalan/selesai)', () => {
  const ctx = makeCtx();
  assert.deepEqual(pvtWeb.listShifts(ctx), [], 'belum ada shift yang terdaftar');

  const x = setup(ctx);
  const later = shifts.createShift(ctx, { label: 'Nanti', scheduled_start_at_utc: new Date(ctx.clock.now() + 600 * MIN).toISOString() });
  const sooner = shifts.createShift(ctx, { label: 'Segera', scheduled_start_at_utc: new Date(ctx.clock.now() + 60 * MIN).toISOString() });
  assert.deepEqual(pvtWeb.listShifts(ctx).map((s) => s.label), ['Segera', 'Nanti', 'Shift PVT'], 'jadwal terdekat dulu, tanpa jadwal terakhir');
  assert.ok(later && sooner);

  const planned = pvtWeb.shiftSubjects(ctx, x.sh.shift_id);
  assert.equal(planned.shift.status, 'PLANNED');
  assert.deepEqual(planned.subjects.map((s) => [s.display_name, s.tablet_code, s.pre_done]), [['Alfa', x.t1, false], ['Bravo', x.t2, false]]);
  const outsider = sessions.createSubject(ctx, { note: 'Luar' }).subject_id;
  assert.throws(() => pvtWeb.subjectOverview(ctx, x.sh.shift_id, outsider), { code: 'subject_not_in_shift' });
  assert.throws(() => pvtWeb.shiftSubjects(ctx, 'SH-TIDAKADA'), { code: 'shift_not_found' });

  let ov = pvtWeb.subjectOverview(ctx, x.sh.shift_id, x.subA);
  assert.deepEqual([ov.PRE.available, ov.POST.available], [true, false], 'belum dimulai: hanya PVT sebelum shift');
  assert.match(ov.POST.reason, /setelah shift diakhiri/);

  shifts.startShift(ctx, x.sh.shift_id);
  ov = pvtWeb.subjectOverview(ctx, x.sh.shift_id, x.subA);
  assert.deepEqual([ov.PRE.available, ov.POST.available], [false, false], 'berjalan: keduanya terkunci');
  assert.match(ov.PRE.reason, /sebelum shift dimulai/);
  assert.equal(pvtWeb.listShifts(ctx)[0].status, 'ACTIVE', 'shift berjalan di urutan pertama');

  shifts.endShift(ctx, x.sh.shift_id);
  ov = pvtWeb.subjectOverview(ctx, x.sh.shift_id, x.subA);
  assert.deepEqual([ov.PRE.available, ov.POST.available], [false, true], 'selesai: hanya PVT sesudah shift');
  // Tablet dikosongkan di akhir shift, tetapi ATC shift yang selesai tetap terdaftar (peserta sesinya).
  assert.deepEqual(pvtWeb.shiftSubjects(ctx, x.sh.shift_id).subjects.map((s) => s.display_name), ['Alfa', 'Bravo']);
  assert.equal(pvtWeb.listShifts(ctx).at(-1).status, 'CLOSED');
});

test('simpan PVT: PRE hanya sebelum shift dimulai, POST hanya setelah diakhiri; idempoten; COMPLETED kedua ditolak', () => {
  const ctx = makeCtx();
  const x = setup(ctx);
  const pre = body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE' });
  const out = pvtWeb.recordResult(ctx, pre);
  assert.equal(out.outcome, 'created');
  assert.equal(out.result.median_rt_ms, 450);
  assert.equal(out.result.lapses, 2, 'lapse ≥ 355 ms + tidak merespons');
  assert.equal(out.result.timeouts, 1);
  assert.equal(out.result.performance_score, 33.3);
  assert.equal(out.result.protocol_name, 'pvt-b-web');
  assert.equal(out.result.false_starts, 2);
  assert.deepEqual(out.result.flags, ['outcome_recomputed'], 'RT 50 ms dikirim VALID oleh klien → diperbaiki server');
  assert.equal(pvtWeb.recordResult(ctx, pre).outcome, 'duplicate', 'kirim ulang identik');
  assert.throws(() => pvtWeb.recordResult(ctx, { ...pre, elapsed_ms: 170000 }), { code: 'pvt_run_id_conflict' });
  assert.throws(() => pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE' })), { code: 'completed_exists' });
  const ovA = pvtWeb.subjectOverview(ctx, x.sh.shift_id, x.subA);
  assert.deepEqual([ovA.PRE.available, ovA.PRE.done], [false, true]);
  assert.equal(pvtWeb.shiftSubjects(ctx, x.sh.shift_id).subjects[0].pre_done, true);
  const aborted = pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE', status: 'ABORTED', elapsedMs: 40000 }));
  assert.equal(aborted.result.status, 'ABORTED', 'percobaan batal boleh lebih dari satu');
  assert.throws(() => pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subB, shiftId: x.sh.shift_id, phase: 'POST' })), { code: 'pvt_phase_not_open' },
    'POST sebelum shift dimulai');
  const outsider = sessions.createSubject(ctx, { note: 'Luar' }).subject_id;
  assert.throws(() => pvtWeb.recordResult(ctx, body(ctx, { subjectId: outsider, shiftId: x.sh.shift_id, phase: 'PRE' })), { code: 'subject_not_in_shift' });

  const row = ctx.db.prepare('SELECT * FROM pvt_results WHERE pvt_run_id = ?').get(pre.pvt_run_id);
  assert.equal(row.shift_id, x.sh.shift_id);
  assert.equal(row.session_id, null);
  assert.equal(row.received_via, 'pvt_web');
  assert.equal(row.source_system, 'pvt-b-web@2.0.0');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM pvt_trials WHERE pvt_result_id = ?').get(row.pvt_result_id).n, 6);
  assert.equal(row.performance_score, 33.3);
  assert.equal(row.mean_inv_rt, 2.258);

  // Shift dimulai: tes PRE yang sedang dikerjakan saat shift dimulai masih diterima sebentar (flag); sesudahnya ditolak.
  shifts.startShift(ctx, x.sh.shift_id);
  const preB = pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subB, shiftId: x.sh.shift_id, phase: 'PRE' }));
  assert.ok(preB.result.flags.includes('pre_after_shift_start'));
  ctx.clock.advance(10 * MIN);
  assert.throws(() => pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE', status: 'ABORTED', elapsedMs: 5000 })),
    { code: 'pvt_phase_closed' });
  assert.throws(() => pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'POST' })), { code: 'pvt_phase_not_open' },
    'POST selama shift berjalan');

  shifts.endShift(ctx, x.sh.shift_id);
  const post = pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'POST', elapsedMs: 100000 }));
  assert.equal(post.result.phase, 'POST');
  assert.ok(post.result.flags.includes('duration_mismatch'));
  assert.ok(!post.result.flags.includes('post_before_shift_end'));

  // Monitoring & ekspor sesi menampilkan PVT shift untuk peserta sesi itu.
  const s1 = x.sh.sessions[0].session_id;
  const st = reporting.sessionStatus(ctx, s1);
  const pA = st.participants.find((p) => p.subject_id === x.subA);
  assert.equal(pA.pvt.PRE.state, 'DITERIMA');
  assert.equal(pA.pvt.POST.state, 'DITERIMA');
  assert.ok(reporting.exportSessionCsv(ctx, s1, 'pvt_results').includes(x.sh.shift_id));
  assert.equal(reporting.exportSessionCsv(ctx, s1, 'pvt_trials').trim().split('\r\n').length, 1 + 6 * 4, 'trial PRE A, ABORTED A, PRE B, POST A + header');
});

test('data PVT tidak valid → 400 dengan rincian; shift tak dikenal → 404', () => {
  const ctx = makeCtx();
  const x = setup(ctx);
  assert.throws(() => pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: 'SH-TIDAKADA', phase: 'PRE' })), { code: 'shift_not_found' });
  const bad = body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE' });
  bad.trials[1].index = 7;
  bad.phase = 'MID';
  let err;
  try {
    pvtWeb.recordResult(ctx, bad);
  } catch (e) {
    err = e;
  }
  assert.equal(err.code, 'invalid_input');
  assert.ok(err.detail.some((m) => /phase/.test(m)) && err.detail.some((m) => /trials\[1\]/.test(m)));
});

test('hapus subjek dengan hasil PVT ditolak; hapus shift ikut menghapus hasil PVT-nya', () => {
  const ctx = makeCtx();
  const x = setup(ctx);
  pvtWeb.recordResult(ctx, body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE' }));
  tablets.removeSubject(ctx, x.t1);
  assert.throws(() => deletion.deleteSubject(ctx, x.subA, { confirm: x.subA }), { code: 'subject_has_pvt' });
  deletion.deleteShift(ctx, x.sh.shift_id, { confirm: x.sh.shift_id });
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM pvt_results').get().n, 0);
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM pvt_trials').get().n, 0);
  assert.equal(deletion.deleteSubject(ctx, x.subA, { confirm: x.subA }).deleted, true);
});

test('kode akses PVT: banyak perangkat bebas sekaligus; ganti kode mencabut semuanya; salah kode ditolak', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const R = { token: RESEARCHER_KEY };
  const x = setup(ctx);
  const open = (code) => srv.request('POST', '/api/pvt/session', { body: { code } });

  // Belum ada kode → tidak ada yang bisa masuk.
  assert.equal((await srv.request('GET', '/api/pvt-access', R)).json.code, null);
  assert.equal((await open('ABC123')).status, 401);

  assert.equal((await srv.request('POST', '/api/pvt-access/code', { body: {} })).status, 401, 'hanya peneliti yang membuat kode');
  const made = await srv.request('POST', '/api/pvt-access/code', { ...R, body: {} });
  assert.equal(made.status, 201);
  const code = made.json.code;
  assert.match(code, /^[0-9A-HJKMNP-TV-Z]{6}$/);

  // Tiga perangkat berbeda (mis. tablet anggota peneliti) masuk dengan kode yang sama, ditulis kecil/berspasi.
  const devA = (await open(code.toLowerCase())).json.token;
  const devB = (await open(` ${code.slice(0, 3)}-${code.slice(3)} `)).json.token;
  const devC = (await open(code)).json.token;
  assert.ok(devA && devB && devC && new Set([devA, devB, devC]).size === 3, 'tiap perangkat dapat token sendiri');
  for (const dev of [devA, devB, devC]) {
    assert.equal((await srv.request('GET', '/api/pvt/shifts', { token: dev })).status, 200);
  }
  const st = (await srv.request('GET', '/api/pvt-access', R)).json;
  assert.equal(st.code, code);
  assert.equal(st.devices, 3);
  assert.equal(st.devices_online, 3);

  // Dua perangkat menyimpan hasil peserta berbeda secara bersamaan.
  const [ra, rb] = await Promise.all([
    srv.request('POST', '/api/pvt/results', { token: devA, body: body(ctx, { subjectId: x.subA, shiftId: x.sh.shift_id, phase: 'PRE' }) }),
    srv.request('POST', '/api/pvt/results', { token: devB, body: body(ctx, { subjectId: x.subB, shiftId: x.sh.shift_id, phase: 'PRE' }) })]);
  assert.deepEqual([ra.status, rb.status], [201, 201]);

  // Salah kode: 401; kode lama setelah diganti: 401; semua perangkat lama dicabut.
  assert.equal((await open('ZZZZZZ')).status, 401);
  const rotated = (await srv.request('POST', '/api/pvt-access/code', { ...R, body: {} })).json;
  assert.notEqual(rotated.code, code);
  assert.equal(rotated.devices, 0);
  for (const dev of [devA, devB, devC]) {
    assert.equal((await srv.request('GET', '/api/pvt/shifts', { token: dev })).status, 401, 'perangkat lama dicabut');
  }
  assert.equal((await open(code)).status, 401, 'kode lama tidak berlaku');
  assert.equal((await open(rotated.code)).status, 201);

  // Token perangkat PVT tidak berlaku di rute peneliti maupun peserta kuesioner; token lain tidak berlaku di /api/pvt.
  const dev = (await open(rotated.code)).json.token;
  const tabletToken = tablets.reissueTabletLink(ctx, x.t1).token;
  for (const [m, u] of [['GET', '/api/sessions'], ['GET', '/api/tablets'], ['GET', '/api/shifts'], ['GET', '/api/pvt-access'],
    ['GET', '/api/participant/me/status']]) {
    assert.equal((await srv.request(m, u, { token: dev })).status, 401, u);
  }
  for (const token of [undefined, RESEARCHER_KEY, tabletToken]) {
    assert.equal((await srv.request('GET', '/api/pvt/shifts', { token })).status, 401);
  }
  const listed = (await srv.request('GET', '/api/pvt/shifts', { token: dev })).json.shifts;
  assert.deepEqual(listed.map((s) => s.label), ['Shift PVT']);
  const subjects = (await srv.request('GET', `/api/pvt/shifts/${x.sh.shift_id}/subjects`, { token: dev })).json.subjects;
  assert.deepEqual(subjects.map((s) => s.display_name), ['Alfa', 'Bravo'], 'tombol memakai catatan (nama) subjek');
});

test('kode akses PVT kedaluwarsa → perangkat dan kode ditolak; tebakan kode dibatasi per IP', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const code = pvtWeb.rotateAccessCode(ctx).code;
  const dev = pvtWeb.openDeviceSession(ctx, code).token;
  assert.ok(pvtWeb.resolveDeviceToken(ctx, dev));
  assert.equal(pvtWeb.normalizeCode('o1l-I0 '), '01110');

  let failures = 0;
  for (let i = 0; i < 40; i += 1) {
    const res = await srv.request('POST', '/api/pvt/session', { body: { code: 'WRONG1' } });
    if (res.status === 429) {
      break;
    }
    failures += 1;
  }
  assert.ok(failures <= 31, `tebakan diblokir setelah ~30 kegagalan (terjadi ${failures})`);

  ctx.clock.advance(ctx.config.stationTokenTtlMs + MIN);
  assert.equal(pvtWeb.resolveDeviceToken(ctx, dev), null, 'perangkat ikut kedaluwarsa bersama kode');
  assert.throws(() => pvtWeb.openDeviceSession(ctx, code), { code: 'invalid_code' });
  assert.equal(pvtWeb.accessStatus(ctx).expired, true);
});

test('halaman PVT terpisah dari website peserta kuesioner', async (t) => {
  const ctx = makeCtx();
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  const page = await srv.request('GET', '/pvt/', { raw: true });
  assert.equal(page.status, 200);
  const participantJs = fs.readFileSync(path.join(__dirname, '..', 'web', 'participant', 'app.js'), 'utf8');
  assert.ok(!/\/api\/pvt|pvt-engine/.test(participantJs), 'website peserta kuesioner tidak memuat PVT');
  runFor(ctx, 1000);
});
