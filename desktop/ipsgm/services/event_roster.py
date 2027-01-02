"""Student event selections shared by the roster and its Excel export."""


def student_roster(connection, level, sport_type, event_id=None, college_id=None):
    """Filter people by the selected event, retaining their other entries."""
    return connection.execute(
        """
        WITH entries(student_id, event_id) AS (
            SELECT a.student_id, a.event_id
            FROM event_assignments a
            JOIN competition_levels l ON l.id = a.competition_level_id
            WHERE a.is_active = 1 AND l.code = :level
            UNION
            SELECT student_id, event_id FROM participant_event_preferences
            WHERE match_status IN ('MATCHED', 'ASSIGNED') AND event_id IS NOT NULL
        )
        SELECT s.id AS student_id, s.chest_number, s.pin_number, s.participant_name,
               s.approval_status, c.college_code, c.name AS college_name,
               e.event_name, e.id AS event_id
        FROM entries a
        JOIN students s ON s.id = a.student_id
        JOIN colleges c ON c.id = s.college_id
        JOIN events e ON e.id = a.event_id
        WHERE s.is_active = 1 AND e.is_active = 1
          AND (:college IS NULL OR s.college_id = :college)
          AND ((:event IS NULL AND lower(e.sport_type) = :category)
               OR (:event IS NOT NULL AND s.id IN (
                   SELECT student_id FROM entries WHERE event_id = :event
               )))
        ORDER BY c.college_code, s.participant_name COLLATE NOCASE, s.id
        """,
        dict(level=level, category=sport_type, event=event_id, college=college_id),
    ).fetchall()
