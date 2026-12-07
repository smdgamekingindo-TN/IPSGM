-- Correct the Ball Badminton pattern collision in migration 0005.
-- The generic badminton LIKE matched Ball Badminton first and stored 3/0.
UPDATE event_participation_limits
SET max_on_field=5, max_substitutes=5, source_page=8
WHERE event_id=(SELECT id FROM events WHERE event_code='game-b-ball-badminton');

-- Add the missing girls' Kho-Kho event from the official event catalogue.
INSERT INTO events (event_code,event_name,sport_type,event_type,gender_category,chest_short_code)
SELECT 'game-g-kho-kho','Kho-Kho','games',NULL,'Female','kho-kho'
WHERE NOT EXISTS (
    SELECT 1 FROM events WHERE event_code='game-g-kho-kho'
);

INSERT INTO event_participation_limits (event_id,max_on_field,max_substitutes,source_page)
SELECT id,9,3,8
FROM events
WHERE event_code='game-g-kho-kho'
  AND NOT EXISTS (
      SELECT 1 FROM event_participation_limits l WHERE l.event_id=events.id
  );
