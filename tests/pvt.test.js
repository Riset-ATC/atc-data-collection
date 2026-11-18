'use strict';

// Integrasi PVT eksternal (ADR-0001, CLAUDE.md §10 butir 11–12 versi baru).

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const sessions = require('../src/services/sessions');
const pvt = require('../src/services/pvt');
const reporting = require('../src/services/reporting');
const { MIN, FIXTURES, makeCtx, setupTwoParticipants, completeCurrent, runFor } = require('./helpers');

const TEMPLATE = fs.readFileSync(path.join(FIXTURES, 'pvt-template.json'), 'utf8');

function payload(vars, overrides = {}) {
  let text = TEMPLATE;
  for (const [k, v] of Object.entries(vars)) {
    text = text.split(`{{${k}}}`).join(v);
  }
  return { ...JSON.parse(text), ...overrides };
}

function isoAt(ctx, offsetMs) {
  return new Date(ctx.clock.now() + offsetMs).toISOString();
}

function pre(ctx, s, who, extra = {}) {
  return payload({ RUN_ID: `run-${who.subjectId}-PRE`, SUBJECT_ID: who.subjectId, SESSION_ID: s.sessionId, PHASE: 'PRE',
    STARTED: isoAt(ctx, -10 * MIN), ENDED: isoAt(ctx, -7 * MIN) }, extra);
}

test('PRE dan POST tersimpan terpisah, payload utuh dan trial disimpan apa adanya', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  const r1 = pvt.importPvtResult(ctx, pre(ctx, s, s.A), { via: 'file_cli' });
  assert.equal(r1.outcome, 'created');
  assert.deepEqual(r1.flags, []);
  sessions.startSession(ctx, s.sessionId);
  completeCurrent(ctx, s.A.spId);
  sessions.endSession(ctx, s.sessionId);
  ctx.clock.advance(2 * MIN);
  const post = payload({ RUN_ID: 'run-A-POST', SUBJECT_ID: s.A.subjectId, SESSION_ID: s.sessionId, PHASE: 'POST',
    STARTED: isoAt(ctx, 0), ENDED: isoAt(ctx, 3 * MIN) });
  assert.equal(pvt.importPvtResult(ctx, post, { via: 'file_cli' }).outcome, 'created');

  const exp = reporting.exportSessionJson(ctx, s.sessionId);
  assert.deepEqual(exp.pvt_results.map((r) => r.phase).sort(), ['POST', 'PRE']);
  assert.equal(exp.pvt_trials.length, 6);
  const stored = ctx.db.prepare('SELECT payload_json FROM pvt_results WHERE pvt_run_id = ?').get('run-A-POST');
  assert.deepEqual(JSON.parse(stored.payload_json), post, 'payload asli tersimpan utuh');
  const falseStart = exp.pvt_trials.find((t) => t.outcome === 'FALSE_START');
  assert.equal(falseStart.rt_ms, null, 'RT tidak dihitung ulang dari onset/response');
});

test('impor ulang payload identik idempoten; pvt_run_id sama dengan isi berbeda → 409 tercatat', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  const p = pre(ctx, s, s.A);
  assert.equal(pvt.importPvtResult(ctx, p, { via: 'file_cli' }).outcome, 'created');
  const again = pvt.importPvtResult(ctx, JSON.parse(JSON.stringify(p)), { via: 'dashboard_upload' });
  assert.equal(again.outcome, 'duplicate');
  assert.equal(again.status, 200);
  const changed = pvt.importPvtResult(ctx, { ...p, summary: { ...p.summary, median_rt_ms: 999 } }, { via: 'file_cli' });
  assert.equal(changed.status, 409);
  assert.equal(changed.code, 'pvt_run_id_conflict');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM pvt_results').get().n, 1);
  assert.equal(ctx.db.prepare("SELECT COUNT(*) n FROM integration_rejections WHERE reason_code = 'pvt_run_id_conflict'").get().n, 1);
});

test('COMPLETED kedua untuk fase yang sama → konflik; percobaan INTERRUPTED/ABORTED boleh lebih dari satu', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  const base = pre(ctx, s, s.A);
  assert.equal(pvt.importPvtResult(ctx, { ...base, pvt_run_id: 'try-1', status: 'INTERRUPTED' }, { via: 'file_cli' }).outcome, 'created');
  assert.equal(pvt.importPvtResult(ctx, { ...base, pvt_run_id: 'try-2', status: 'ABORTED' }, { via: 'file_cli' }).outcome, 'created');
  assert.equal(pvt.importPvtResult(ctx, { ...base, pvt_run_id: 'try-3' }, { via: 'file_cli' }).outcome, 'created');
  const dup = pvt.importPvtResult(ctx, { ...base, pvt_run_id: 'try-4' }, { via: 'file_cli' });
  assert.equal(dup.code, 'completed_exists');
  const status = pvt.pvtStatusFor(ctx, s.A.spId);
  assert.equal(status.PRE.state, 'DITERIMA');
  assert.equal(status.PRE.attempts, 3);
  assert.equal(status.POST.state, 'BELUM ADA DATA');
});

