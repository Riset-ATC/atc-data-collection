-- DEC-26: tablet adalah entitas yang dikelola peneliti (tambah/hapus, jumlah bebas) dan menampung satu peserta (subject_id)
-- di antara sesi. Saat sesi dimulai, peserta sesi diambil dari isi tablet. Kode tablet: TABLET-1, TABLET-2, ...
-- Peserta sesi dan tautan tablet memakai tablet_code yang sama sebagai slot_code.

CREATE TABLE tablets (
  tablet_code      TEXT PRIMARY KEY,
  created_at_utc   TEXT NOT NULL,
  subject_id       TEXT REFERENCES subjects (subject_id),   -- NULL = tablet kosong
  assigned_at_utc  TEXT
);
-- Satu subjek hanya boleh berada di satu tablet.
CREATE UNIQUE INDEX tablets_one_tablet_per_subject ON tablets (subject_id) WHERE subject_id IS NOT NULL;

-- Jumlah sesi dalam shift. Bila sesi dengan shift_seq >= shift_sessions ditutup, tablet milik pesertanya dikosongkan otomatis.
ALTER TABLE sessions ADD COLUMN shift_sessions INTEGER CHECK (shift_sessions BETWEEN 1 AND 50);

-- Penamaan lama ATC-01/ATC-02 → TABLET-1/TABLET-2 (data lama tetap konsisten dengan data baru).
UPDATE session_participants SET slot_code = 'TABLET-1' WHERE slot_code = 'ATC-01';
UPDATE session_participants SET slot_code = 'TABLET-2' WHERE slot_code = 'ATC-02';
UPDATE station_tokens SET slot_code = 'TABLET-1' WHERE slot_code = 'ATC-01';
UPDATE station_tokens SET slot_code = 'TABLET-2' WHERE slot_code = 'ATC-02';

-- Tablet yang sudah punya tautan (database lama) otomatis terdaftar.
INSERT OR IGNORE INTO tablets (tablet_code, created_at_utc)
  SELECT slot_code, MIN(created_at_utc) FROM station_tokens GROUP BY slot_code;
