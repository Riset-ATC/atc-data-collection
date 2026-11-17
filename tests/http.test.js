'use strict';

// Lapisan HTTP: otorisasi per aktor, isolasi peserta (CLAUDE.md §10 butir 13), file statis, tanpa PVT di frontend.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { MIN, RESEARCHER_KEY, makeCtx, startHttp } = require('./helpers');

async function withServer(t, opts = {}) {
  const ctx = makeCtx(opts);
  const srv = await startHttp(ctx);
  t.after(() => srv.close());
  return { ctx, ...srv };
}

async function setupViaApi(request) {
  const R = { token: RESEARCHER_KEY };
  const subA = (await request('POST', '/api/subjects', { ...R, body: {} })).json.subject.subject_id;
  const subB = (await request('POST', '/api/subjects', { ...R, body: { note: 'kelompok B' } })).json.subject.subject_id;
  const sessionId = (await request('POST', '/api/sessions', { ...R, body: { label: 'Uji HTTP' } })).json.session.session_id;
  const a = (await request('POST', `/api/sessions/${sessionId}/participants`, { ...R, body: { subject_id: subA, slot_code: 'ATC-01' } })).json;
  const b = (await request('POST', `/api/sessions/${sessionId}/participants`, { ...R, body: { subject_id: subB, slot_code: 'ATC-02' } })).json;
  assert.equal((await request('POST', `/api/sessions/${sessionId}/start`, { ...R, body: {} })).status, 200);
  return { sessionId, tokenA: a.token, tokenB: b.token, subA, subB, linkA: a.participant_url_path };
}

test('[13] peserta A tidak bisa membaca/menulis assessment peserta B', async (t) => {
  const { request } = await withServer(t);
  const s = await setupViaApi(request);
  const statusB = (await request('GET', '/api/participant/me/status', { token: s.tokenB })).json;
  const bId = statusB.current.assessment_id;

  for (const action of ['start', 'defer', 'resume']) {
    const res = await request('POST', `/api/participant/assessments/${bId}/${action}`, { token: s.tokenA, body: { reason: 'tugas_operasional' } });
    assert.equal(res.status, 404, `A ${action} milik B harus 404`);
  }
  const submit = await request('POST', `/api/participant/assessments/${bId}/submit`,
    { token: s.tokenA, body: { kss_score: 5, sp7_score: 3 }, headers: { 'Idempotency-Key': 'cross-key-0001' } });
  assert.equal(submit.status, 404);
  const statusA = (await request('GET', '/api/participant/me/status', { token: s.tokenA })).json;
  assert.notEqual(statusA.current.assessment_id, bId);
  assert.equal(JSON.stringify(statusA).includes(s.subB), false, 'status A tidak memuat identitas B');
  const afterB = (await request('GET', '/api/participant/me/status', { token: s.tokenB })).json;
  assert.equal(afterB.current.status, 'DUE', 'assessment B tidak berubah');
});

test('[13] token peserta ditolak di semua endpoint peneliti; tanpa token → 401', async (t) => {
  const { request } = await withServer(t);
  const s = await setupViaApi(request);
  const researcherRoutes = [
    ['GET', '/api/sessions'], ['GET', '/api/subjects'], ['GET', `/api/sessions/${s.sessionId}/status`],
    ['GET', `/api/sessions/${s.sessionId}/export`], ['POST', `/api/sessions/${s.sessionId}/end`],
    ['POST', `/api/sessions/${s.sessionId}/participants`], ['POST', '/api/pvt-results/import'],
    ['POST', `/api/sessions/${s.sessionId}/recordings`], ['GET', `/api/sessions/${s.sessionId}/recording-candidates`],
    ['POST', `/api/sessions/${s.sessionId}/recordings/link`]
  ];
  for (const [method, url] of researcherRoutes) {
    assert.equal((await request(method, url, { token: s.tokenA, body: method === 'POST' ? {} : undefined })).status, 401, `${method} ${url}`);
  }
  assert.equal((await request('GET', '/api/participant/me/status')).status, 401);
  assert.equal((await request('GET', '/api/participant/me/status', { token: RESEARCHER_KEY })).status, 401,
    'kunci peneliti bukan token peserta');

  // Peneliti: kandidat rekaman berjalan walau folder pilot tidak ada (tes memakai pilotResultsDir = null).
  const cand = await request('GET', `/api/sessions/${s.sessionId}/recording-candidates`, { token: RESEARCHER_KEY });
  assert.equal(cand.status, 200);
  assert.deepEqual(cand.json, { available: false, candidates: [], unreadable_runs: 0 });
  const link = await request('POST', `/api/sessions/${s.sessionId}/recordings/link`,
    { token: RESEARCHER_KEY, body: { test_id: 'manual', run_id: 'x' } });
  assert.equal(link.status, 409);
  assert.equal(link.json.error.code, 'pilot_results_unavailable');
});

test('[13] situs peserta tidak dapat mengakses rekaman, file proyek, atau DB', async (t) => {
  const { request } = await withServer(t);
  const s = await setupViaApi(request);
  const probes = ['/recordings/x.mkv', '/pilot/recordings/', '/p/../../pilot/main.js', '/p/%2e%2e/%2e%2e/src/app.js',
    '/data/questionnaire.sqlite', '/p/..%5C..%5Csrc%5Capp.js', '/researcher/../../package.json', '/.env', '/p/app.json'];
  for (const url of probes) {
    const res = await request('GET', url, { token: s.tokenA, raw: true });
    assert.ok([400, 404].includes(res.status), `${url} → ${res.status}`);
  }
  const page = await request('GET', '/p/', { raw: true });
  assert.equal(page.status, 200);
  assert.match(page.headers.get('content-security-policy'), /default-src 'self'/);
  assert.equal(page.headers.get('x-content-type-options'), 'nosniff');
});

