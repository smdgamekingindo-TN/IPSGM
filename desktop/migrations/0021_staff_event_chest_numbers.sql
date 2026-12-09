-- Store staff chest numbers separately from student event chest numbers.
-- Numbering is unique per college, staff event and competition level.
UPDATE staff_events
SET chest_short_code = CASE
    WHEN event_code LIKE '%badminton-singles' THEN 'STAFF-BDS'
    WHEN event_code LIKE '%badminton-doubles' THEN 'STAFF-BDD'
    WHEN event_code LIKE '%table-tennis-singles' THEN 'STAFF-TTS'
    WHEN event_code LIKE '%table-tennis-doubles' THEN 'STAFF-TTD'
    WHEN event_code LIKE '%cricket' THEN 'STAFF-CRK'
    ELSE chest_short_code
END
WHERE event_code LIKE 'staff-%';

CREATE TABLE staff_event_chest_numbers (
    assignment_id INTEGER PRIMARY KEY
        REFERENCES staff_event_assignments(id) ON DELETE CASCADE,
    college_id INTEGER NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    staff_event_id INTEGER NOT NULL REFERENCES staff_events(id) ON DELETE RESTRICT,
    competition_level_id INTEGER NOT NULL REFERENCES competition_levels(id) ON DELETE RESTRICT,
    chest_number TEXT NOT NULL CHECK (
        instr(chest_number, '-') > 0
        AND substr(chest_number, -2) GLOB '[0-2][0-9]'
        AND CAST(substr(chest_number, -2) AS INTEGER) BETWEEN 1 AND 29
    ),
    UNIQUE(college_id, staff_event_id, competition_level_id, chest_number)
);
CREATE INDEX idx_staff_chest_lookup
    ON staff_event_chest_numbers(college_id, staff_event_id, competition_level_id);
