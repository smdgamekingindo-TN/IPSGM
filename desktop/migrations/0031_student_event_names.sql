-- Keep event IDs, limits, results and historical workbook labels intact.
UPDATE events SET event_name='Badminton(Single)' WHERE event_code='game-b-badminton-singles';
UPDATE events SET event_name='Badminton(Double)' WHERE event_code='game-b-badminton-doubles';
UPDATE events SET event_name='Table Tennis(Single)' WHERE event_code='game-b-table-tennis-singles';
UPDATE events SET event_name='Table Tennis(Double)' WHERE event_code='game-b-table-tennis-doubles';
UPDATE events SET event_name='100mx4 Relay' WHERE event_code='ath-b-100x4';
UPDATE events SET event_name='400mx4 Relay' WHERE event_code='ath-b-400x4';
