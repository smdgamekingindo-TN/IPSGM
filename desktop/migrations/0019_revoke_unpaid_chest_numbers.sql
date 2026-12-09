-- Existing chest identifiers must obey the same approval + full-payment gate.
-- Keep event assignments, but revoke chest numbers for students without a recorded
-- full individual participation payment. They can receive a number after payment.
DELETE FROM event_chest_numbers
WHERE assignment_id IN (
    SELECT a.id
    FROM event_assignments a
    JOIN students s ON s.id=a.student_id
    JOIN competition_levels cl ON cl.id=a.competition_level_id
    WHERE s.approval_status <> 'APPROVED'
       OR NOT EXISTS (
           SELECT 1 FROM payment_records p
           WHERE p.college_id=s.college_id
             AND p.charge_code='STUDENT_' || cl.code
             AND p.level_code=cl.code
             AND p.notes='PERSON_PAYMENT|STUDENT|' || s.id || '|' || cl.code
       )
);

UPDATE event_assignments
SET chest_number=NULL
WHERE id NOT IN (SELECT assignment_id FROM event_chest_numbers);
