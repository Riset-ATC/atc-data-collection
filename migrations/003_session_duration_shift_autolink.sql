-- DEC-23: durasi sesi + tutup otomatis, shift, dan tautan rekaman otomatis (opsi A).

-- Durasi sesi. planned_end_at_utc diisi saat sesi dimulai (started_at + duration_ms).
-- Sesi lama (sebelum migrasi ini) tidak punya planned_end_at_utc sehingga TIDAK ditutup otomatis.
ALTER TABLE sessions ADD COLUMN duration_ms INTEGER NOT NULL DEFAULT 3600000 CHECK (duration_ms > 0);
ALTER TABLE sessions ADD COLUMN planned_end_at_utc TEXT;
-- researcher = ditutup peneliti; duration_elapsed = ditutup scheduler karena durasi habis.
ALTER TABLE sessions ADD COLUMN end_reason TEXT CHECK (end_reason IN ('researcher', 'duration_elapsed'));

-- Shift: pengelompokan sesi untuk analisis (mis. SHIFT-1, sesi ke-1/2). Tanpa entitas shift terpisah.
ALTER TABLE sessions ADD COLUMN shift_code TEXT;
ALTER TABLE sessions ADD COLUMN shift_seq INTEGER CHECK (shift_seq BETWEEN 1 AND 50);

-- Cara run rekaman ditautkan: cli | api | dashboard | auto.
ALTER TABLE recording_links ADD COLUMN link_method TEXT;
