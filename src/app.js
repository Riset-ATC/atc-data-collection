'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { AppError, safeEqual } = require('./util');
const { PROTOCOL_DEFAULTS, SESSION_DURATION } = require('./config');
const sessions = require('./services/sessions');
const assessments = require('./services/assessments');
const scheduler = require('./services/scheduler');
const pvt = require('./services/pvt');
const recordings = require('./services/recordings');
const reporting = require('./services/reporting');
const deletion = require('./services/deletion');
const tablets = require('./services/tablets');
const shifts = require('./services/shifts');
const pvtWeb = require('./services/pvtWeb');

const JSON_LIMIT = 64 * 1024;
const IMPORT_LIMIT = 5 * 1024 * 1024;

const SECURITY_HEADERS = {
  'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    + "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'X-Frame-Options': 'DENY',
  'Cross-Origin-Opener-Policy': 'same-origin',
  'Cross-Origin-Resource-Policy': 'same-origin'
};

const STATIC_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml'
};

const STATIC_MOUNTS = [
  ['/p/', 'participant'],
  ['/researcher/', 'researcher'],
  ['/pvt/', 'pvt'],
  ['/shared/', 'shared']
];

/**
 * Membuat handler HTTP tanpa membuka port, sehingga dapat diuji dengan fake clock dan DB in-memory.
 * ctx = { db, clock, config }
 */
function createApp(ctx) {
  const routes = buildRoutes(ctx);
  const limiter = createRateLimiter(ctx);

  async function handle(req, res) {
    const url = new URL(req.url, 'http://local');
    const ip = req.socket.remoteAddress || 'unknown';
    try {
      if (!limiter.allow(ip)) {
        throw new AppError(429, 'rate_limited', 'Terlalu banyak permintaan, coba lagi sebentar');
      }
      if (url.pathname === '/health' && req.method === 'GET') {
        return sendJson(res, 200, { ok: true, server_time_utc: new Date(ctx.clock.now()).toISOString() });
      }
      if (url.pathname.startsWith('/api/')) {
        return await handleApi(req, res, url, ip);
      }
      return serveStatic(req, res, url);
    } catch (error) {
      return sendError(res, error);
    }
  }

  async function handleApi(req, res, url, ip) {
    for (const route of routes) {
      if (route.method !== req.method) {
        continue;
      }
      const match = route.pattern.exec(url.pathname);
      if (!match) {
        continue;
      }
      const actor = route.auth === 'public' ? { kind: 'public' } : authenticate(req, route.auth);
      if (!actor) {
        limiter.authFailure(ip);
        throw new AppError(401, 'unauthorized', 'Akses ditolak');
      }
      const body = req.method === 'POST' ? await readJson(req, route.bodyLimit || JSON_LIMIT) : undefined;
      const result = route.handler({ params: match.groups || {}, query: url.searchParams, body, actor, headers: req.headers,
        authFailure: () => limiter.authFailure(ip) });
      if (result && result.csv !== undefined) {
        res.writeHead(200, { ...SECURITY_HEADERS, 'Content-Type': 'text/csv; charset=utf-8', 'Cache-Control': 'no-store',
          'Content-Disposition': `attachment; filename="${result.filename}"` });
        return res.end(`﻿${result.csv}`);
      }
      return sendJson(res, result.status || 200, result.body);
    }
    throw new AppError(404, 'not_found', 'Endpoint tidak ditemukan');
  }

  function authenticate(req, kind) {
    const header = req.headers.authorization || '';
    const token = header.startsWith('Bearer ') ? header.slice(7).trim() : '';
    if (!token) {
      return null;
    }
    if (kind === 'researcher') {
      return ctx.config.researcherApiKey && safeEqual(token, ctx.config.researcherApiKey) ? { kind: 'researcher' } : null;
    }
    if (kind === 'pvt_device') {
      // DEC-27: perangkat PVT punya token sendiri; tidak berlaku di rute peneliti maupun peserta kuesioner.
      return pvtWeb.resolveDeviceToken(ctx, token);
    }
    if (kind === 'participant') {
      const resolved = sessions.resolveToken(ctx, token);
      if (resolved) {
        return { kind: 'participant', ...resolved };
      }
      // DEC-26: tautan tablet. Penghuni tablet dicari ulang pada SETIAP request (bukan disimpan di tablet).
      const tablet = tablets.resolveTabletToken(ctx, token);
      if (tablet) {
        const occ = tablets.occupantOf(ctx, tablet.tabletCode);
        return { kind: 'participant', stationSlot: tablet.tabletCode, sessionId: occ ? occ.session_id : null,
          sessionParticipantId: occ ? occ.session_participant_id : null };
      }
      return null;
    }
    return null;
  }

  function serveStatic(req, res, url) {
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      throw new AppError(405, 'method_not_allowed', 'Metode tidak diizinkan');
    }
    if (url.pathname === '/') {
      res.writeHead(302, { ...SECURITY_HEADERS, Location: '/researcher/' });
      return res.end();
    }
    if (url.pathname === '/p' || url.pathname === '/researcher') {
      res.writeHead(302, { ...SECURITY_HEADERS, Location: `${url.pathname}/` });
      return res.end();
    }
    const mount = STATIC_MOUNTS.find(([prefix]) => url.pathname.startsWith(prefix));
    if (!mount) {
      throw new AppError(404, 'not_found', 'Tidak ditemukan');
    }
    const root = path.join(ctx.config.webRoot, mount[1]);
    let rel;
    try {
      rel = decodeURIComponent(url.pathname.slice(mount[0].length)) || 'index.html';
    } catch {
      throw new AppError(400, 'bad_path', 'Path tidak valid');
    }
    const filePath = path.resolve(root, rel);
    const type = STATIC_TYPES[path.extname(filePath)];
    // Hanya file di dalam folder web/<mount>, ekstensi yang dikenal. Folder recordings/ tidak pernah dilayani.
    if (!type || (filePath !== root && !filePath.startsWith(root + path.sep)) || !fs.existsSync(filePath)
      || !fs.statSync(filePath).isFile()) {
      throw new AppError(404, 'not_found', 'Tidak ditemukan');
    }
    res.writeHead(200, { ...SECURITY_HEADERS, 'Content-Type': type, 'Cache-Control': 'no-cache' });
    if (req.method === 'HEAD') {
      return res.end();
    }
    return res.end(fs.readFileSync(filePath));
  }

  return { handle, tick: () => scheduler.tick(ctx), ctx };
}

