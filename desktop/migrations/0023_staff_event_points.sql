-- Store numeric staff scores independently from student result entries.
CREATE TABLE staff_event_result_entries (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL UNIQUE
        REFERENCES staff_event_assignments(id) ON DELETE CASCADE,
    points INTEGER NOT NULL CHECK (points >= 0),
    result_note TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
