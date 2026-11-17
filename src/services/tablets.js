'use strict';

/**
 * Tablet (DEC-26, menggantikan "stasiun" DEC-25). Tablet = tempat/perangkat tetap (tablet + webcam). Peneliti menambah/menghapus
 * tablet (jumlah bebas) dan menaruh satu peserta (subject_id) di tiap tablet. Tautan tablet dibuat otomatis saat peserta pertama
 * ditaruh, dan terikat ke tablet (bukan ke orang). Saat sesi dimulai, peserta sesi = isi tablet; pada setiap request server mencari
 * penghuni tablet di sesi ACTIVE, sehingga menukar peserta antar tablet langsung berlaku. Identitas tidak pernah dikirim dari tablet.
 */

const { transaction } = require('../db');
const { AppError, newToken, sha256, iso, parseIso } = require('../util');
const { audit } = require('./audit');

const MAX_TABLETS = 20;
const TABLET_CODE = /^TABLET-[1-9][0-9]{0,2}$/;

function labelOf(code) {
  return /^TABLET-(\d+)$/.test(code) ? `Tablet ${code.slice(7)}` : code;
}

function requireTablet(ctx, code) {
  const row = typeof code === 'string' ? ctx.db.prepare('SELECT * FROM tablets WHERE tablet_code = ?').get(code) : null;
  if (!row) {
    throw new AppError(404, 'tablet_not_found', 'Tablet tidak ditemukan');
  }
  return row;
}

/** Tablet yang sedang dipakai sesi ACTIVE tidak boleh diubah isinya/dihapus (peserta sesi tetap yang sudah tercatat). */
function assertNotInActiveSession(ctx, code) {
  const busy = ctx.db.prepare(`SELECT s.session_id FROM session_participants sp JOIN sessions s ON s.session_id = sp.session_id
      WHERE sp.slot_code = ? AND s.status = 'ACTIVE' LIMIT 1`).get(code);
  if (busy) {
    throw new AppError(409, 'tablet_in_session', `${labelOf(code)} sedang dipakai sesi ${busy.session_id} yang ACTIVE. Akhiri sesi dulu.`, busy);
  }
}

/** Nomor berikutnya tidak pernah memakai ulang nomor lama (termasuk yang ada di data sesi lama), supaya riwayat tidak tercampur. */
function nextTabletCode(ctx) {
  let max = 0;
  const scan = (sql) => {
    for (const r of ctx.db.prepare(sql).all()) {
      const m = /^TABLET-(\d+)$/.exec(r.c);
      if (m) {
        max = Math.max(max, Number(m[1]));
      }
    }
  };
  scan('SELECT tablet_code AS c FROM tablets');
  scan('SELECT DISTINCT slot_code AS c FROM session_participants');
  scan('SELECT DISTINCT slot_code AS c FROM station_tokens');
  return `TABLET-${max + 1}`;
}

function addTablet(ctx) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const count = ctx.db.prepare('SELECT COUNT(*) AS n FROM tablets').get().n;
    if (count >= MAX_TABLETS) {
      throw new AppError(409, 'too_many_tablets', `Maksimal ${MAX_TABLETS} tablet`);
    }
    const code = nextTabletCode(ctx);
    if (!TABLET_CODE.test(code)) {
      throw new AppError(409, 'too_many_tablets', 'Nomor tablet sudah habis');
    }
    ctx.db.prepare('INSERT INTO tablets (tablet_code, created_at_utc) VALUES (?, ?)').run(code, iso(now));
    audit(ctx, { actor: 'researcher', type: 'tablet_added', entityId: code, detail: { tablet_code: code } });
    return { tablet_code: code, label: labelOf(code) };
  });
}

