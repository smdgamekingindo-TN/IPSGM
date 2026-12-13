-- Distinguish event format from per-college participation capacity.
ALTER TABLE staff_event_participation_limits
    ADD COLUMN event_format TEXT NOT NULL DEFAULT 'INDIVIDUAL'
    CHECK (event_format IN ('INDIVIDUAL', 'TEAM'));

-- Singles remain individual events and retain the college quota of three.
UPDATE staff_event_participation_limits
SET event_format = 'INDIVIDUAL', max_on_field = 3, max_substitutes = 0
WHERE staff_event_id IN (
    SELECT id FROM staff_events WHERE lower(event_name) LIKE '%singles%'
);

-- Doubles are two-person teams.
UPDATE staff_event_participation_limits
SET event_format = 'TEAM', max_on_field = 2, max_substitutes = 0
WHERE staff_event_id IN (
    SELECT id FROM staff_events WHERE lower(event_name) LIKE '%doubles%'
);

-- Cricket is a team event with eleven players and four substitutes.
UPDATE staff_event_participation_limits
SET event_format = 'TEAM', max_on_field = 11, max_substitutes = 4
WHERE staff_event_id IN (
    SELECT id FROM staff_events WHERE lower(event_name) = 'cricket'
);