test('subject bukan anggota sesi, sesi tak dikenal, atau skema rusak → ditolak dan tercatat', () => {
  const ctx = makeCtx();
  const s1 = setupTwoParticipants(ctx, { label: 'Sesi satu' });
  const s2 = setupTwoParticipants(ctx, { label: 'Sesi dua' });
  const crossed = pre(ctx, s1, s2.A);                         // subject sesi 2 dikirim ke sesi 1
  assert.equal(pvt.importPvtResult(ctx, crossed, { via: 'file_cli' }).code, 'subject_not_in_session');
  assert.equal(pvt.importPvtResult(ctx, { ...pre(ctx, s1, s1.A), session_id: 'S-NOPE0000' }, { via: 'file_cli' }).code, 'unknown_session');
  const broken = pvt.importPvtResult(ctx, { ...pre(ctx, s1, s1.A), phase: 'MID', status: 'COMPLETED', summary: undefined }, { via: 'file_cli' });
  assert.equal(broken.code, 'invalid_schema');
  assert.ok(broken.errors.some((e) => e.includes('phase')));
  assert.ok(broken.errors.some((e) => e.includes('summary')));
  assert.equal(pvt.importPvtResult(ctx, 'bukan objek', { via: 'file_cli' }).code, 'invalid_schema');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM pvt_results').get().n, 0);
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM integration_rejections').get().n, 4);
});

test('waktu tidak cocok ditandai (flag), tidak ditolak', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  sessions.startSession(ctx, s.sessionId);
  ctx.clock.advance(MIN);
  const latePre = payload({ RUN_ID: 'late-pre', SUBJECT_ID: s.A.subjectId, SESSION_ID: s.sessionId, PHASE: 'PRE',
    STARTED: isoAt(ctx, 0), ENDED: isoAt(ctx, 3 * MIN) });
  assert.deepEqual(pvt.importPvtResult(ctx, latePre, { via: 'file_cli' }).flags, ['pre_after_session_start']);
  const earlyPost = payload({ RUN_ID: 'early-post', SUBJECT_ID: s.A.subjectId, SESSION_ID: s.sessionId, PHASE: 'POST',
    STARTED: isoAt(ctx, 0), ENDED: isoAt(ctx, 60 * 1000) });
  assert.deepEqual(pvt.importPvtResult(ctx, earlyPost, { via: 'file_cli' }).flags.sort(), ['duration_mismatch', 'post_before_session_end']);
});

test('file JSONL dan array JSON diparse; baris rusak dilaporkan', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  const a = pre(ctx, s, s.A);
  const b = pre(ctx, s, s.B);
  const parsed = pvt.parsePvtFile(`${JSON.stringify(a)}\n\n${JSON.stringify(b)}\n`, 'hasil.jsonl');
  const res = pvt.importPvtItems(ctx, parsed, { via: 'file_cli', sourceFile: 'hasil.jsonl' });
  assert.deepEqual([res.created, res.duplicate, res.rejected], [2, 0, 0]);
  assert.equal(pvt.parsePvtFile(JSON.stringify([a, b]), 'x.json').length, 2);
  assert.throws(() => pvt.parsePvtFile('{"a":1}\n{rusak', 'x.jsonl'), { code: 'invalid_json' });
});

test('[12] siklus sesi lengkap berjalan tanpa data PVT sama sekali, dan tetap berjalan setelah impor PVT gagal', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  pvt.importPvtResult(ctx, { garbage: true }, { via: 'file_cli' });             // kegagalan integrasi
  sessions.startSession(ctx, s.sessionId);
  completeCurrent(ctx, s.A.spId);
  completeCurrent(ctx, s.B.spId);
  runFor(ctx, 15 * MIN);
  completeCurrent(ctx, s.A.spId);
  sessions.endSession(ctx, s.sessionId);
  const exp = reporting.exportSessionJson(ctx, s.sessionId);
  assert.equal(exp.session.status, 'CLOSED');
  assert.equal(exp.pvt_results.length, 0);
  assert.equal(exp.assessments.filter((a) => a.status === 'SUBMITTED').length, 3);
  const status = reporting.sessionStatus(ctx, s.sessionId);
  assert.equal(status.participants[0].pvt.PRE.state, 'BELUM ADA DATA');
});

test('ekspor CSV hasil PVT dan trial', () => {
  const ctx = makeCtx();
  const s = setupTwoParticipants(ctx);
  pvt.importPvtResult(ctx, pre(ctx, s, s.A), { via: 'file_cli' });
  const csv = reporting.exportSessionCsv(ctx, s.sessionId, 'pvt_results');
  const [header, row] = csv.trim().split('\r\n');
  assert.ok(header.startsWith('pvt_result_id,pvt_run_id,source_system,shift_id,session_id,subject_id'));
  assert.ok(row.includes(s.A.subjectId));
  const trials = reporting.exportSessionCsv(ctx, s.sessionId, 'pvt_trials').trim().split('\r\n');
  assert.equal(trials.length, 4);
});
