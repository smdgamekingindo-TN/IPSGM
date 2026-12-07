from __future__ import annotations

import sqlite3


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
            return cls.SPORTS_POINTS[position] if position != 4 or tied else 0
        if sport == "games":
            return cls.GAMES_POINTS.get(position, 0)
        raise ValueError("Unknown event category.")

    def record_result(self, *, assignment_id: int, place: int,
                      tied: bool = False, result_note: str | None = None) -> int:
        result_ids = self.record_results(
            assignment_ids=[assignment_id],
            place=place,
            tied=tied,
            result_note=result_note,
        )
        return result_ids[0]

    def record_results(self, *, assignment_ids: list[int], place: int,
                       tied: bool = False, result_note: str | None = None) -> list[int]:
        """Save a selected group of participant results atomically."""
        ids = [int(value) for value in assignment_ids]
        if not ids:
            raise ValueError("Select at least one participant assignment.")
        if len(ids) != len(set(ids)):
            raise ValueError("A participant assignment may only be selected once.")
        self.connection.execute("SAVEPOINT event_results_batch")
        try:
            # Acquire the write reservation before reading or changing any result.
            self.connection.execute(
                "UPDATE event_assignments SET updated_at=updated_at WHERE id=?",
                (ids[0],),
            )
            result_ids = [
                self._record_result_locked(
                    assignment_id=assignment_id,
                    place=place,
                    tied=tied,
                    result_note=result_note,
                )
                for assignment_id in ids
            ]
            self.connection.execute("RELEASE SAVEPOINT event_results_batch")
            return result_ids
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT event_results_batch")
            self.connection.execute("RELEASE SAVEPOINT event_results_batch")
            raise

    def _record_result_locked(self, *, assignment_id: int, place: int,
                              tied: bool = False, result_note: str | None = None) -> int:
        if int(place) not in {1, 2, 3, 4}:
            raise ValueError("Place must be 1st, 2nd, 3rd or 4th.")
        row = self.connection.execute(
            """SELECT a.id, a.event_id, a.competition_level_id, a.is_active,
                      e.sport_type, e.event_code, s.id AS student_id,
                      s.is_active AS student_active, s.college_id
               FROM event_assignments a
               JOIN events e ON e.id=a.event_id
               JOIN students s ON s.id=a.student_id
               WHERE a.id=?""",
            (int(assignment_id),),
        ).fetchone()
        if row is None or not row["is_active"] or not row["student_active"]:
            raise ValueError("Select an active participant assignment.")
        if int(place) == 4 and row["sport_type"] == "games":
            raise ValueError("The official games points table does not award fourth-place points.")
        if int(place) == 4 and row["sport_type"] == "athletics" and not tied:
            raise ValueError("Fourth place in athletics is scored only in case of a tie.")
        existing = self.connection.execute(
            "SELECT id FROM event_result_entries WHERE assignment_id=?",
            (int(assignment_id),),
        ).fetchone()
        if existing:
            self.connection.execute(
                """UPDATE event_result_entries
                   SET place=?, tied=?, result_note=?, recorded_at=CURRENT_TIMESTAMP
                   WHERE assignment_id=?""",
                (int(place), int(bool(tied)), result_note, int(assignment_id)),
            )
            return int(existing["id"])
        cursor = self.connection.execute(
            """INSERT INTO event_result_entries
               (assignment_id, place, tied, result_note)
               VALUES (?, ?, ?, ?)""",
            (int(assignment_id), int(place), int(bool(tied)), result_note),
        )
        return int(cursor.lastrowid)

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
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.connection.execute(
            """SELECT rr.id, rr.assignment_id, rr.place, rr.tied, rr.result_note,
                      rr.recorded_at, s.id AS student_id, s.pin_number,
                      s.participant_name, c.id AS college_id, c.college_code,
                      c.name AS college_name, e.id AS event_id, e.event_name,
                      e.sport_type, e.gender_category, cl.name AS competition_level
               FROM event_result_entries rr
               JOIN event_assignments a ON a.id=rr.assignment_id
               JOIN students s ON s.id=a.student_id
               JOIN colleges c ON c.id=s.college_id
               JOIN events e ON e.id=a.event_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id""" + where +
            " ORDER BY e.event_name, rr.place, c.college_code, s.participant_name",
            params,
        ).fetchall()
        return [
            {**dict(row), "points": self.points_for(row["sport_type"], row["place"], bool(row["tied"]))}
            for row in rows
        ]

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
        if event_group == "INDIVIDUAL":
            clauses.append("e.sport_type='athletics' AND e.event_code NOT LIKE '%100x4' AND e.event_code NOT LIKE '%400x4'")
        elif event_group == "RELAY":
            clauses.append("e.sport_type='athletics' AND (e.event_code LIKE '%100x4' OR e.event_code LIKE '%400x4')")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        athletics_points_case = "CASE rr.place " + " ".join(
            f"WHEN {place} THEN {points}"
            for place, points in self.SPORTS_POINTS.items()
        ) + " ELSE 0 END"
        games_points_case = "CASE rr.place " + " ".join(
            f"WHEN {place} THEN {points}"
            for place, points in self.GAMES_POINTS.items()
        ) + " ELSE 0 END"
        rows = self.connection.execute(
            f"""SELECT c.id AS college_id, c.college_code, c.name AS college_name,
                      COALESCE(SUM(
                        CASE
                          WHEN e.sport_type='athletics' AND rr.place=4 AND rr.tied=0 THEN 0
                          WHEN e.sport_type='athletics' THEN {athletics_points_case}
                          WHEN e.sport_type='games' THEN {games_points_case}
                          ELSE 0
                        END
                      ),0) AS total_points,
                      COUNT(rr.id) AS student_event_awards
               FROM event_result_entries rr
               JOIN event_assignments a ON a.id=rr.assignment_id
               JOIN students s ON s.id=a.student_id
               JOIN colleges c ON c.id=s.college_id
               JOIN events e ON e.id=a.event_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id""" + where + """
                 AND (
                    (e.sport_type='athletics'
                     AND e.event_code NOT LIKE '%100x4'
                     AND e.event_code NOT LIKE '%400x4')
                    OR NOT EXISTS (
                        SELECT 1
                        FROM event_result_entries prior
                        JOIN event_assignments prior_a ON prior_a.id=prior.assignment_id
                        JOIN students prior_s ON prior_s.id=prior_a.student_id
                        WHERE prior.id < rr.id
                          AND prior_a.event_id=a.event_id
                          AND prior_a.competition_level_id=a.competition_level_id
                          AND prior_s.college_id=c.id
                          AND prior.place=rr.place
                          AND prior.tied=rr.tied
                          AND prior_a.is_active=1
                          AND prior_s.is_active=1
                    )
                 )
             GROUP BY c.id ORDER BY total_points DESC, c.name COLLATE NOCASE""",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def _level_id(self, level: str) -> int:
        row = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?",
            (str(level or "").strip().upper(),),
        ).fetchone()
        if row is None:
            raise ValueError("Competition level must be Regional or State.")
        return int(row["id"])
