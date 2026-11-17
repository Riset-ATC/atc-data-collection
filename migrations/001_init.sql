-- 001_init.sql — skema awal pilot kuesioner KSS/SP-7.
-- Semua kolom *_utc berisi string ISO 8601 UTC (Date#toISOString). Tidak ada kolom nama/PII.

CREATE TABLE subjects (
  subject_id      TEXT PRIMARY KEY,               -- anonim, permanen lintas sesi (DEC-20)
  created_at_utc  TEXT NOT NULL,
  note            TEXT                            -- catatan non-PII opsional (mis. "kelompok A")
);

CREATE TABLE sessions (
  session_id            TEXT PRIMARY KEY,
  label                 TEXT NOT NULL,
  status                TEXT NOT NULL CHECK (status IN ('DRAFT', 'ACTIVE', 'CLOSED')),
  period_ms             INTEGER NOT NULL CHECK (period_ms > 0),
  reminder_interval_ms  INTEGER NOT NULL CHECK (reminder_interval_ms > 0),
  close_grace_ms        INTEGER NOT NULL CHECK (close_grace_ms >= 0),
  test_mode             INTEGER NOT NULL DEFAULT 0 CHECK (test_mode IN (0, 1)),
  created_at_utc        TEXT NOT NULL,
  started_at_utc        TEXT,
  ended_at_utc          TEXT
);

CREATE TABLE session_participants (
  session_participant_id     TEXT PRIMARY KEY,
  session_id                 TEXT NOT NULL REFERENCES sessions (session_id),
  subject_id                 TEXT NOT NULL REFERENCES subjects (subject_id),
  slot_code                  TEXT NOT NULL,       -- ATC-01 / ATC-02, unik dalam sesi
  added_at_utc               TEXT NOT NULL,
  baseline_submitted_at_utc  TEXT,
  schedule_anchor_at_utc     TEXT,                -- max(session_started_at, baseline_submitted_at)
  last_seen_at_utc           TEXT,                -- heartbeat dari polling status peserta
  UNIQUE (session_id, subject_id),
  UNIQUE (session_id, slot_code)
);

CREATE TABLE participant_tokens (
  token_hash              TEXT PRIMARY KEY,       -- SHA-256 dari token; token mentah tidak disimpan
  session_participant_id  TEXT NOT NULL REFERENCES session_participants (session_participant_id),
  created_at_utc          TEXT NOT NULL,
  expires_at_utc          TEXT NOT NULL,
  revoked_at_utc          TEXT
);

CREATE TABLE assessments (
  assessment_id                TEXT PRIMARY KEY,
  session_participant_id       TEXT NOT NULL REFERENCES session_participants (session_participant_id),
  kind                         TEXT NOT NULL CHECK (kind IN ('BASELINE', 'PERIODIC')),
  slot_index                   INTEGER NOT NULL CHECK (slot_index >= 0),
  scheduled_at_utc             TEXT NOT NULL,
  available_at_utc             TEXT,
  status                       TEXT NOT NULL CHECK (status IN ('DUE', 'DEFERRED', 'IN_PROGRESS', 'SUBMITTED', 'MISSED', 'INCOMPLETE')),
  status_reason                TEXT,
  started_at_utc               TEXT,
  submitted_at_utc             TEXT,
  closed_at_utc                TEXT,
  deferred_at_utc              TEXT,
  deferred_reason              TEXT,
  deferred_note                TEXT,
  defer_count                  INTEGER NOT NULL DEFAULT 0,
  resumed_at_utc               TEXT,
  reminder_count               INTEGER NOT NULL DEFAULT 0,
  last_reminder_no             INTEGER NOT NULL DEFAULT 0,
  kss_score                    INTEGER CHECK (kss_score BETWEEN 1 AND 9),
  sp7_score                    INTEGER CHECK (sp7_score BETWEEN 1 AND 7),
  submit_idempotency_key       TEXT,
  submitted_after_session_end  INTEGER NOT NULL DEFAULT 0 CHECK (submitted_after_session_end IN (0, 1)),
  client_started_at            TEXT,                -- jam perangkat, TIDAK tepercaya, metadata saja
  client_submitted_at          TEXT,
  UNIQUE (session_participant_id, kind, slot_index)
);

-- Maksimal satu assessment aktif per peserta (baseline atau periodik).
CREATE UNIQUE INDEX assessments_one_active_per_participant
  ON assessments (session_participant_id)
  WHERE status IN ('DUE', 'DEFERRED', 'IN_PROGRESS');

CREATE TABLE reminders (
  reminder_id           TEXT PRIMARY KEY,
  assessment_id         TEXT NOT NULL REFERENCES assessments (assessment_id),
  reminder_no           INTEGER NOT NULL CHECK (reminder_no >= 1),
  reminder_due_at_utc   TEXT NOT NULL,           -- due_at + n × interval
  created_at_utc        TEXT NOT NULL,           -- saat scheduler membuat reminder
  displayed_ack_at_utc  TEXT,                    -- saat server menerima laporan banner dirender
  UNIQUE (assessment_id, reminder_no)
);

CREATE TABLE recording_links (
  link_id                  TEXT PRIMARY KEY,
  session_id               TEXT NOT NULL REFERENCES sessions (session_id),
  test_id                  TEXT NOT NULL,
  run_id                   TEXT NOT NULL,
  recording_uuid           TEXT,                 -- sessionId run pilot (bukan session_id penelitian)
  recording_start_utc      TEXT,
  recording_end_utc        TEXT,
  recording_status         TEXT,
  clock_note               TEXT NOT NULL,
  linked_at_utc            TEXT NOT NULL,
  UNIQUE (test_id, run_id)
);

CREATE TABLE pvt_results (
  pvt_result_id           TEXT PRIMARY KEY,
  pvt_run_id              TEXT NOT NULL UNIQUE,  -- dari sistem PVT; kunci idempotency
  source_system           TEXT NOT NULL,
  session_id              TEXT NOT NULL REFERENCES sessions (session_id),
  subject_id              TEXT NOT NULL REFERENCES subjects (subject_id),
  session_participant_id  TEXT NOT NULL REFERENCES session_participants (session_participant_id),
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
  payload_json            TEXT NOT NULL,         -- salinan utuh, tidak dihitung ulang
  received_at_utc         TEXT NOT NULL,
  received_via            TEXT NOT NULL,
  source_file             TEXT
);

-- Maksimal satu hasil COMPLETED per peserta-sesi per fase.
CREATE UNIQUE INDEX pvt_results_one_completed_per_phase
  ON pvt_results (session_participant_id, phase)
  WHERE status = 'COMPLETED';

CREATE TABLE pvt_trials (
  pvt_result_id      TEXT NOT NULL REFERENCES pvt_results (pvt_result_id),
  trial_index        INTEGER NOT NULL,
  stimulus_onset_ms  REAL,
  response_ms        REAL,
  rt_ms              REAL,
  outcome            TEXT NOT NULL,
  PRIMARY KEY (pvt_result_id, trial_index)
);

CREATE TABLE integration_rejections (
  rejection_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  received_at_utc  TEXT NOT NULL,
  received_via     TEXT NOT NULL,
  source_file      TEXT,
  pvt_run_id       TEXT,
  session_id       TEXT,
  subject_id       TEXT,
  reason_code      TEXT NOT NULL,
  detail           TEXT
);

CREATE TABLE audit_events (
  event_id                INTEGER PRIMARY KEY AUTOINCREMENT,
  at_utc                  TEXT NOT NULL,
  actor                   TEXT NOT NULL CHECK (actor IN ('researcher', 'participant', 'scheduler', 'import', 'system')),
  session_id              TEXT,
  session_participant_id  TEXT,
  entity_id               TEXT,
  type                    TEXT NOT NULL,
  detail_json             TEXT NOT NULL
);

CREATE INDEX audit_events_session ON audit_events (session_id, event_id);
CREATE INDEX assessments_participant ON assessments (session_participant_id, kind, slot_index);
