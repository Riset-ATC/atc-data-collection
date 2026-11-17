'use strict';

const { iso } = require('../util');

/** Audit log append-only. Tidak ada fungsi update/delete untuk tabel ini. */
function audit(ctx, { actor, type, sessionId = null, sessionParticipantId = null, entityId = null, detail = {}, atMs }) {
  ctx.db.prepare(`INSERT INTO audit_events
      (at_utc, actor, session_id, session_participant_id, entity_id, type, detail_json)
      VALUES (?, ?, ?, ?, ?, ?, ?)`)
    .run(iso(atMs ?? ctx.clock.now()), actor, sessionId, sessionParticipantId, entityId, type, JSON.stringify(detail));
}

function listEvents(ctx, sessionId, { afterId = 0, limit = 500 } = {}) {
  return ctx.db.prepare(`SELECT * FROM audit_events WHERE session_id = ? AND event_id > ?
      ORDER BY event_id LIMIT ?`).all(sessionId, afterId, limit)
    .map((row) => ({ ...row, detail: JSON.parse(row.detail_json), detail_json: undefined }));
}

module.exports = { audit, listEvents };