/** Hapus tablet: tautannya dicabut dan pesertanya dilepas. Data sesi lama (slot_code) tidak berubah. */
function deleteTablet(ctx, code) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const tablet = requireTablet(ctx, code);
    assertNotInActiveSession(ctx, code);
    ctx.db.prepare('UPDATE station_tokens SET revoked_at_utc = ? WHERE slot_code = ? AND revoked_at_utc IS NULL').run(iso(now), code);
    ctx.db.prepare('DELETE FROM tablets WHERE tablet_code = ?').run(code);
    audit(ctx, { actor: 'researcher', type: 'tablet_deleted', entityId: code, detail: { tablet_code: code, released_subject_id: tablet.subject_id } });
    return { deleted: true, tablet_code: code };
  });
}

function validLink(ctx, code, now) {
  const tok = ctx.db.prepare(`SELECT * FROM station_tokens WHERE slot_code = ? AND revoked_at_utc IS NULL
      ORDER BY created_at_utc DESC LIMIT 1`).get(code);
  return { tok, valid: Boolean(tok && parseIso(tok.expires_at_utc) > now) };
}

function issueLink(ctx, code, now) {
  ctx.db.prepare('UPDATE station_tokens SET revoked_at_utc = ? WHERE slot_code = ? AND revoked_at_utc IS NULL').run(iso(now), code);
  const token = newToken();
  ctx.db.prepare('INSERT INTO station_tokens (token_hash, slot_code, created_at_utc, expires_at_utc) VALUES (?, ?, ?, ?)')
    .run(sha256(token), code, iso(now), iso(now + ctx.config.stationTokenTtlMs));
  audit(ctx, { actor: 'researcher', type: 'station_token_issued', entityId: code,
    detail: { tablet_code: code, expires_at_utc: iso(now + ctx.config.stationTokenTtlMs) } });
  return token;
}

/** Tautan baru (yang lama dicabut). Ditampilkan sekali; hanya hash yang disimpan. */
function reissueTabletLink(ctx, code) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    requireTablet(ctx, code);
    return { tablet_code: code, token: issueLink(ctx, code, now) };
  });
}

/**
 * Taruh peserta di tablet kosong. Tautan tablet dibuat OTOMATIS bila belum ada yang berlaku (token hanya muncul sekali).
 * Satu subjek hanya di satu tablet.
 */
function assignSubject(ctx, code, subjectId) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    const tablet = requireTablet(ctx, code);
    assertNotInActiveSession(ctx, code);
    if (typeof subjectId !== 'string' || !ctx.db.prepare('SELECT 1 FROM subjects WHERE subject_id = ?').get(subjectId)) {
      throw new AppError(404, 'subject_not_found', 'subject_id tidak ditemukan');
    }
    if (tablet.subject_id) {
      throw new AppError(409, 'tablet_occupied', `${labelOf(code)} sudah berisi ${tablet.subject_id}. Hapus peserta dari tablet dulu.`);
    }
    const other = ctx.db.prepare('SELECT tablet_code FROM tablets WHERE subject_id = ?').get(subjectId);
    if (other) {
      throw new AppError(409, 'subject_on_other_tablet', `${subjectId} sudah ada di ${labelOf(other.tablet_code)}.`);
    }
    ctx.db.prepare('UPDATE tablets SET subject_id = ?, assigned_at_utc = ? WHERE tablet_code = ?').run(subjectId, iso(now), code);
    const { valid } = validLink(ctx, code, now);
    const token = valid ? null : issueLink(ctx, code, now);
    audit(ctx, { actor: 'researcher', type: 'tablet_subject_assigned', entityId: code,
      detail: { tablet_code: code, subject_id: subjectId, link_created: Boolean(token) } });
    return { tablet_code: code, subject_id: subjectId, token };
  });
}

function removeSubject(ctx, code) {
  return transaction(ctx.db, () => {
    const tablet = requireTablet(ctx, code);
    assertNotInActiveSession(ctx, code);
    if (!tablet.subject_id) {
      throw new AppError(409, 'tablet_empty', `${labelOf(code)} memang kosong`);
    }
    ctx.db.prepare('UPDATE tablets SET subject_id = NULL, assigned_at_utc = NULL WHERE tablet_code = ?').run(code);
    audit(ctx, { actor: 'researcher', type: 'tablet_subject_removed', entityId: code,
      detail: { tablet_code: code, subject_id: tablet.subject_id } });
    return { tablet_code: code, removed_subject_id: tablet.subject_id };
  });
}

