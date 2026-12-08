-- Store operator-entered numeric scores directly for each participant/event.
ALTER TABLE event_result_entries ADD COLUMN points INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0);
UPDATE event_result_entries
SET points = CASE
    WHEN (SELECT e.sport_type FROM events e JOIN event_assignments a ON a.event_id=e.id WHERE a.id=event_result_entries.assignment_id) = 'games'
        THEN CASE place WHEN 1 THEN 10 WHEN 2 THEN 5 WHEN 3 THEN 3 ELSE 0 END
    ELSE CASE place WHEN 1 THEN 5 WHEN 2 THEN 3 WHEN 3 THEN 2 WHEN 4 THEN 1 ELSE 0 END
END;
