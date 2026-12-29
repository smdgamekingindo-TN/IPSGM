"""One snapshot for displaying and validating student chest allocations."""
import sqlite3


def athletics_roster(connection: sqlite3.Connection, level: str | None = None) -> list[sqlite3.Row]:
    # Union event sources before grouping. Joining them directly multiplies
    # assignments by preferences and can hide preferences behind assignments.
    return connection.execute(
        """WITH entries AS (
               SELECT student_id, event_id FROM event_assignments WHERE is_active=1
                 AND (:level IS NULL OR competition_level_id=(SELECT id FROM competition_levels WHERE code=:level))
               UNION
               SELECT student_id, event_id FROM participant_event_preferences
               WHERE match_status IN ('MATCHED', 'ASSIGNED')
           ), sports AS (
               SELECT student_id, group_concat(event_name, ', ') AS events
               FROM (
                   SELECT DISTINCT a.student_id, e.event_name
                   FROM entries a JOIN events e ON e.id=a.event_id
                   WHERE e.is_active=1 AND lower(e.sport_type)='athletics'
                   ORDER BY a.student_id, e.event_name COLLATE NOCASE
               ) GROUP BY student_id
           ), paid AS (
               SELECT p.college_id, p.notes, p.level_code
               FROM payment_records p JOIN fee_rules f ON f.charge_code=p.charge_code
               WHERE p.is_voided=0 AND p.level_code IN ('REGIONAL','STATE')
                 AND (:level IS NULL OR p.level_code=:level)
                 AND p.charge_code='STUDENT_' || p.level_code
               GROUP BY p.college_id, p.notes, p.level_code, f.amount_paise
               HAVING sum(p.amount_paise) >= f.amount_paise
           )
           SELECT s.id, s.college_id, s.pin_number, s.participant_name,
                  s.approval_status, s.chest_number, sports.events,
                  c.college_code, c.name AS college_name,
                  (regional.notes IS NOT NULL OR state_fee.notes IS NOT NULL) AS fully_paid
           FROM sports JOIN students s ON s.id=sports.student_id
           JOIN colleges c ON c.id=s.college_id
           LEFT JOIN paid regional ON regional.college_id=s.college_id
             AND regional.level_code='REGIONAL'
             AND regional.notes='PERSON_PAYMENT|STUDENT|' || s.id || '|REGIONAL'
           LEFT JOIN paid state_fee ON state_fee.college_id=s.college_id
             AND state_fee.level_code='STATE'
             AND state_fee.notes='PERSON_PAYMENT|STUDENT|' || s.id || '|STATE'
           WHERE s.is_active=1 AND c.is_active=1
           ORDER BY c.college_code, s.participant_name COLLATE NOCASE, s.id""",
        {"level": level.upper() if level else None},
    ).fetchall()
