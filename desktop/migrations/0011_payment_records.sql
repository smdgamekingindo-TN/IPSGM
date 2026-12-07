-- Append-only receipt ledger. Payment records are not part of the official rules;
-- they record actual collections against the official fee schedule.
CREATE TABLE payment_records (
    id INTEGER PRIMARY KEY,
    receipt_number TEXT NOT NULL UNIQUE,
    college_id INTEGER NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    charge_code TEXT NOT NULL REFERENCES fee_rules(charge_code) ON DELETE RESTRICT,
    level_code TEXT CHECK (level_code IN ('REGIONAL', 'STATE') OR level_code IS NULL),
    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
    paid_on TEXT NOT NULL,
    payment_method TEXT NOT NULL CHECK (payment_method IN (
        'CASH', 'BANK_TRANSFER', 'UPI', 'CHEQUE', 'OTHER'
    )),
    reference_number TEXT,
    notes TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (charge_code = 'INSTITUTION_CONTRIBUTION' AND level_code IS NULL)
        OR
        (charge_code <> 'INSTITUTION_CONTRIBUTION' AND level_code IS NOT NULL)
    )
);
CREATE INDEX idx_payment_records_college_charge
    ON payment_records(college_id, charge_code, level_code, paid_on);
