-- Correct the default staff event roster sizes so Singles are individual,
-- Doubles are two-person teams, and Cricket is a team event.
UPDATE staff_event_participation_limits
SET max_on_field = 1, max_substitutes = 0
WHERE staff_event_id IN (
    SELECT id FROM staff_events WHERE lower(event_name) LIKE '%singles%'
);

UPDATE staff_event_participation_limits
SET max_on_field = 2, max_substitutes = 0
WHERE staff_event_id IN (
    SELECT id FROM staff_events WHERE lower(event_name) LIKE '%doubles%'
);

UPDATE staff_event_participation_limits
SET max_on_field = 11, max_substitutes = 4
WHERE staff_event_id IN (
    SELECT id FROM staff_events WHERE lower(event_name) = 'cricket'
);
