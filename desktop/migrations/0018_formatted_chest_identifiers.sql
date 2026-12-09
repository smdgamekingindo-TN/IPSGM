-- Store and display the complete chest identifier: COLLEGECODE-EVENTSHORTNAME-01.
ALTER TABLE event_chest_numbers RENAME TO event_chest_numbers_legacy;

CREATE TABLE event_chest_numbers (
    assignment_id INTEGER PRIMARY KEY REFERENCES event_assignments(id) ON DELETE CASCADE,
    college_id INTEGER NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
    competition_level_id INTEGER NOT NULL REFERENCES competition_levels(id) ON DELETE RESTRICT,
    chest_number TEXT NOT NULL CHECK (
        instr(chest_number, '-') > 0
        AND substr(chest_number, -2) GLOB '[0-2][0-9]'
        AND CAST(substr(chest_number, -2) AS INTEGER) BETWEEN 1 AND 29
    ),
    UNIQUE(college_id, event_id, competition_level_id, chest_number)
);

INSERT INTO event_chest_numbers
    (assignment_id, college_id, event_id, competition_level_id, chest_number)
SELECT old.assignment_id, old.college_id, old.event_id, old.competition_level_id,
       upper(replace(c.college_code, '-', '')) || '-' ||
       upper(replace(COALESCE(NULLIF(e.chest_short_code, ''), e.event_code), '-', '')) || '-' ||
       printf('%02d', CAST(old.chest_number AS INTEGER))
FROM event_chest_numbers_legacy old
JOIN colleges c ON c.id=old.college_id
JOIN events e ON e.id=old.event_id;

DROP TABLE event_chest_numbers_legacy;
