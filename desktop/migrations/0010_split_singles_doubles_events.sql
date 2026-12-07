-- Split combined racket-sport catalogue entries into their official competition events.
-- Keep the old rows inactive so existing assignments, preferences and results remain referentially intact.
UPDATE events
SET is_active=0, updated_at=CURRENT_TIMESTAMP
WHERE event_code IN (
    'game-b-table-tennis', 'game-g-table-tennis',
    'game-b-badminton', 'game-g-badminton'
);

INSERT INTO events (event_code,event_name,sport_type,event_type,gender_category,chest_short_code) VALUES
('game-b-table-tennis-singles','Table Tennis Singles','games',NULL,'Male','tt-singles'),
('game-b-table-tennis-doubles','Table Tennis Doubles','games',NULL,'Male','tt-doubles'),
('game-g-table-tennis-singles','Table Tennis Singles','games',NULL,'Female','tt-singles'),
('game-g-table-tennis-doubles','Table Tennis Doubles','games',NULL,'Female','tt-doubles'),
('game-b-badminton-singles','Badminton Singles','games',NULL,'Male','badminton-singles'),
('game-b-badminton-doubles','Badminton Doubles','games',NULL,'Male','badminton-doubles'),
('game-g-badminton-singles','Badminton Singles','games',NULL,'Female','badminton-singles'),
('game-g-badminton-doubles','Badminton Doubles','games',NULL,'Female','badminton-doubles');

-- The official team-composition table (PDF page 14) specifies one singles player
-- and two doubles players; together these match the three-person event-wise
-- allocation in the official limits table (PDF page 8).
INSERT INTO event_participation_limits (event_id,max_on_field,max_substitutes,source_page)
SELECT id, 1, 0, 14 FROM events
WHERE event_code LIKE '%-singles'
  AND event_code LIKE 'game-%-table-tennis-%'
     OR event_code LIKE 'game-%-badminton-singles';

INSERT INTO event_participation_limits (event_id,max_on_field,max_substitutes,source_page)
SELECT id, 2, 0, 14 FROM events
WHERE event_code LIKE 'game-%-table-tennis-doubles'
   OR event_code LIKE 'game-%-badminton-doubles';
