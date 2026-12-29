-- Allow manually created students to have event choices without an Excel import batch.
-- Existing imported preferences retain their original batch references.
CREATE TABLE participant_event_preferences_new (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
    import_batch_id TEXT REFERENCES import_batches(id) ON DELETE RESTRICT,
    source_event_name TEXT NOT NULL CHECK (length(trim(source_event_name)) > 0),
    event_id INTEGER REFERENCES events(id) ON DELETE RESTRICT,
    match_status TEXT NOT NULL DEFAULT 'UNMATCHED'
        CHECK (match_status IN ('UNMATCHED', 'MATCHED', 'ASSIGNED')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (student_id, import_batch_id, source_event_name)
);
INSERT INTO participant_event_preferences_new
    (id, student_id, import_batch_id, source_event_name, event_id, match_status, created_at)
SELECT id, student_id, import_batch_id, source_event_name, event_id, match_status, created_at
FROM participant_event_preferences;
DROP TABLE participant_event_preferences;
ALTER TABLE participant_event_preferences_new RENAME TO participant_event_preferences;
CREATE INDEX idx_event_preferences_student ON participant_event_preferences(student_id, match_status);
CREATE INDEX idx_event_preferences_event ON participant_event_preferences(event_id, match_status);
CREATE UNIQUE INDEX uq_manual_student_event_choice
    ON participant_event_preferences(student_id, source_event_name)
    WHERE import_batch_id IS NULL;