test('[11] frontend peserta tidak memuat modul/rute PVT; API peserta tidak punya rute PVT', async (t) => {
  const dir = path.join(__dirname, '..', 'web', 'participant');
  for (const file of fs.readdirSync(dir)) {
    const text = fs.readFileSync(path.join(dir, file), 'utf8');
    assert.equal(/\/pvt|pvt[._]|performance\.now|reaction|stimulus/i.test(text), false, `${file} tidak boleh memuat kode PVT`);
  }
  const { request } = await withServer(t);
  const s = await setupViaApi(request);
  for (const url of ['/api/participant/pvt/PRE/start', '/api/participant/pvt/POST/submit']) {
    assert.equal((await request('POST', url, { token: s.tokenA, body: {} })).status, 404);
  }
});

test('submit via HTTP: Idempotency-Key, validasi skor, retry identik', async (t) => {
  const { request } = await withServer(t);
  const s = await setupViaApi(request);
  const id = (await request('GET', '/api/participant/me/status', { token: s.tokenA })).json.current.assessment_id;
  assert.equal((await request('POST', `/api/participant/assessments/${id}/start`, { token: s.tokenA, body: {} })).status, 200);
  const noKey = await request('POST', `/api/participant/assessments/${id}/submit`, { token: s.tokenA, body: { kss_score: 5, sp7_score: 3 } });
  assert.equal(noKey.status, 400);
  const bad = await request('POST', `/api/participant/assessments/${id}/submit`,
    { token: s.tokenA, body: { kss_score: 10, sp7_score: 3 }, headers: { 'Idempotency-Key': 'http-key-0001' } });
  assert.equal(bad.status, 400);
  assert.equal(bad.json.error.code, 'invalid_score');
  const send = () => request('POST', `/api/participant/assessments/${id}/submit`,
    { token: s.tokenA, body: { kss_score: 5, sp7_score: 3 }, headers: { 'Idempotency-Key': 'http-key-0001' } });
  const [r1, r2] = await Promise.all([send(), send()]);
  assert.deepEqual([r1.status, r2.status], [200, 200]);
  assert.equal(r1.json.assessment.submitted_at_utc, r2.json.assessment.submitted_at_utc);
});

test('body non-JSON dan payload terlalu besar ditolak', async (t) => {
  const { request, base } = await withServer(t);
  const res = await fetch(`${base}/api/subjects`, { method: 'POST', headers: { Authorization: `Bearer ${RESEARCHER_KEY}`,
    'Content-Type': 'text/plain' }, body: 'x' });
  assert.equal(res.status, 415);
  const big = await request('POST', '/api/subjects', { token: RESEARCHER_KEY, body: { note: 'x'.repeat(70 * 1024) } });
  assert.equal(big.status, 413);
});

test('interval khusus ditolak bila server tidak dalam MODE UJI; diterima dan dilabeli bila MODE UJI', async (t) => {
  const prod = await withServer(t);
  const body = { label: 'Cepat', intervals: { period_seconds: 30, reminder_interval_seconds: 5, close_grace_seconds: 10 } };
  assert.equal((await prod.request('POST', '/api/sessions', { token: RESEARCHER_KEY, body })).status, 403);
  const testSrv = await withServer(t, { testMode: true });
  const created = await testSrv.request('POST', '/api/sessions', { token: RESEARCHER_KEY, body });
  assert.equal(created.status, 201);
  assert.equal(created.json.session.test_mode, 1);
  assert.equal(created.json.session.period_ms, 30000);
});

test('[14 subset] alur penuh lewat HTTP + ekspor JSON/CSV', async (t) => {
  const { request, ctx, app } = await withServer(t);
  const s = await setupViaApi(request);
  const R = { token: RESEARCHER_KEY };
  for (const token of [s.tokenA, s.tokenB]) {
    const id = (await request('GET', '/api/participant/me/status', { token })).json.current.assessment_id;
    await request('POST', `/api/participant/assessments/${id}/start`, { token, body: {} });
    ctx.clock.advance(20 * 1000);
    const r = await request('POST', `/api/participant/assessments/${id}/submit`,
      { token, body: { kss_score: 4, sp7_score: 2 }, headers: { 'Idempotency-Key': `flow-${token.slice(0, 10)}` } });
    assert.equal(r.status, 200);
  }
  ctx.clock.advance(17 * MIN);
  app.tick();
  let st = (await request('GET', `/api/sessions/${s.sessionId}/status`, R)).json;
  assert.ok(st.participants.every((p) => p.current && p.current.kind === 'PERIODIC' && p.current.reminder_count === 1));
  assert.ok(st.participants.every((p) => !p.online), 'tanpa heartbeat > 30 detik → offline');
  await request('GET', '/api/participant/me/status', { token: s.tokenA });
  st = (await request('GET', `/api/sessions/${s.sessionId}/status`, R)).json;
  assert.deepEqual(st.participants.map((p) => p.online), [true, false], 'heartbeat A saja → A online, B offline');
  assert.equal((await request('POST', `/api/sessions/${s.sessionId}/end`, { ...R, body: {} })).status, 200);
  const exp = (await request('GET', `/api/sessions/${s.sessionId}/export?format=json`, R)).json;
  assert.equal(exp.assessments.length, 4);
  assert.equal(exp.assessments.filter((a) => a.status_reason === 'session_closed').length, 2);
  const csv = await request('GET', `/api/sessions/${s.sessionId}/export?format=csv&table=assessments`, { ...R, raw: true });
  assert.equal(csv.status, 200);
  assert.match(csv.headers.get('content-type'), /text\/csv/);
  assert.equal(csv.text.replace(/^﻿/, '').trim().split('\r\n').length, 5);
});