function buildRoutes(ctx) {
  const R = (method, pathPattern, auth, handler, opts = {}) => ({
    method,
    auth,
    handler,
    bodyLimit: opts.bodyLimit,
    pattern: new RegExp(`^${pathPattern.replace(/:([a-zA-Z]+)/g, '(?<$1>[A-Za-z0-9_-]{1,64})')}$`)
  });
  const ok = (body, status = 200) => ({ status, body });
  const spOf = (actor) => {
    if (!actor.sessionParticipantId) {
      throw new AppError(409, 'no_active_session', 'Tidak ada sesi aktif untuk perangkat ini. Tunggu peneliti memulai sesi.');
    }
    return actor.sessionParticipantId;
  };

  return [
    // ----- Peneliti -----
    R('GET', '/api/config', 'researcher', () => ok({
      test_mode: ctx.config.testMode,
      protocol: { period_ms: PROTOCOL_DEFAULTS.periodMs, reminder_interval_ms: PROTOCOL_DEFAULTS.reminderIntervalMs,
        close_grace_ms: PROTOCOL_DEFAULTS.closeGraceMs, defer_reminder_ms: PROTOCOL_DEFAULTS.deferReminderMs },
      session_duration: { default_minutes: SESSION_DURATION.defaultMinutes, min_minutes: SESSION_DURATION.minMinutes,
        max_minutes: SESSION_DURATION.maxMinutes },
      csv_tables: reporting.CSV_TABLES
    })),
    R('GET', '/api/subjects', 'researcher', () => ok({ subjects: sessions.listSubjects(ctx) })),
    R('POST', '/api/subjects', 'researcher', ({ body }) => ok({ subject: sessions.createSubject(ctx, body) }, 201)),
    // Penghapusan permanen (DEC-24): POST agar body konfirmasi terbaca; body.confirm harus sama dengan ID.
    R('POST', '/api/subjects/:subjectId/delete', 'researcher', ({ params, body }) => ok(deletion.deleteSubject(ctx, params.subjectId, body))),
    R('POST', '/api/sessions/:sessionId/delete', 'researcher', ({ params, body }) => ok(deletion.deleteSession(ctx, params.sessionId, body))),
    R('GET', '/api/sessions', 'researcher', () => ok({ sessions: sessions.listSessions(ctx) })),
    R('POST', '/api/sessions', 'researcher', ({ body }) => ok({ session: sessions.createSession(ctx, body) }, 201)),
    R('GET', '/api/sessions/:sessionId/status', 'researcher', ({ params }) => ok(reporting.sessionStatus(ctx, params.sessionId))),
    R('POST', '/api/sessions/:sessionId/participants', 'researcher', ({ params, body }) => {
      const out = sessions.addParticipant(ctx, params.sessionId, body);
      return ok({ ...out, participant_url_path: out.token ? `/p/#t=${out.token}` : null }, 201);
    }),
    R('POST', '/api/sessions/:sessionId/participants/:spId/token', 'researcher', ({ params }) => {
      const out = sessions.reissueToken(ctx, params.sessionId, params.spId);
      return ok({ ...out, participant_url_path: `/p/#t=${out.token}` }, 201);
    }),
    // DEC-27: shift (dua sesi per shift). Waktu mulai hanya jadwal; peneliti menekan Mulai shift / Mulai sesi 2.
    R('GET', '/api/shifts', 'researcher', () => ok({ shifts: shifts.listShifts(ctx) })),
    R('POST', '/api/shifts', 'researcher', ({ body }) => ok({ shift: shifts.createShift(ctx, body || {}) }, 201)),
    R('POST', '/api/shifts/:shiftId/start', 'researcher', ({ params }) => ok({ shift: shifts.startShift(ctx, params.shiftId) })),
    R('POST', '/api/shifts/:shiftId/next', 'researcher', ({ params }) => ok({ shift: shifts.startNextSession(ctx, params.shiftId) })),
    R('POST', '/api/shifts/:shiftId/end', 'researcher', ({ params }) => ok({ shift: shifts.endShift(ctx, params.shiftId) })),
    R('POST', '/api/shifts/:shiftId/delete', 'researcher', ({ params, body }) => ok(deletion.deleteShift(ctx, params.shiftId, body))),
    // DEC-28: kode akses PVT (perangkat bebas). Mengganti kode mencabut semua perangkat yang masuk dengan kode lama.
    R('GET', '/api/pvt-access', 'researcher', () => ok(pvtWeb.accessStatus(ctx))),
    R('POST', '/api/pvt-access/code', 'researcher', () => ok(pvtWeb.rotateAccessCode(ctx), 201)),
    // DEC-26: kelola tablet (jumlah bebas) dan peserta di tiap tablet. Tautan tablet dibuat otomatis saat peserta pertama ditaruh.
    R('GET', '/api/tablets', 'researcher', () => ok({ tablets: tablets.listTablets(ctx) })),
    R('POST', '/api/tablets', 'researcher', () => ok(tablets.addTablet(ctx), 201)),
    R('POST', '/api/tablets/swap', 'researcher', ({ body }) => ok(tablets.swapSubjects(ctx, (body || {}).a, (body || {}).b))),
    R('POST', '/api/tablets/clear', 'researcher', () => ok(tablets.clearTablets(ctx))),
    R('POST', '/api/tablets/:tabletCode/subject', 'researcher', ({ params, body }) => {
      const out = tablets.assignSubject(ctx, params.tabletCode, (body || {}).subject_id);
      return ok({ ...out, tablet_url_path: out.token ? `/p/#s=${out.token}` : null }, 201);
    }),
    R('POST', '/api/tablets/:tabletCode/subject/remove', 'researcher', ({ params }) => ok(tablets.removeSubject(ctx, params.tabletCode))),
    R('POST', '/api/tablets/:tabletCode/token', 'researcher', ({ params }) => {
      const out = tablets.reissueTabletLink(ctx, params.tabletCode);
      return ok({ ...out, tablet_url_path: `/p/#s=${out.token}` }, 201);
    }),
    R('POST', '/api/tablets/:tabletCode/delete', 'researcher', ({ params }) => ok(tablets.deleteTablet(ctx, params.tabletCode))),
    R('POST', '/api/sessions/:sessionId/start', 'researcher', ({ params }) => ok({ session: sessions.startSession(ctx, params.sessionId) })),
    R('POST', '/api/sessions/:sessionId/end', 'researcher', ({ params }) => ok({ session: sessions.endSession(ctx, params.sessionId) })),
    R('GET', '/api/sessions/:sessionId/events', 'researcher', ({ params, query }) => {
      sessions.requireSession(ctx, params.sessionId);
      const after = Number.parseInt(query.get('after') || '0', 10) || 0;
      return ok({ events: reporting.listEvents(ctx, params.sessionId, { afterId: after }) });
    }),
    R('GET', '/api/sessions/:sessionId/export', 'researcher', ({ params, query }) => {
      const format = query.get('format') || 'json';
      if (format === 'csv') {
        const table = query.get('table') || 'assessments';
        return { csv: reporting.exportSessionCsv(ctx, params.sessionId, table), filename: `${params.sessionId}_${table}.csv` };
      }
      if (format !== 'json') {
        throw new AppError(400, 'invalid_input', 'format harus json atau csv');
      }
      return ok(reporting.exportSessionJson(ctx, params.sessionId));
    }),
    R('POST', '/api/sessions/:sessionId/recordings', 'researcher', ({ params, body }) => {
      const info = body || {};
      return ok(recordings.linkRecording(ctx, params.sessionId, info, { clockNote: 'reported_via_api', method: 'api' }), 201);
    }),
    // Opsi A (DEC-23): run di folder pilot lokal yang beririsan dengan sesi; tautan dipilih dengan test_id/run_id.
    R('GET', '/api/sessions/:sessionId/recording-candidates', 'researcher', ({ params }) => {
      const out = recordings.recordingCandidates(ctx, params.sessionId);
      return ok({ available: out.available, candidates: out.candidates, unreadable_runs: out.errors.length });
    }),
    R('POST', '/api/sessions/:sessionId/recordings/link', 'researcher', ({ params, body }) =>
      ok(recordings.linkRunById(ctx, params.sessionId, body || {}, { method: 'dashboard' }), 201)),
    R('POST', '/api/pvt-results/import', 'researcher', ({ body }) => {
      if (!body || typeof body.content !== 'string') {
        throw new AppError(400, 'invalid_input', 'Kirim { file_name, content } berisi teks file JSON/JSONL');
      }
      const fileName = typeof body.file_name === 'string' ? body.file_name.slice(0, 200) : 'upload.json';
      const items = pvt.parsePvtFile(body.content, fileName);
      return ok(pvt.importPvtItems(ctx, items, { via: 'dashboard_upload', sourceFile: fileName }));
    }, { bodyLimit: IMPORT_LIMIT }),

    // ----- Perangkat PVT (DEC-27) -----
    // Publik: tukar kode PVT dengan token perangkat. Kode salah dihitung sebagai kegagalan login (rate limit per IP).
    R('POST', '/api/pvt/session', 'public', ({ body, authFailure }) =>
      ok(pvtWeb.openDeviceSession(ctx, (body || {}).code, { onFailure: authFailure }), 201)),
    R('GET', '/api/pvt/config', 'pvt_device', () => ok({ protocol: pvtWeb.protocol(ctx) })),
    // DEC-30: shift terdaftar → ATC terdaftar → PRE (shift belum dimulai) / POST (shift sudah diakhiri).
    R('GET', '/api/pvt/shifts', 'pvt_device', () => ok({ shifts: pvtWeb.listShifts(ctx) })),
    R('GET', '/api/pvt/shifts/:shiftId/subjects', 'pvt_device', ({ params }) => ok(pvtWeb.shiftSubjects(ctx, params.shiftId))),
    R('GET', '/api/pvt/shifts/:shiftId/subjects/:subjectId', 'pvt_device', ({ params }) =>
      ok(pvtWeb.subjectOverview(ctx, params.shiftId, params.subjectId))),
    R('POST', '/api/pvt/results', 'pvt_device', ({ body }) => {
      const out = pvtWeb.recordResult(ctx, body);
      return ok(out, out.outcome === 'created' ? 201 : 200);
    }, { bodyLimit: IMPORT_LIMIT }),

    // ----- Peserta (identitas dari token, tidak dari request) -----
    R('GET', '/api/participant/me/status', 'participant', ({ actor }) => ok(actor.sessionParticipantId
      ? assessments.participantStatus(ctx, actor.sessionParticipantId)
      : tablets.idleStatus(ctx, actor.stationSlot))),
    R('POST', '/api/participant/assessments/:assessmentId/start', 'participant', ({ actor, params, body }) =>
      ok(assessments.startAssessment(ctx, spOf(actor), params.assessmentId, body))),
    R('POST', '/api/participant/assessments/:assessmentId/submit', 'participant', ({ actor, params, body, headers }) =>
      ok(assessments.submitAssessment(ctx, spOf(actor), params.assessmentId, body, headers['idempotency-key']))),
    R('POST', '/api/participant/assessments/:assessmentId/defer', 'participant', ({ actor, params, body }) =>
      ok(assessments.deferAssessment(ctx, spOf(actor), params.assessmentId, body))),
    R('POST', '/api/participant/assessments/:assessmentId/resume', 'participant', ({ actor, params }) =>
      ok(assessments.resumeAssessment(ctx, spOf(actor), params.assessmentId))),
    R('POST', '/api/participant/reminders/:reminderId/ack', 'participant', ({ actor, params }) =>
      ok(assessments.ackReminder(ctx, spOf(actor), params.reminderId)))
  ];
}

