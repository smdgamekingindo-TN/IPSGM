-- Two-digit chest serials are reusable across events but unique within an event/level.
CREATE TABLE event_chest_numbers (
    assignment_id INTEGER PRIMARY KEY REFERENCES event_assignments(id) ON DELETE CASCADE,
    college_id INTEGER NOT NULL REFERENCES colleges(id) ON DELETE RESTRICT,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
    competition_level_id INTEGER NOT NULL REFERENCES competition_levels(id) ON DELETE RESTRICT,
    chest_number TEXT NOT NULL CHECK (
        length(chest_number)=2 AND chest_number GLOB '[0-2][0-9]'
        AND CAST(chest_number AS INTEGER) BETWEEN 1 AND 29
    ),
    UNIQUE(college_id, event_id, competition_level_id, chest_number)
);
