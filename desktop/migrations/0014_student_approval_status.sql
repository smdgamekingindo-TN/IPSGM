-- Track manual verification of each student record.
ALTER TABLE students ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'PENDING'
    CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED'));
CREATE INDEX idx_students_approval_status ON students(approval_status, is_active);
