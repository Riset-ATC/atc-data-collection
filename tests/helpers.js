'use strict';

const http = require('node:http');
const path = require('node:path');
const { openDatabase } = require('../src/db');
const { createFakeClock } = require('../src/clock');
const { loadConfig } = require('../src/config');
const { createApp } = require('../src/app');
const sessions = require('../src/services/sessions');
const assessments = require('../src/services/assessments');
const scheduler = require('../src/services/scheduler');

const MIN = 60 * 1000;
const RESEARCHER_KEY = 'test-researcher-key-0123456789abcdef';

function makeCtx({ testMode = false, dbPath = ':memory:', clock = createFakeClock(), pilotResultsDir = null } = {}) {
  // pilotResultsDir default null: tes tidak pernah membaca folder pilot/ sungguhan kecuali diminta (fixture).
  const config = { ...loadConfig({}, []), testMode, researcherApiKey: RESEARCHER_KEY, pilotResultsDir };
  const db = openDatabase(dbPath, { now: clock.now });
  return { db, clock, config };
}

/** Sesi dengan dua peserta (ATC-01, ATC-02), belum dimulai. */
function setupTwoParticipants(ctx, { label = 'Sesi uji', durationMinutes, shiftCode, shiftSeq } = {}) {
  const session = sessions.createSession(ctx, { label, duration_minutes: durationMinutes, shift_code: shiftCode,
    shift_seq: shiftSeq });
  const a = sessions.addParticipant(ctx, session.session_id, { subject_id: sessions.createSubject(ctx).subject_id, slot_code: 'ATC-01' });
  const b = sessions.addParticipant(ctx, session.session_id, { subject_id: sessions.createSubject(ctx).subject_id, slot_code: 'ATC-02' });
  return {
    sessionId: session.session_id,
    A: { spId: a.participant.session_participant_id, subjectId: a.participant.subject_id, token: a.token },
    B: { spId: b.participant.session_participant_id, subjectId: b.participant.subject_id, token: b.token }
  };
}

let keySeq = 0;
function nextKey() {
  keySeq += 1;
  return `test-key-${keySeq.toString().padStart(6, '0')}`;
}

/** Mulai + submit assessment aktif peserta (baseline atau periodik). */
function completeCurrent(ctx, spId, { kss = 5, sp7 = 3, fillMs = 20 * 1000 } = {}) {
  const status = assessments.participantStatus(ctx, spId);
  if (!status.current) {
    throw new Error('Tidak ada assessment aktif');
  }
  assessments.startAssessment(ctx, spId, status.current.assessment_id);
  ctx.clock.advance(fillMs);
  return assessments.submitAssessment(ctx, spId, status.current.assessment_id, { kss_score: kss, sp7_score: sp7 }, nextKey());
}

function current(ctx, spId) {
  return assessments.participantStatus(ctx, spId).current;
}

function rows(ctx, spId, kind = 'PERIODIC') {
  return ctx.db.prepare('SELECT * FROM assessments WHERE session_participant_id = ? AND kind = ? ORDER BY slot_index').all(spId, kind);
}

/** Majukan fake clock per langkah sambil menjalankan scheduler, meniru tick server. */
function runFor(ctx, ms, stepMs = 1000) {
  const end = ctx.clock.now() + ms;
  while (ctx.clock.now() < end) {
    ctx.clock.advance(Math.min(stepMs, end - ctx.clock.now()));
    scheduler.tick(ctx);
  }
}

/** Server HTTP pada port acak, memakai ctx yang sama (fake clock + DB). */
async function startHttp(ctx) {
  const app = createApp(ctx);
  const server = http.createServer((req, res) => {
    void app.handle(req, res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  async function request(method, urlPath, { token, body, headers = {}, raw = false } = {}) {
    const res = await fetch(base + urlPath, {
      method,
      redirect: 'manual',
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...headers
      },
      body: body !== undefined ? JSON.stringify(body) : undefined
    });
    const text = await res.text();
    let json = null;
    if (!raw) {
      try {
        json = JSON.parse(text);
      } catch {
        json = null;
      }
    }
    return { status: res.status, json, text, headers: res.headers };
  }
  return { base, request, close: () => new Promise((resolve) => server.close(resolve)), app };
}

module.exports = {
  MIN,
  RESEARCHER_KEY,
  FIXTURES: path.join(__dirname, 'fixtures'),
  makeCtx,
  setupTwoParticipants,
  completeCurrent,
  current,
  rows,
  runFor,
  startHttp,
  nextKey
};
