-- Pengingat penundaan (DEC-22): status tetap DEFERRED, hanya pengingat halus yang ditampilkan.
ALTER TABLE sessions ADD COLUMN defer_reminder_ms INTEGER NOT NULL DEFAULT 300000;

-- reminders: tambah `kind` (LATE_START = belum mulai sejak due; DEFER = ditunda terlalu lama).
-- UNIQUE lama (assessment_id, reminder_no) tidak bisa diubah di SQLite, jadi tabel dibuat ulang.
CREATE TABLE reminders_new (
  reminder_id           TEXT PRIMARY KEY,
  assessment_id         TEXT NOT NULL REFERENCES assessments (assessment_id),
  kind                  TEXT NOT NULL DEFAULT 'LATE_START' CHECK (kind IN ('LATE_START', 'DEFER')),
  reminder_no           INTEGER NOT NULL CHECK (reminder_no >= 1),
  reminder_due_at_utc   TEXT NOT NULL,           -- LATE_START: due_at + n × interval; DEFER: deferred_at + defer_reminder_ms
  created_at_utc        TEXT NOT NULL,
  displayed_ack_at_utc  TEXT,
  UNIQUE (assessment_id, kind, reminder_no)
);
INSERT INTO reminders_new (reminder_id, assessment_id, kind, reminder_no, reminder_due_at_utc, created_at_utc, displayed_ack_at_utc)
  SELECT reminder_id, assessment_id, 'LATE_START', reminder_no, reminder_due_at_utc, created_at_utc, displayed_ack_at_utc FROM reminders;
DROP TABLE reminders;
ALTER TABLE reminders_new RENAME TO reminders;
