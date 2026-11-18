-- DEC-27: shift sebagai entitas (dua sesi per shift) dan PVT di server yang sama (SUPERSEDES DEC-21 sebagian).

CREATE TABLE shifts (
  shift_id               TEXT PRIMARY KEY,
  label                  TEXT NOT NULL,                   -- tanpa nama orang
  scheduled_start_at_utc TEXT,                            -- jadwal saja; shift mulai saat peneliti menekan Mulai shift
  session_duration_ms    INTEGER NOT NULL CHECK (session_duration_ms > 0),
  status                 TEXT NOT NULL CHECK (status IN ('PLANNED', 'ACTIVE', 'CLOSED')),
  test_mode              INTEGER NOT NULL DEFAULT 0 CHECK (test_mode IN (0, 1)),
  created_at_utc         TEXT NOT NULL,
  started_at_utc         TEXT,
  ended_at_utc           TEXT,
  end_reason             TEXT CHECK (end_reason IN ('completed', 'researcher'))
);

ALTER TABLE sessions ADD COLUMN shift_id TEXT REFERENCES shifts (shift_id);
CREATE INDEX sessions_shift ON sessions (shift_id, shift_seq);

-- pvt_results dibuat ulang: session_id/session_participant_id kini boleh kosong karena PVT PRE dilakukan sebelum sesi ada.
-- Hasil dari halaman PVT terikat ke shift_id + subject_id; hasil impor file lama tetap terikat ke sesi.
-- Urutan: cadangkan trial (tanpa FK) → hapus anak lalu induk → ganti nama tabel baru → buat ulang pvt_trials.
CREATE TABLE pvt_results_new (
  pvt_result_id           TEXT PRIMARY KEY,
  pvt_run_id              TEXT NOT NULL UNIQUE,
  source_system           TEXT NOT NULL,
  shift_id                TEXT REFERENCES shifts (shift_id),
  session_id              TEXT REFERENCES sessions (session_id),
  subject_id              TEXT NOT NULL REFERENCES subjects (subject_id),
  session_participant_id  TEXT REFERENCES session_participants (session_participant_id),
  phase                   TEXT NOT NULL CHECK (phase IN ('PRE', 'POST')),
  status                  TEXT NOT NULL CHECK (status IN ('COMPLETED', 'INTERRUPTED', 'ABORTED', 'FAILED')),
  test_started_at_utc     TEXT NOT NULL,
  test_ended_at_utc       TEXT,
  duration_s              REAL,
  protocol_name           TEXT NOT NULL,
  protocol_version        TEXT NOT NULL,
  validation_status       TEXT NOT NULL,
  n_trials                INTEGER,
  median_rt_ms            REAL,
  mean_rt_ms              REAL,
  lapses                  INTEGER,
  false_starts            INTEGER,
  flags_json              TEXT NOT NULL,
  payload_sha256          TEXT NOT NULL,
  payload_json            TEXT NOT NULL,
  received_at_utc         TEXT NOT NULL,
  received_via            TEXT NOT NULL,
  source_file             TEXT,
  CHECK (shift_id IS NOT NULL OR session_participant_id IS NOT NULL)
);
INSERT INTO pvt_results_new (pvt_result_id, pvt_run_id, source_system, shift_id, session_id, subject_id, session_participant_id,
    phase, status, test_started_at_utc, test_ended_at_utc, duration_s, protocol_name, protocol_version, validation_status,
    n_trials, median_rt_ms, mean_rt_ms, lapses, false_starts, flags_json, payload_sha256, payload_json, received_at_utc,
    received_via, source_file)
  SELECT pvt_result_id, pvt_run_id, source_system, NULL, session_id, subject_id, session_participant_id,
    phase, status, test_started_at_utc, test_ended_at_utc, duration_s, protocol_name, protocol_version, validation_status,
    n_trials, median_rt_ms, mean_rt_ms, lapses, false_starts, flags_json, payload_sha256, payload_json, received_at_utc,
    received_via, source_file FROM pvt_results;

CREATE TABLE pvt_trials_backup AS SELECT pvt_result_id, trial_index, stimulus_onset_ms, response_ms, rt_ms, outcome FROM pvt_trials;

DROP TABLE pvt_trials;
DROP TABLE pvt_results;
ALTER TABLE pvt_results_new RENAME TO pvt_results;

CREATE TABLE pvt_trials (
  pvt_result_id      TEXT NOT NULL REFERENCES pvt_results (pvt_result_id),
  trial_index        INTEGER NOT NULL,
  stimulus_onset_ms  REAL,
  response_ms        REAL,
  rt_ms              REAL,
  outcome            TEXT NOT NULL,
  PRIMARY KEY (pvt_result_id, trial_index)
);
INSERT INTO pvt_trials SELECT pvt_result_id, trial_index, stimulus_onset_ms, response_ms, rt_ms, outcome FROM pvt_trials_backup;
DROP TABLE pvt_trials_backup;

-- Maksimal satu COMPLETED per peserta-sesi per fase (impor file lama) dan per subjek-shift per fase (halaman PVT).
CREATE UNIQUE INDEX pvt_results_one_completed_per_phase
  ON pvt_results (session_participant_id, phase) WHERE status = 'COMPLETED' AND session_participant_id IS NOT NULL;
CREATE UNIQUE INDEX pvt_results_one_completed_per_shift_phase
  ON pvt_results (shift_id, subject_id, phase) WHERE status = 'COMPLETED' AND shift_id IS NOT NULL;
CREATE INDEX pvt_results_subject ON pvt_results (subject_id, shift_id);

-- Tautan perangkat PVT (laptop/tablet tempat tes PVT dikerjakan). Hanya hash yang disimpan.
CREATE TABLE device_tokens (
  token_hash        TEXT PRIMARY KEY,
  kind              TEXT NOT NULL CHECK (kind IN ('PVT')),
  created_at_utc    TEXT NOT NULL,
  expires_at_utc    TEXT NOT NULL,
  revoked_at_utc    TEXT,
  last_seen_at_utc  TEXT
);
