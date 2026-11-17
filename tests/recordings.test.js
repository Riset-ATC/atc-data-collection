'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const sessions = require('../src/services/sessions');
const recordings = require('../src/services/recordings');
const { FIXTURES, makeCtx, setupTwoParticipants } = require('./helpers');

const RUN_DIR = path.join(FIXTURES, 'pilot-run');

test('membaca meta.json/events.jsonl run pilot dan menautkannya ke sesi, dengan offset tercatat', () => {
  const ctx = makeCtx();
  ctx.clock.set('2026-11-15T01:00:00.000Z');
  const s = setupTwoParticipants(ctx);
  sessions.startSession(ctx, s.sessionId);
  const before = fs.readFileSync(path.join(RUN_DIR, 'meta.json'), 'utf8');

  const info = recordings.readRunDir(RUN_DIR);
  assert.equal(info.recording_uuid, '0b6d3c8e-1111-4222-8333-444455556666');
  assert.equal(info.first_chunk_utc, '2026-11-15T01:02:01.030Z');
  const out = recordings.linkRecording(ctx, s.sessionId, info, { clockNote: 'same_host_system_clock' });
  assert.equal(out.already_linked, false);
  const ev = ctx.db.prepare("SELECT detail_json FROM audit_events WHERE type = 'recording_linked'").get();
  assert.equal(JSON.parse(ev.detail_json).recording_start_minus_session_start_ms, 2 * 60 * 1000);

  assert.equal(recordings.linkRecording(ctx, s.sessionId, info, { clockNote: 'x' }).already_linked, true, 'idempoten');
  const other = setupTwoParticipants(ctx, { label: 'Lain' });
  assert.throws(() => recordings.linkRecording(ctx, other.sessionId, info, { clockNote: 'x' }), { code: 'recording_already_linked' });
  assert.equal(fs.readFileSync(path.join(RUN_DIR, 'meta.json'), 'utf8'), before, 'file pilot tidak diubah');
});

// ---------- Opsi A (DEC-23): deteksi dan tautan otomatis dari folder pilot lokal ----------

const os = require('node:os');
const scheduler = require('../src/services/scheduler');
const { MIN, runFor } = require('./helpers');

/** Folder results/raw sementara meniru pilot/. end=null → run masih berjalan (belum ada end_utc). */
function writeRun(root, testId, runId, start, end) {
  const dir = path.join(root, testId, runId);
  fs.mkdirSync(dir, { recursive: true });
  const meta = { test_id: testId, run_id: runId, status: end ? 'ok' : 'recording', start_utc: start };
  if (end) {
    meta.end_utc = end;
  }
  fs.writeFileSync(path.join(dir, 'meta.json'), `${JSON.stringify(meta, null, 2)}\n`);
  fs.writeFileSync(path.join(dir, 'events.jsonl'), `${JSON.stringify({ type: 'recording_started', utc: start, session_id: `uuid-${runId}` })}\n`);
  return dir;
}

