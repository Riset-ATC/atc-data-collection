-- DEC-25: tautan tablet terikat ke "stasiun" (slot_code, mis. ATC-01 = Laptop 1), bukan ke satu orang.
-- Server mencari siapa yang menempati slot itu di sesi ACTIVE pada setiap request.
-- Token stasiun berlaku lintas sesi, hanya hash SHA-256 yang disimpan. last_seen_at_utc = heartbeat tablet.
CREATE TABLE station_tokens (
  token_hash        TEXT PRIMARY KEY,
  slot_code         TEXT NOT NULL,
  created_at_utc    TEXT NOT NULL,
  expires_at_utc    TEXT NOT NULL,
  revoked_at_utc    TEXT,
  last_seen_at_utc  TEXT
);
CREATE INDEX station_tokens_slot ON station_tokens (slot_code, created_at_utc);
