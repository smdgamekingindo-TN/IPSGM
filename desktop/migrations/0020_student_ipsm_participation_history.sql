-- Verified prior IPSGM participation history used by eligibility checks.
CREATE TABLE student_ipsm_participation_history (
    student_id INTEGER PRIMARY KEY REFERENCES students(id) ON DELETE RESTRICT,
    previous_participations INTEGER NOT NULL CHECK (previous_participations >= 0),
    verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
    notes TEXT,
    verified_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
