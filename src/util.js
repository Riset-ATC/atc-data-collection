'use strict';

const crypto = require('node:crypto');

/** Error yang membawa status HTTP dan kode mesin yang stabil. */
class AppError extends Error {
  constructor(status, code, message, detail) {
    super(message || code);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

const CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';

/** ID opaque acak, mis. newId('S', 8) → "S-7KQ2M9XA". Tidak memuat informasi apa pun. */
function newId(prefix, length) {
  const bytes = crypto.randomBytes(length);
  let out = '';
  for (let i = 0; i < length; i += 1) {
    out += CROCKFORD[bytes[i] % 32];
  }
  return `${prefix}-${out}`;
}

function newToken() {
  return crypto.randomBytes(24).toString('base64url');
}

function sha256(value) {
  return crypto.createHash('sha256').update(value).digest('hex');
}

function iso(ms) {
  return new Date(ms).toISOString();
}

function parseIso(value) {
  return value ? Date.parse(value) : null;
}

const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$/;

function isIsoUtc(value) {
  return typeof value === 'string' && ISO_UTC.test(value) && Number.isFinite(Date.parse(value));
}

/** Pembanding konstan-waktu untuk kunci rahasia. */
function safeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') {
    return false;
  }
  const ha = crypto.createHash('sha256').update(a).digest();
  const hb = crypto.createHash('sha256').update(b).digest();
  return crypto.timingSafeEqual(ha, hb) && a.length === b.length;
}

/** JSON dengan kunci terurut, untuk hash payload yang stabil. */
function canonicalJson(value) {
  if (Array.isArray(value)) {
    return `[${value.map(canonicalJson).join(',')}]`;
  }
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((k) => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** Teks pendek non-PII: huruf, angka, spasi, dan tanda baca sederhana. */
function cleanShortText(value, { field, max, required = false }) {
  if (value === undefined || value === null || value === '') {
    if (required) {
      throw new AppError(400, 'invalid_input', `${field} wajib diisi`);
    }
    return null;
  }
  if (typeof value !== 'string') {
    throw new AppError(400, 'invalid_input', `${field} harus berupa teks`);
  }
  const trimmed = value.trim();
  if (trimmed.length === 0 && required) {
    throw new AppError(400, 'invalid_input', `${field} wajib diisi`);
  }
  if (trimmed.length > max) {
    throw new AppError(400, 'invalid_input', `${field} maksimal ${max} karakter`);
  }
  if (!/^[\p{L}\p{N} .,:;()/_#+-]*$/u.test(trimmed)) {
    throw new AppError(400, 'invalid_input', `${field} memuat karakter yang tidak diizinkan`);
  }
  return trimmed || null;
}

module.exports = {
  AppError,
  newId,
  newToken,
  sha256,
  iso,
  parseIso,
  isIsoUtc,
  safeEqual,
  canonicalJson,
  cleanShortText
};
