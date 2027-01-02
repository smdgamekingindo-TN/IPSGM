from __future__ import annotations

import sqlite3
from decimal import Decimal, InvalidOperation


class EventPointsService:
    """Records one result per participant/event and aggregates college standings."""

    SPORTS_POINTS = {1: 5, 2: 3, 3: 2, 4: 1}
    GAMES_POINTS = {1: 10, 2: 5, 3: 3}

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    @classmethod
    def points_for(cls, sport_type: str, place: int, tied: bool = False) -> int:
        sport = str(sport_type or "").strip().casefold()
        position = int(place)
        if position not in {1, 2, 3, 4}:
            raise ValueError("Place must be 1st, 2nd, 3rd or 4th.")
        if sport == "athletics":
            if tied:
                return 1
            return cls.SPORTS_POINTS[position] if position != 4 else 0
        if sport == "games":
            if tied:
                return 0
            return cls.GAMES_POINTS.get(position, 0)
        raise ValueError("Unknown event category.")

    def _require_student_payment(self, assignment_id: int) -> None:
        paid = self.connection.execute(
            """SELECT EXISTS (
                   SELECT 1
                   FROM event_assignments a
                   JOIN students s ON s.id=a.student_id
                   JOIN competition_levels cl ON cl.id=a.competition_level_id
                   JOIN fee_rules fr ON fr.charge_code=('STUDENT_'||cl.code)
                   JOIN payment_records pr
                     ON pr.college_id=s.college_id
                    AND pr.charge_code=fr.charge_code
                    AND pr.level_code=cl.code
                    AND pr.notes=('PERSON_PAYMENT|STUDENT|'||s.id||'|'||cl.code)
                    AND pr.is_voided=0
                   WHERE a.id=?
                   GROUP BY s.id, s.college_id, cl.code, fr.amount_paise
                   HAVING SUM(pr.amount_paise)>=fr.amount_paise
               )""",
            (int(assignment_id),),
        ).fetchone()[0]
        if not paid:
            raise ValueError("Student payment must be fully paid before points can be assigned.")

    def record_result(self, *, assignment_id: int, place: int,
                      tied: bool = False, result_note: str | None = None) -> int:
        """Compatibility path for old placement-based records and qualification history."""
        if int(place) not in {1, 2, 3, 4}:
            raise ValueError("Place must be 1st, 2nd, 3rd or 4th.")
        row = self.connection.execute(
            """SELECT e.sport_type FROM event_assignments a
               JOIN events e ON e.id=a.event_id
               JOIN students s ON s.id=a.student_id
               WHERE a.id=? AND a.is_active=1 AND s.is_active=1""",
            (int(assignment_id),),
        ).fetchone()
        if row is None:
            raise ValueError("Select an active participant assignment.")
        self._require_student_payment(int(assignment_id))
        if int(place) == 4 and row["sport_type"] == "games":
            raise ValueError("The official games points table does not award fourth-place points.")
        if int(place) == 4 and row["sport_type"] == "athletics" and not tied:
            raise ValueError("Fourth place in sports is scored only in case of a tie.")
        points = self.points_for(row["sport_type"], int(place), tied)
        existing = self.connection.execute(
            "SELECT id FROM event_result_entries WHERE assignment_id=?",
            (int(assignment_id),),
        ).fetchone()
        if existing:
            self.connection.execute(
                """UPDATE event_result_entries
                   SET place=?, tied=?, points=?, placement_confirmed=1,
                       result_note=?, recorded_at=CURRENT_TIMESTAMP
                   WHERE assignment_id=?""",
                (int(place), int(bool(tied)), points, result_note, int(assignment_id)),
            )
            return int(existing["id"])
        cursor = self.connection.execute(
            """INSERT INTO event_result_entries
               (assignment_id, place, tied, points, placement_confirmed, result_note)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (int(assignment_id), int(place), int(bool(tied)), points, result_note),
        )
        return int(cursor.lastrowid)

    def record_results(self, *, assignment_ids: list[int], place: int,
                       tied: bool = False, result_note: str | None = None) -> list[int]:
        if not assignment_ids or len(assignment_ids) != len(set(assignment_ids)):
            raise ValueError("Select unique participant assignments.")
        self.connection.execute("SAVEPOINT legacy_result_batch")
        try:
            ids = [self.record_result(
                assignment_id=value, place=place, tied=tied, result_note=result_note
            ) for value in assignment_ids]
            self.connection.execute("RELEASE SAVEPOINT legacy_result_batch")
            return ids
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT legacy_result_batch")
            self.connection.execute("RELEASE SAVEPOINT legacy_result_batch")
            raise

    def sync_approved_event_preferences(self, *, competition_level: str) -> int:
        """Materialize approved students' matched imported choices as scoreable assignments.

        Imports intentionally preserve choices in participant_event_preferences.
        Points Entry and standings operate on event_assignments, so this bridges
        the two records for the selected competition level without duplicating
        existing active assignments.
        """
        level = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?",
            (str(competition_level).strip().upper(),),
        ).fetchone()
        if level is None:
            raise ValueError("Selected competition level is not configured.")
        cursor = self.connection.execute(
            """INSERT INTO event_assignments
                   (student_id, event_id, competition_level_id)
               SELECT DISTINCT p.student_id, p.event_id, ?
               FROM participant_event_preferences p
               JOIN students s ON s.id=p.student_id
               JOIN events e ON e.id=p.event_id
               WHERE p.match_status IN ('MATCHED', 'ASSIGNED')
                 AND p.event_id IS NOT NULL
                 AND s.is_active=1 AND s.approval_status='APPROVED'
                 AND e.is_active=1
                 AND NOT EXISTS (
                     SELECT 1 FROM event_assignments a
                     WHERE a.student_id=p.student_id AND a.event_id=p.event_id
                       AND a.competition_level_id=? AND a.is_active=1
                 )""",
            (int(level["id"]), int(level["id"])),
        )
        return max(0, int(cursor.rowcount))

    def record_placements(self, *, assignment_ids: list[int], place: int,
                          tied: bool = False, result_note: str | None = None) -> list[int]:
        """Apply one official finishing position to one individual or a whole team."""
        if not assignment_ids or len(assignment_ids) != len(set(assignment_ids)):
            raise ValueError("Select one participant or all members of the winning team.")
        self.connection.execute("SAVEPOINT placement_batch")
        try:
            ids = [self.record_result(
                assignment_id=int(value), place=int(place),
                tied=bool(tied), result_note=result_note,
            ) for value in assignment_ids]
            self.connection.execute("RELEASE SAVEPOINT placement_batch")
            return ids
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT placement_batch")
            self.connection.execute("RELEASE SAVEPOINT placement_batch")
            raise

    def record_staff_placement(self, *, assignment_ids: list[int], place: int,
                               tied: bool = False, result_note: str | None = None) -> list[int]:
        """Record staff-game positions; tied games receive zero points."""
        if not assignment_ids or len(assignment_ids) != len(set(assignment_ids)):
            raise ValueError("Select one staff member or all members of the winning staff team.")
        position = int(place)
        if position not in {1, 2, 3}:
            raise ValueError("Staff games support first, second and third positions only.")
        self.connection.execute("SAVEPOINT staff_placement_batch")
        try:
            ids = []
            for assignment_id in assignment_ids:
                row = self.connection.execute(
                    """SELECT a.id FROM staff_event_assignments a
                       JOIN staff_members s ON s.id=a.staff_id
                       JOIN staff_events e ON e.id=a.staff_event_id
                       WHERE a.id=? AND s.is_active=1 AND e.is_active=1""",
                    (int(assignment_id),),
                ).fetchone()
                if row is None:
                    raise ValueError("Select active staff event assignments.")
                points = 0 if tied else self.GAMES_POINTS[position]
                old = self.connection.execute(
                    "SELECT id FROM staff_event_result_entries WHERE assignment_id=?",
                    (int(assignment_id),),
                ).fetchone()
                if old:
                    self.connection.execute(
                        """UPDATE staff_event_result_entries
                           SET place=?, tied=?, points=?, result_note=?,
                               recorded_at=CURRENT_TIMESTAMP WHERE assignment_id=?""",
                        (position, int(bool(tied)), points, result_note, int(assignment_id)),
                    )
                    ids.append(int(old["id"]))
                else:
                    cur = self.connection.execute(
                        """INSERT INTO staff_event_result_entries
                           (assignment_id, place, tied, points, result_note)
                           VALUES (?, ?, ?, ?, ?)""",
                        (int(assignment_id), position, int(bool(tied)), points, result_note),
                    )
                    ids.append(int(cur.lastrowid))
            self.connection.execute("RELEASE SAVEPOINT staff_placement_batch")
            return ids
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT staff_placement_batch")
            self.connection.execute("RELEASE SAVEPOINT staff_placement_batch")
            raise

    def record_score(self, *, assignment_id: int, points: int) -> int:
        """Save the operator-entered numeric score for one participant/event."""
        if isinstance(points, bool):
            raise ValueError("Points must be a whole number.")
        try:
            numeric_score = Decimal(str(points).strip())
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("Points must be a whole number.") from exc
        if not numeric_score.is_finite() or numeric_score != numeric_score.to_integral_value():
            raise ValueError("Points must be a whole number.")
        score = int(numeric_score)
        if score < 0:
            raise ValueError("Points cannot be negative.")
        row = self.connection.execute(
            """SELECT a.id, a.is_active, s.is_active AS student_active
               FROM event_assignments a
               JOIN students s ON s.id=a.student_id
               WHERE a.id=?""",
            (int(assignment_id),),
        ).fetchone()
        if row is None or not row["is_active"] or not row["student_active"]:
            raise ValueError("Select an active participant assignment.")
        self._require_student_payment(int(assignment_id))
        existing = self.connection.execute(
            "SELECT id FROM event_result_entries WHERE assignment_id=?",
            (int(assignment_id),),
        ).fetchone()
        if existing:
            self.connection.execute(
                """UPDATE event_result_entries
                   SET points=?, placement_confirmed=0, recorded_at=CURRENT_TIMESTAMP
                   WHERE assignment_id=?""",
                (score, int(assignment_id)),
            )
            return int(existing["id"])
        cursor = self.connection.execute(
            """INSERT INTO event_result_entries
               (assignment_id, place, tied, points, placement_confirmed)
               VALUES (?, 1, 0, ?, 0)""",
            (int(assignment_id), score),
        )
        return int(cursor.lastrowid)


    def record_staff_score(self, *, assignment_id: int, points: int) -> int:
        """Save numeric points for one active staff event assignment."""
        if isinstance(points, bool):
            raise ValueError("Points must be a whole number.")
        try:
            numeric = Decimal(str(points).strip())
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("Points must be a whole number.") from exc
        if not numeric.is_finite() or numeric != numeric.to_integral_value():
            raise ValueError("Points must be a whole number.")
        score = int(numeric)
        if score < 0:
            raise ValueError("Points cannot be negative.")
        row = self.connection.execute(
            """SELECT a.id FROM staff_event_assignments a
               JOIN staff_members s ON s.id=a.staff_id
               JOIN staff_events e ON e.id=a.staff_event_id
               WHERE a.id=? AND s.is_active=1 AND e.is_active=1""",
            (int(assignment_id),),
        ).fetchone()
        if row is None:
            raise ValueError("Select an active staff event assignment.")
        old = self.connection.execute(
            "SELECT id FROM staff_event_result_entries WHERE assignment_id=?",
            (int(assignment_id),),
        ).fetchone()
        if old:
            self.connection.execute(
                "UPDATE staff_event_result_entries SET points=?, recorded_at=CURRENT_TIMESTAMP WHERE assignment_id=?",
                (score, int(assignment_id)),
            )
            return int(old["id"])
        cur = self.connection.execute(
            "INSERT INTO staff_event_result_entries (assignment_id, points) VALUES (?, ?)",
            (int(assignment_id), score),
        )
        return int(cur.lastrowid)

    def list_staff_event_results(self, *, competition_level: str | None = None,
                                 event_id: int | None = None, college_id: int | None = None):
        clauses = ["s.is_active=1", "e.is_active=1"]
        params = []
        if competition_level:
            clauses.append("cl.code=?")
            params.append(str(competition_level).strip().upper())
        if event_id is not None:
            clauses.append("e.id=?")
            params.append(int(event_id))
        if college_id is not None:
            clauses.append("c.id=?")
            params.append(int(college_id))
        sql = """SELECT rr.id, rr.assignment_id, rr.place, rr.tied, rr.points,
                        s.staff_code AS pin_number, s.full_name AS participant_name,
                        c.id AS college_id, c.college_code, c.name AS college_name,
                        e.id AS event_id, e.event_name, cl.name AS competition_level
                 FROM staff_event_result_entries rr
                 JOIN staff_event_assignments a ON a.id=rr.assignment_id
                 JOIN staff_members s ON s.id=a.staff_id
                 JOIN colleges c ON c.id=s.college_id
                 JOIN staff_events e ON e.id=a.staff_event_id
                 JOIN competition_levels cl ON cl.id=a.competition_level_id
                 WHERE """ + " AND ".join(clauses)
        return [dict(row) for row in self.connection.execute(
            sql + " ORDER BY e.event_name, rr.points DESC, c.college_code, s.full_name COLLATE NOCASE",
            params,
        ).fetchall()]

    def record_scores(self, scores: dict[int, int]) -> list[int]:
        """Save scores for selected participants atomically."""
        if not scores:
            raise ValueError("Enter at least one participant score.")
        self.connection.execute("SAVEPOINT event_scores_batch")
        try:
            ids = [self.record_score(assignment_id=key, points=value)
                   for key, value in scores.items()]
            self.connection.execute("RELEASE SAVEPOINT event_scores_batch")
            return ids
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT event_scores_batch")
            self.connection.execute("RELEASE SAVEPOINT event_scores_batch")
            raise

    def list_event_results(self, *, competition_level: str | None = None,
                           event_id: int | None = None, college_id: int | None = None):
        clauses = ["a.is_active=1", "s.is_active=1"]
        params = []
        if competition_level:
            clauses.append("cl.code=?")
            params.append(str(competition_level).strip().upper())
        if event_id is not None:
            clauses.append("e.id=?")
            params.append(int(event_id))
        if college_id is not None:
            clauses.append("c.id=?")
            params.append(int(college_id))
        where = " WHERE " + " AND ".join(clauses)
        rows = self.connection.execute(
            """SELECT rr.id, rr.assignment_id, rr.points,
                      CASE WHEN rr.placement_confirmed=1 THEN rr.place END AS place,
                      CASE WHEN rr.placement_confirmed=1 THEN rr.tied END AS tied,
                      rr.result_note, rr.recorded_at, s.id AS student_id,
                      s.pin_number, s.participant_name, c.id AS college_id,
                      c.college_code, c.name AS college_name, e.id AS event_id,
                      e.event_name, e.sport_type, e.gender_category,
                      cl.name AS competition_level
               FROM event_result_entries rr
               JOIN event_assignments a ON a.id=rr.assignment_id
               JOIN students s ON s.id=a.student_id
               JOIN colleges c ON c.id=s.college_id
               JOIN events e ON e.id=a.event_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id"""
            + where + " ORDER BY e.event_name, rr.points DESC, c.college_code, s.participant_name",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def participant_points(self, *, competition_level: str | None = None,
                           college_id: int | None = None, event_id: int | None = None):
        return self.list_event_results(
            competition_level=competition_level, college_id=college_id, event_id=event_id
        )

    def college_standings(self, *, competition_level: str | None = None,
                          sport_type: str | None = None,
                          gender_category: str | None = None,
                          event_id: int | None = None,
                          event_group: str | None = None):
        clauses = ["a.is_active=1", "s.is_active=1"]
        params = []
        if competition_level:
            clauses.append("cl.code=?")
            params.append(str(competition_level).strip().upper())
        if sport_type:
            clauses.append("e.sport_type=?")
            params.append(str(sport_type).strip().casefold())
        if gender_category:
            clauses.append("e.gender_category=?")
            params.append(str(gender_category).strip().title())
        if event_id is not None:
            clauses.append("e.id=?")
            params.append(int(event_id))
        if event_group:
            group = str(event_group).strip().upper()
            if group not in {"INDIVIDUAL", "RELAY"}:
                raise ValueError("Event group must be Individual or Relay.")
            clauses.append("CASE WHEN e.event_code LIKE ? OR e.event_code LIKE ? THEN ? ELSE ? END=?")
            params.extend(("%100x4", "%400x4", "RELAY", "INDIVIDUAL", group))
        where = " WHERE " + " AND ".join(clauses)
        rows = self.connection.execute(
            """SELECT c.id AS college_id, c.college_code, c.name AS college_name,
                      SUM(scored.event_points) AS total_points,
                      SUM(scored.award_count) AS student_event_awards
               FROM (
                   SELECT c.id AS college_id, e.id AS event_id,
                          CASE WHEN COALESCE(l.max_on_field, 1) > 2
                               THEN MAX(rr.points) ELSE SUM(rr.points) END AS event_points,
                          COUNT(rr.id) AS award_count
                   FROM event_result_entries rr
                   JOIN event_assignments a ON a.id=rr.assignment_id
                   JOIN students s ON s.id=a.student_id
                   JOIN colleges c ON c.id=s.college_id
                   JOIN events e ON e.id=a.event_id
                   JOIN competition_levels cl ON cl.id=a.competition_level_id
                   LEFT JOIN event_participation_limits l ON l.event_id=e.id"""
            + where + """
                   GROUP BY c.id, e.id, l.max_on_field
               ) scored
               JOIN colleges c ON c.id=scored.college_id
               GROUP BY c.id
               ORDER BY total_points DESC, c.name COLLATE NOCASE""",
            params,
        ).fetchall()
        return [dict(row) for row in rows]


    def staff_college_standings(self, *, competition_level: str | None = None,
                                event_id: int | None = None):
        """Aggregate entered staff scores by college for the selected event."""
        clauses = ["s.is_active=1", "e.is_active=1"]
        params = []
        if competition_level:
            clauses.append("cl.code=?")
            params.append(str(competition_level).strip().upper())
        if event_id is not None:
            clauses.append("e.id=?")
            params.append(int(event_id))
        sql = """SELECT c.id AS college_id, c.college_code, c.name AS college_name,
                        SUM(scored.event_points) AS total_points,
                        SUM(scored.participant_count) AS participant_count
                 FROM (
                     SELECT c.id AS college_id, e.id AS event_id,
                            CASE WHEN COALESCE(l.max_on_field, 1) > 2
                                 THEN MAX(rr.points) ELSE SUM(rr.points) END AS event_points,
                            COUNT(rr.id) AS participant_count
                     FROM staff_event_result_entries rr
                     JOIN staff_event_assignments a ON a.id=rr.assignment_id
                     JOIN staff_members s ON s.id=a.staff_id
                     JOIN colleges c ON c.id=s.college_id
                     JOIN staff_events e ON e.id=a.staff_event_id
                     JOIN competition_levels cl ON cl.id=a.competition_level_id
                     LEFT JOIN staff_event_participation_limits l ON l.staff_event_id=e.id
                     WHERE """ + " AND ".join(clauses) + """
                     GROUP BY c.id, e.id, l.max_on_field
                 ) scored
                 JOIN colleges c ON c.id=scored.college_id
                 GROUP BY c.id, c.college_code, c.name
                 ORDER BY total_points DESC, participant_count DESC, c.name COLLATE NOCASE"""
        return [dict(row) for row in self.connection.execute(sql, params).fetchall()]

    def _level_id(self, level: str) -> int:
        row = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?",
            (str(level or "").strip().upper(),),
        ).fetchone()
        if row is None:
            raise ValueError("Competition level must be Regional or State.")
        return int(row["id"])