/** Tukar peserta dua tablet (operator bertukar tempat). Keduanya harus terisi. */
function swapSubjects(ctx, a, b) {
  const now = ctx.clock.now();
  return transaction(ctx.db, () => {
    if (a === b) {
      throw new AppError(400, 'invalid_input', 'Pilih dua tablet yang berbeda');
    }
    const ta = requireTablet(ctx, a);
    const tb = requireTablet(ctx, b);
    assertNotInActiveSession(ctx, a);
    assertNotInActiveSession(ctx, b);
    if (!ta.subject_id || !tb.subject_id) {
      throw new AppError(409, 'tablet_empty', 'Kedua tablet harus berisi peserta untuk ditukar');
    }
    // Indeks unik per subjek: kosongkan dulu, baru isi silang.
    ctx.db.prepare('UPDATE tablets SET subject_id = NULL WHERE tablet_code IN (?, ?)').run(a, b);
    ctx.db.prepare('UPDATE tablets SET subject_id = ?, assigned_at_utc = ? WHERE tablet_code = ?').run(tb.subject_id, iso(now), a);
    ctx.db.prepare('UPDATE tablets SET subject_id = ?, assigned_at_utc = ? WHERE tablet_code = ?').run(ta.subject_id, iso(now), b);
    audit(ctx, { actor: 'researcher', type: 'tablet_subjects_swapped',
      detail: { [a]: { from: ta.subject_id, to: tb.subject_id }, [b]: { from: tb.subject_id, to: ta.subject_id } } });
    return { swapped: [{ tablet_code: a, subject_id: tb.subject_id }, { tablet_code: b, subject_id: ta.subject_id }] };
  });
}

/**
 * Kosongkan tablet. subjectIds (opsional) membatasi pada tablet yang berisi subjek tersebut (dipakai penutupan shift otomatis);
 * tanpa itu, semua tablet. Tidak menyentuh tablet milik sesi ACTIVE.
 */
function clearTablets(ctx, { subjectIds = null, actor = 'researcher', reason = 'manual' } = {}) {
  return transaction(ctx.db, () => {
    const rows = ctx.db.prepare('SELECT * FROM tablets WHERE subject_id IS NOT NULL').all()
      .filter((t) => !subjectIds || subjectIds.includes(t.subject_id));
    const cleared = [];
    for (const t of rows) {
      if (actor === 'researcher') {
        assertNotInActiveSession(ctx, t.tablet_code);
      }
      ctx.db.prepare('UPDATE tablets SET subject_id = NULL, assigned_at_utc = NULL WHERE tablet_code = ?').run(t.tablet_code);
      cleared.push({ tablet_code: t.tablet_code, subject_id: t.subject_id });
    }
    if (cleared.length > 0) {
      audit(ctx, { actor, type: 'tablets_cleared', detail: { reason, cleared } });
    }
    return { cleared };
  });
}

/** Token tablet → tablet_code; null bila tidak dikenal/dicabut/kedaluwarsa/tablet dihapus. Sekaligus heartbeat tablet. */
function resolveTabletToken(ctx, token) {
  if (typeof token !== 'string' || token.length < 20 || token.length > 100) {
    return null;
  }
  const now = ctx.clock.now();
  const hash = sha256(token);
  const row = ctx.db.prepare('SELECT * FROM station_tokens WHERE token_hash = ?').get(hash);
  if (!row || row.revoked_at_utc || parseIso(row.expires_at_utc) <= now) {
    return null;
  }
  if (!ctx.db.prepare('SELECT 1 FROM tablets WHERE tablet_code = ?').get(row.slot_code)) {
    return null;
  }
  ctx.db.prepare('UPDATE station_tokens SET last_seen_at_utc = ? WHERE token_hash = ?').run(iso(now), hash);
  return { tabletCode: row.slot_code };
}

