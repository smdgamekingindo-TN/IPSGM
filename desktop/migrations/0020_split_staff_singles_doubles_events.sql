-- Keep legacy combined staff events inactive so existing assignments remain intact.
-- New imports can now target Singles and Doubles as separate competitions.
UPDATE staff_events
SET is_active=0
WHERE event_code IN (
    'staff-men-table-tennis',
    'staff-men-badminton',
    'staff-women-table-tennis',
    'staff-women-badminton'
);

INSERT INTO staff_events (event_code,event_name,gender_category,chest_short_code) VALUES
('staff-men-table-tennis-singles','Table Tennis Singles','Male','staff-tt-singles'),
('staff-men-table-tennis-doubles','Table Tennis Doubles','Male','staff-tt-doubles'),
('staff-men-badminton-singles','Badminton Singles','Male','staff-badminton-singles'),
('staff-men-badminton-doubles','Badminton Doubles','Male','staff-badminton-doubles'),
('staff-women-table-tennis-singles','Table Tennis Singles','Female','staff-tt-singles'),
('staff-women-table-tennis-doubles','Table Tennis Doubles','Female','staff-tt-doubles'),
('staff-women-badminton-singles','Badminton Singles','Female','staff-badminton-singles'),
('staff-women-badminton-doubles','Badminton Doubles','Female','staff-badminton-doubles');

-- Preserve the existing per-college staff-event capacity for each new event.
INSERT INTO staff_event_participation_limits
    (staff_event_id,max_on_field,max_substitutes,source_page)
SELECT id, 3, 0, 8
FROM staff_events
WHERE event_code IN (
    'staff-men-table-tennis-singles','staff-men-table-tennis-doubles',
    'staff-men-badminton-singles','staff-men-badminton-doubles',
    'staff-women-table-tennis-singles','staff-women-table-tennis-doubles',
    'staff-women-badminton-singles','staff-women-badminton-doubles'
);
