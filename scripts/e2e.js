'use strict';

/**
 * Tes end-to-end lokal (CLAUDE.md §10 butir 14) dengan server sungguhan dalam MODE UJI:
 * peneliti mulai sesi → dua peserta mengisi baseline → due/reminder (interval dipercepat) → submit/defer
 * → akhir sesi (grace) → impor PVT PRE/POST via CLI file → ekspor JSON/CSV diverifikasi → restart server, data bertahan.
 *
 * Interval uji: periode 6 dtk, reminder 2 dtk, grace 3 dtk (diberi label test_mode di DB/ekspor).
 * Memakai DB sementara; tidak menyentuh data/ maupun pilot/.
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn, execFileSync } = require('node:child_process');

const ROOT = path.join(__dirname, '..');
const KEY = `e2e-${require('node:crypto').randomBytes(16).toString('hex')}`;
const PERIOD_S = 6;
const REMINDER_S = 2;
const GRACE_S = 3;

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'q-e2e-'));
const dbPath = path.join(tmp, 'e2e.sqlite');
const env = { ...process.env, RESEARCHER_API_KEY: KEY, QUESTIONNAIRE_TEST_MODE: '1', DB_PATH: dbPath, HOST: '127.0.0.1',
  PORT: '0', TICK_MS: '200' };
const log = [];
const step = (msg) => {
  log.push(`${new Date().toISOString()} ${msg}`);
  console.log(`• ${msg}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function startServer() {
  const child = spawn(process.execPath, ['src/server.js'], { cwd: ROOT, env, stdio: ['ignore', 'pipe', 'pipe'] });
  let stderr = '';
  child.stderr.on('data', (d) => {
    stderr += d;
  });
  return new Promise((resolve, reject) => {
    let out = '';
    child.stdout.on('data', (d) => {
      out += d;
      const m = /berjalan di http:\/\/([\d.]+):(\d+)/.exec(out);
      if (m) {
        resolve({ child, base: `http://127.0.0.1:${m[2]}` });
      }
    });
    child.on('exit', (code) => reject(new Error(`server keluar (${code}): ${stderr}`)));
    setTimeout(() => reject(new Error(`server tidak siap: ${out} ${stderr}`)), 10000);
  });
}

async function stopServer(child) {
  const exited = new Promise((r) => child.once('exit', r));
  child.kill('SIGTERM');
  await Promise.race([exited, sleep(3000)]);
  if (child.exitCode === null) {
    child.kill('SIGKILL');
  }
}

function client(base) {
  return async (method, url, { token = KEY, body, headers = {} } = {}) => {
    const res = await fetch(base + url, { method, headers: { Authorization: `Bearer ${token}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}), ...headers }, body: body ? JSON.stringify(body) : undefined });
    const text = await res.text();
    let json = null;
    try {
      json = JSON.parse(text.replace(/^﻿/, ''));
    } catch {
      json = null;
    }
    if (!res.ok) {
      throw new Error(`${method} ${url} → ${res.status} ${text}`);
    }
    return { json, text };
  };
}

async function waitFor(fn, label, timeoutMs = 15000) {
  const end = Date.now() + timeoutMs;
  for (;;) {
    const v = await fn();
    if (v) {
      return v;
    }
    if (Date.now() > end) {
      throw new Error(`timeout menunggu: ${label}`);
    }
    await sleep(150);
  }
}

async function main() {
  let { child, base } = await startServer();
  let api = client(base);
  step(`server MODE UJI di ${base}, DB ${dbPath}`);
  try {
    const subA = (await api('POST', '/api/subjects', { body: {} })).json.subject.subject_id;
    const subB = (await api('POST', '/api/subjects', { body: {} })).json.subject.subject_id;
    const sessionId = (await api('POST', '/api/sessions', { body: { label: 'E2E pilot',
      intervals: { period_seconds: PERIOD_S, reminder_interval_seconds: REMINDER_S, close_grace_seconds: GRACE_S } } })).json.session.session_id;
    const A = (await api('POST', `/api/sessions/${sessionId}/participants`, { body: { subject_id: subA, slot_code: 'ATC-01' } })).json;
    const B = (await api('POST', `/api/sessions/${sessionId}/participants`, { body: { subject_id: subB, slot_code: 'ATC-02' } })).json;
    step(`sesi ${sessionId}, ATC-01=${subA}, ATC-02=${subB}`);

    const me = (tok) => api('GET', '/api/participant/me/status', { token: tok }).then((r) => r.json);
    assert.equal((await me(A.token)).current, null, 'DRAFT: belum ada kuesioner');
    await api('POST', `/api/sessions/${sessionId}/start`, { body: {} });
    step('sesi dimulai');

    const fill = async (tok, kss, sp7) => {
      const cur = (await me(tok)).current;
      await api('POST', `/api/participant/assessments/${cur.assessment_id}/start`, { token: tok, body: {} });
      const key = `e2e-${cur.assessment_id}`;
      const send = () => api('POST', `/api/participant/assessments/${cur.assessment_id}/submit`,
        { token: tok, body: { kss_score: kss, sp7_score: sp7 }, headers: { 'Idempotency-Key': key } });
      const [r1, r2] = await Promise.all([send(), send()]);  // tap ganda
      assert.equal(r1.json.assessment.submitted_at_utc, r2.json.assessment.submitted_at_utc);
      return cur;
    };

    await fill(A.token, 3, 2);
    step('ATC-01 submit baseline');
    await sleep(2000);
    await fill(B.token, 4, 3);
    step('ATC-02 submit baseline 2 dtk kemudian');

    const st0 = (await api('GET', `/api/sessions/${sessionId}/status`)).json;
    const [pA, pB] = st0.participants;
    assert.notEqual(pA.schedule_anchor_at_utc, pB.schedule_anchor_at_utc, 'anchor berbeda');
    const dueA = Date.parse(pA.schedule_anchor_at_utc) + PERIOD_S * 1000;

    const curA = await waitFor(async () => {
      const s = await me(A.token);
      return s.current && s.current.kind === 'PERIODIC' ? s.current : null;
    }, 'slot periodik ATC-01');
    assert.equal(Date.parse(curA.scheduled_at_utc), dueA, 'due = anchor + periode');
    step(`ATC-01 slot #1 DUE pada ${curA.scheduled_at_utc}`);

    const rem = await waitFor(async () => (await me(A.token)).reminder, 'reminder ATC-01');
    assert.equal(Date.parse(rem.reminder_due_at_utc), dueA + REMINDER_S * 1000, 'reminder pertama = due + interval');
    await api('POST', `/api/participant/reminders/${rem.reminder_id}/ack`, { token: A.token, body: {} });
    step(`reminder #1 ATC-01 pada ${rem.reminder_due_at_utc}, banner di-ack`);
    await fill(A.token, 6, 4);
    step('ATC-01 submit slot #1 (terlambat)');

    const curB = await waitFor(async () => {
      const s = await me(B.token);
      return s.current && s.current.kind === 'PERIODIC' ? s.current : null;
    }, 'slot periodik ATC-02');
    await api('POST', `/api/participant/assessments/${curB.assessment_id}/defer`, { token: B.token, body: { reason: 'tugas_operasional' } });
    step('ATC-02 menunda slot #1 (tugas operasional)');
    await sleep(REMINDER_S * 1000 + 500);
    const deferredRow = (await me(B.token)).current;
    assert.equal(deferredRow.status, 'DEFERRED');
    assert.equal(deferredRow.reminder_count, 0, 'tidak ada reminder selama DEFERRED');
    await api('POST', `/api/participant/assessments/${curB.assessment_id}/start`, { token: B.token, body: {} });
    step('ATC-02 mulai mengisi dari DEFERRED, sesi diakhiri sebelum submit');

    await api('POST', `/api/sessions/${sessionId}/end`, { body: {} });
    const subRes = await api('POST', `/api/participant/assessments/${curB.assessment_id}/submit`,
      { token: B.token, body: { kss_score: 7, sp7_score: 5 }, headers: { 'Idempotency-Key': `e2e-grace-${curB.assessment_id}` } });
    assert.equal(subRes.json.assessment.submitted_after_session_end, true);
    step('ATC-02 submit dalam grace → submitted_after_session_end');

    // PVT dari sistem terpisah, via file JSON.
    const template = fs.readFileSync(path.join(ROOT, 'tests', 'fixtures', 'pvt-template.json'), 'utf8');
    const ended = (await api('GET', `/api/sessions/${sessionId}/status`)).json.session.ended_at_utc;
    const mk = (sub, phase, start) => JSON.parse(template.split('{{RUN_ID}}').join(`e2e-${sub}-${phase}`)
      .split('{{SUBJECT_ID}}').join(sub).split('{{SESSION_ID}}').join(sessionId).split('{{PHASE}}').join(phase)
      .split('{{STARTED}}').join(new Date(start).toISOString()).split('{{ENDED}}').join(new Date(start + 180000).toISOString()));
    const started = Date.parse(st0.session.started_at_utc);
    const pvtFile = path.join(tmp, 'pvt-hasil.jsonl');
    fs.writeFileSync(pvtFile, [mk(subA, 'PRE', started - 600000), mk(subB, 'PRE', started - 590000),
      mk(subA, 'POST', Date.parse(ended) + 60000), mk(subB, 'POST', Date.parse(ended) + 70000)].map((x) => JSON.stringify(x)).join('\n'));
    const cli = execFileSync(process.execPath, ['scripts/import-pvt.js', pvtFile], { cwd: ROOT, env, encoding: 'utf8' });
    assert.match(cli, /4 baru, 0 duplikat, 0 ditolak/);
    const cli2 = execFileSync(process.execPath, ['scripts/import-pvt.js', pvtFile], { cwd: ROOT, env, encoding: 'utf8' });
    assert.match(cli2, /0 baru, 4 duplikat, 0 ditolak/);
    step('PVT PRE/POST diimpor via CLI file; impor ulang idempoten');

    // Ekspor
    const exp = (await api('GET', `/api/sessions/${sessionId}/export?format=json`)).json;
    assert.equal(exp.session.test_mode, true);
    const subm = exp.assessments.filter((a) => a.status === 'SUBMITTED');
    assert.equal(subm.length, 4, 'baseline A, baseline B, #1 A, #1 B');
    assert.ok(subm.every((a) => a.kss_score >= 1 && a.kss_score <= 9 && a.sp7_score >= 1 && a.sp7_score <= 7));
    assert.ok(exp.reminders.some((r) => r.displayed_ack_at_utc), 'ack reminder tercatat');
    assert.equal(exp.pvt_results.length, 4);
    assert.deepEqual(exp.pvt_results.map((r) => r.flags.length), [0, 0, 0, 0]);
    assert.ok(exp.events.length > 15);
    for (const table of ['assessments', 'reminders', 'pvt_results', 'pvt_trials', 'events']) {
      const csv = (await api('GET', `/api/sessions/${sessionId}/export?format=csv&table=${table}`)).text;
      assert.ok(csv.replace(/^﻿/, '').split('\r\n').length > 2, `CSV ${table} berisi data`);
    }
    step('ekspor JSON + CSV terverifikasi');

    // Restart: status dari DB.
    await stopServer(child);
    ({ child, base } = await startServer());
    api = client(base);
    const after = (await api('GET', `/api/sessions/${sessionId}/export?format=json`)).json;
    assert.equal(after.assessments.length, exp.assessments.length);
    assert.equal(after.session.status, 'CLOSED');
    step('restart server: data dan status bertahan');

    const outDir = path.join(ROOT, 'test-output');
    fs.mkdirSync(outDir, { recursive: true });
    const outFile = path.join(outDir, `e2e-${new Date().toISOString().replace(/[:.]/g, '-')}.json`);
    fs.writeFileSync(outFile, JSON.stringify({ log, export: after }, null, 2));
    console.log(`\nE2E LULUS. Ekspor contoh: ${outFile}`);
  } finally {
    await stopServer(child);
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

main().catch((error) => {
  console.error(`\nE2E GAGAL: ${error.stack || error.message}`);
  process.exitCode = 1;
});