/**
 * Penghuni tablet saat ini:
 *  1. peserta di sesi ACTIVE yang memakai tablet itu;
 *  2. bila tidak ada: peserta sesi CLOSED yang masih dalam grace dan punya form IN_PROGRESS.
 */
function occupantOf(ctx, code) {
  const now = ctx.clock.now();
  const active = ctx.db.prepare(`SELECT sp.* FROM session_participants sp JOIN sessions s ON s.session_id = sp.session_id
      WHERE sp.slot_code = ? AND s.status = 'ACTIVE' ORDER BY s.started_at_utc DESC LIMIT 1`).get(code);
  if (active) {
    return active;
  }
  const inGrace = ctx.db.prepare(`SELECT sp.*, s.ended_at_utc, s.close_grace_ms FROM session_participants sp
      JOIN sessions s ON s.session_id = sp.session_id
      WHERE sp.slot_code = ? AND s.status = 'CLOSED' AND EXISTS (SELECT 1 FROM assessments a
        WHERE a.session_participant_id = sp.session_participant_id AND a.status = 'IN_PROGRESS')
      ORDER BY s.ended_at_utc DESC LIMIT 1`).get(code);
  if (inGrace && now <= parseIso(inGrace.ended_at_utc) + inGrace.close_grace_ms) {
    return inGrace;
  }
  return null;
}

/** Tampilan tablet saat tidak ada sesi aktif ("menunggu sesi berikutnya"). */
function idleStatus(ctx, code) {
  const now = ctx.clock.now();
  const tablet = ctx.db.prepare('SELECT * FROM tablets WHERE tablet_code = ?').get(code);
  const upcoming = ctx.db.prepare(`SELECT label, shift_code, shift_seq FROM sessions WHERE status = 'DRAFT' ORDER BY created_at_utc DESC LIMIT 1`).get();
  return {
    server_time_utc: iso(now),
    idle: true,
    station: { slot_code: code, label: labelOf(code), assigned_subject_id: tablet ? tablet.subject_id : null },
    session: null,
    participant: null,
    current: null,
    reminder: null,
    next_due_at_utc: null,
    last_submitted_at_utc: null,
    upcoming_session: upcoming ? { label: upcoming.label, shift_code: upcoming.shift_code, shift_seq: upcoming.shift_seq } : null
  };
}

/** Daftar tablet untuk dashboard: peserta, tautan, online/offline, dan penghuni sesi aktif. */
function listTablets(ctx) {
  const now = ctx.clock.now();
  const rows = ctx.db.prepare('SELECT * FROM tablets').all()
    .sort((x, y) => Number(x.tablet_code.slice(7)) - Number(y.tablet_code.slice(7)));
  return rows.map((t) => {
    const { tok, valid } = validLink(ctx, t.tablet_code, now);
    const lastSeen = tok ? parseIso(tok.last_seen_at_utc) : null;
    const occ = occupantOf(ctx, t.tablet_code);
    return {
      tablet_code: t.tablet_code,
      label: labelOf(t.tablet_code),
      subject_id: t.subject_id,
      assigned_at_utc: t.assigned_at_utc,
      has_link: valid,
      link_expired: Boolean(tok && !valid),
      link_created_at_utc: tok ? tok.created_at_utc : null,
      link_expires_at_utc: tok ? tok.expires_at_utc : null,
      last_seen_at_utc: tok ? tok.last_seen_at_utc : null,
      online: lastSeen !== null && now - lastSeen <= ctx.config.onlineWindowMs,
      occupant: occ ? { session_id: occ.session_id, subject_id: occ.subject_id, session_participant_id: occ.session_participant_id } : null
    };
  });
}

module.exports = { labelOf, addTablet, deleteTablet, reissueTabletLink, assignSubject, removeSubject, swapSubjects, clearTablets,
  resolveTabletToken, occupantOf, idleStatus, listTablets, requireTablet };