function tmpRoot(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'q-pilot-raw-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

const at = (base, minutes) => new Date(Date.parse(base) + minutes * MIN).toISOString();

test('run yang selesai dan > 50% di dalam sesi → tertaut otomatis saat sesi ditutup (method auto)', (t) => {
  const root = tmpRoot(t);
  const ctx = makeCtx({ pilotResultsDir: root });
  ctx.clock.set('2026-11-15T01:00:00.000Z');
  const T0 = '2026-11-15T01:00:00.000Z';
  const { sessionId } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  writeRun(root, 'manual', 'r-good', at(T0, -1), at(T0, 59));        // mulai 1 mnt sebelum sesi, berhenti 1 mnt sebelum akhir
  writeRun(root, 'manual', 'r-other', at(T0, -120), at(T0, -60));    // tidak beririsan
  const metaBefore = fs.readFileSync(path.join(root, 'manual', 'r-good', 'meta.json'), 'utf8');

  runFor(ctx, 30 * MIN, 60 * 1000);
  const cand = recordings.recordingCandidates(ctx, sessionId).candidates;
  assert.deepEqual(cand.map((c) => c.run_id), ['r-good'], 'hanya run yang beririsan');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM recording_links').get().n, 0, 'sesi aktif: belum ditautkan');

  runFor(ctx, 30 * MIN, 60 * 1000);                                  // durasi habis → tutup otomatis → tautan
  const links = ctx.db.prepare('SELECT * FROM recording_links WHERE session_id = ?').all(sessionId);
  assert.deepEqual(links.map((l) => [l.run_id, l.link_method, l.clock_note]), [['r-good', 'auto', 'local_results_dir']]);
  assert.equal(fs.readFileSync(path.join(root, 'manual', 'r-good', 'meta.json'), 'utf8'), metaBefore, 'folder pilot tidak diubah');
});

test('run tanpa end_utc tidak ditautkan saat tutup; ditautkan scheduler setelah run selesai', (t) => {
  const root = tmpRoot(t);
  const ctx = makeCtx({ pilotResultsDir: root });
  const T0 = '2026-11-15T01:00:00.000Z';
  ctx.clock.set(T0);
  const { sessionId } = setupTwoParticipants(ctx);
  sessions.startSession(ctx, sessionId);
  writeRun(root, 'manual', 'r-live', at(T0, -1), null);              // Electron masih merekam
  runFor(ctx, 60 * MIN, 60 * 1000);
  assert.equal(sessions.getSession(ctx, sessionId).status, 'CLOSED');
  assert.equal(ctx.db.prepare('SELECT COUNT(*) n FROM recording_links').get().n, 0, 'run masih berjalan: tidak ditautkan');
  const c = recordings.recordingCandidates(ctx, sessionId).candidates[0];
  assert.equal(c.finished, false);
  assert.equal(c.auto_eligible, false);

  writeRun(root, 'manual', 'r-live', at(T0, -1), at(T0, 62));        // operator menghentikan rekaman
  runFor(ctx, 2 * MIN, 10 * 1000);
  const link = ctx.db.prepare('SELECT * FROM recording_links').get();
  assert.equal(link.run_id, 'r-live');
  assert.equal(link.link_method, 'auto');
  assert.equal(link.clock_note, recordings.LOCAL_CLOCK_NOTE);
  assert.ok(ctx.db.prepare("SELECT 1 FROM audit_events WHERE type = 'recording_linked' AND actor = 'scheduler'").get());
});

test('satu run melintasi dua sesi berurutan (50/50) tidak ditautkan otomatis; peneliti memilih manual', (t) => {
  const root = tmpRoot(t);
  const ctx = makeCtx({ pilotResultsDir: root });
  const T0 = '2026-11-15T01:00:00.000Z';
  ctx.clock.set(T0);
  const s1 = setupTwoParticipants(ctx, { label: 'S1', shiftCode: 'SHIFT-1', shiftSeq: 1 });
  const s2 = setupTwoParticipants(ctx, { label: 'S2', shiftCode: 'SHIFT-1', shiftSeq: 2 });
  writeRun(root, 'manual', 'r-both', T0, at(T0, 120));
  writeRun(root, 'manual', 'r-s2', at(T0, 60), at(T0, 120));
  sessions.startSession(ctx, s1.sessionId);
  runFor(ctx, 60 * MIN, 60 * 1000);
  sessions.startSession(ctx, s2.sessionId);
  runFor(ctx, 60 * MIN, 60 * 1000);

  const linked = (id) => ctx.db.prepare('SELECT run_id FROM recording_links WHERE session_id = ? ORDER BY run_id').all(id).map((r) => r.run_id);
  assert.deepEqual(linked(s1.sessionId), []);
  assert.deepEqual(linked(s2.sessionId), ['r-s2'], 'run khusus sesi 2 tertaut otomatis');

  const out = recordings.linkRunById(ctx, s1.sessionId, { test_id: 'manual', run_id: 'r-both' });
  assert.equal(out.link.link_method, 'dashboard');
  assert.throws(() => recordings.linkRunById(ctx, s2.sessionId, { test_id: 'manual', run_id: 'r-both' }),
    { code: 'recording_already_linked' });
});

test('linkRunById menolak path aneh, run tak dikenal, dan folder pilot yang tidak ada', (t) => {
  const root = tmpRoot(t);
  const ctx = makeCtx({ pilotResultsDir: root });
  const { sessionId } = setupTwoParticipants(ctx);
  for (const bad of [{ test_id: '..', run_id: 'x' }, { test_id: 'manual', run_id: '../../etc' }, {}]) {
    assert.throws(() => recordings.linkRunById(ctx, sessionId, bad), { code: 'invalid_input' });
  }
  assert.throws(() => recordings.linkRecording(ctx, sessionId, {}, { clockNote: 'x' }), { code: 'invalid_input' },
    'body kosong di rute API lama juga ditolak (bukan 500)');
  assert.throws(() => recordings.linkRunById(ctx, sessionId, { test_id: 'manual', run_id: 'nope' }), { code: 'run_not_found' });
  const none = makeCtx({ pilotResultsDir: path.join(root, 'tidak-ada') });
  const s = setupTwoParticipants(none);
  assert.throws(() => recordings.linkRunById(none, s.sessionId, { test_id: 'manual', run_id: 'x' }),
    { code: 'pilot_results_unavailable' });
  assert.equal(recordings.listRuns(none).available, false);
  scheduler.tick(none);                                               // folder tidak ada tidak membuat scheduler gagal
});