function readJson(req, limit) {
  return new Promise((resolve, reject) => {
    const type = (req.headers['content-type'] || '').split(';')[0].trim();
    const declared = Number(req.headers['content-length'] || 0);
    if (declared > limit) {
      reject(new AppError(413, 'payload_too_large', 'Payload terlalu besar'));
      req.resume();
      return;
    }
    const chunks = [];
    let size = 0;
    let failed = false;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > limit && !failed) {
        failed = true;
        reject(new AppError(413, 'payload_too_large', 'Payload terlalu besar'));
      }
      if (!failed) {
        chunks.push(chunk);
      }
    });
    req.on('error', reject);
    req.on('end', () => {
      if (failed) {
        return;
      }
      if (size === 0) {
        resolve({});
        return;
      }
      if (type !== 'application/json') {
        reject(new AppError(415, 'unsupported_media_type', 'Content-Type harus application/json'));
        return;
      }
      try {
        const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        resolve(parsed && typeof parsed === 'object' ? parsed : {});
      } catch {
        reject(new AppError(400, 'invalid_json', 'Body bukan JSON valid'));
      }
    });
  });
}

/** Rate limit sederhana per IP (in-memory, cukup untuk pilot di jaringan lokal). */
function createRateLimiter(ctx, { perMinute = 1200, authFailuresPerMinute = 30 } = {}) {
  const buckets = new Map();
  const bucket = (ip) => {
    const minute = Math.floor(ctx.clock.now() / 60000);
    let b = buckets.get(ip);
    if (!b || b.minute !== minute) {
      b = { minute, requests: 0, authFailures: 0 };
      buckets.set(ip, b);
      if (buckets.size > 1000) {
        buckets.clear();
        buckets.set(ip, b);
      }
    }
    return b;
  };
  return {
    allow(ip) {
      const b = bucket(ip);
      b.requests += 1;
      return b.requests <= perMinute && b.authFailures < authFailuresPerMinute;
    },
    authFailure(ip) {
      bucket(ip).authFailures += 1;
    }
  };
}

function sendJson(res, status, body) {
  res.writeHead(status, { ...SECURITY_HEADERS, 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(body));
}

function sendError(res, error) {
  if (error instanceof AppError) {
    return sendJson(res, error.status, { error: { code: error.code, message: error.message, detail: error.detail } });
  }
  if (error && typeof error.message === 'string' && /constraint failed/i.test(error.message)) {
    return sendJson(res, 409, { error: { code: 'constraint_violation', message: 'Data bertentangan dengan aturan penyimpanan' } });
  }
  console.error('Unhandled error:', error);
  return sendJson(res, 500, { error: { code: 'internal_error', message: 'Kesalahan server' } });
}

module.exports = { createApp };
