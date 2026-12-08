-- Track manual verification of staff records.
ALTER TABLE staff_members ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'PENDING'
    CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED'));
CREATE INDEX idx_staff_approval_status ON staff_members(approval_status, is_active);
