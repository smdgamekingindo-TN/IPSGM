ALTER TABLE payment_records ADD COLUMN is_voided INTEGER NOT NULL DEFAULT 0 CHECK (is_voided IN (0,1));
ALTER TABLE payment_records ADD COLUMN voided_at TEXT;
ALTER TABLE payment_records ADD COLUMN void_reason TEXT;
CREATE INDEX IF NOT EXISTS idx_payment_receipt_number ON payment_records(receipt_number);
CREATE INDEX IF NOT EXISTS idx_payment_active_person_marker ON payment_records(college_id, notes, level_code, is_voided);
