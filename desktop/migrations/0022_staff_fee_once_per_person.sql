-- Participating faculty pay once per person per competition level,
-- regardless of how many staff events they enter.
UPDATE fee_rules
SET description='Participating faculty participation fee per person per level',
    billing_basis='PER_PERSON_PER_LEVEL'
WHERE charge_code='FACULTY_EVENT';
